"""Alerts, attendance, people and insights."""

import csv
import io
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..core.db import utcnow
from ..models import (
    Alert,
    AttendanceMark,
    Camera,
    CountBucket,
    FaceJob,
    Person,
    new_id,
)
from ..services import attendance, media, notify
from ..services.alerts import alert_out
from ..services.hub import hub
from .auth import Name
from .deps import Admin, CurrentUser, Db, Operator, audit, org_of, owned
from .devices import tell_org_agents

router = APIRouter(tags=["monitor"])
Page = Annotated[int, Query(ge=1, le=100000)]


# --- alerts ---------------------------------------------------------------------------
class AlertPatch(BaseModel):
    status: Literal["new", "confirmed", "dismissed"] | None = None
    note: Annotated[str, Field(max_length=2000)] | None = None


class AlertBulk(BaseModel):
    ids: Annotated[list[str], Field(min_length=1, max_length=200)]
    status: Literal["new", "confirmed", "dismissed"]


def handle(db, a: Alert, status: str, user):
    if status == "confirmed" and a.status != "confirmed":
        notify.queue_for_alert(db, a, "confirmed")
    a.status = status
    a.handled_by = "" if status == "new" else user.name
    a.handled_at = None if status == "new" else utcnow()


@router.get("/alerts")
def alerts(
    user: CurrentUser,
    db: Db,
    status: Literal["new", "confirmed", "dismissed", "all"] = "new",
    kind: str | None = None,
    camera_id: str | None = None,
    day: date | None = None,
    page: Page = 1,
):
    q = select(Alert).where(Alert.org_id == user.org_id)
    if kind:
        q = q.where(Alert.kind == kind)
    if camera_id:
        q = q.where(Alert.camera_id == camera_id)
    if day:
        lo, hi = attendance.day_bounds(day, ZoneInfo(org_of(db, user).timezone))
        q = q.where(Alert.occurred_at >= lo, Alert.occurred_at < hi)
    counts = dict(
        db.execute(
            select(Alert.status, func.count()).where(Alert.id.in_(q.with_only_columns(Alert.id))).group_by(Alert.status)
        ).all()
    )
    if status != "all":
        q = q.where(Alert.status == status)
    total = counts.get(status, 0) if status != "all" else sum(counts.values())
    rows = db.scalars(q.order_by(Alert.occurred_at.desc()).offset((page - 1) * 30).limit(30)).all()
    return {
        "items": [alert_out(a) for a in rows],
        "total": total,
        "page": page,
        "pages": max(1, -(-total // 30)),
        "counts": {k: counts.get(k, 0) for k in ("new", "confirmed", "dismissed")},
    }


@router.post("/alerts/bulk")
def bulk(body: AlertBulk, request: Request, user: Operator, db: Db):
    rows = db.scalars(select(Alert).where(Alert.org_id == user.org_id, Alert.id.in_(body.ids))).all()
    for a in rows:
        handle(db, a, body.status, user)
    audit(db, request, user, f"Marked {len(rows)} alerts", body.status)
    db.commit()
    hub.publish(user.org_id, "alerts_changed")
    return {"changed": len(rows)}


@router.get("/alerts/{id_}")
def alert(id_: str, user: CurrentUser, db: Db):
    return alert_out(owned(db, Alert, id_, user.org_id))


@router.patch("/alerts/{id_}")
def edit_alert(id_: str, body: AlertPatch, request: Request, user: Operator, db: Db):
    a = owned(db, Alert, id_, user.org_id)
    if body.status:
        handle(db, a, body.status, user)
        audit(db, request, user, f"Marked alert {body.status}", a.title)
    if body.note is not None:
        a.note = body.note.strip()
    db.commit()
    hub.publish(user.org_id, "alerts_changed")
    return alert_out(a)


@router.get("/alerts/{id_}/snapshot")
def alert_snapshot(id_: str, user: CurrentUser, db: Db):
    path = media.resolve(owned(db, Alert, id_, user.org_id).snapshot)
    if not path:
        raise HTTPException(404, "This alert has no picture")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


# --- overview and insights ----------------------------------------------------------------
@router.get("/overview")
def overview(user: CurrentUser, db: Db):
    org = org_of(db, user)
    tz, day = ZoneInfo(org.timezone), attendance.today(org)
    lo, hi = attendance.day_bounds(day, tz)
    today_alerts = db.scalars(
        select(Alert)
        .where(Alert.org_id == org.id, Alert.occurred_at >= lo, Alert.occurred_at < hi)
        .order_by(Alert.occurred_at)
    ).all()
    cams = dict(
        db.execute(
            select(Camera.status, func.count())
            .where(Camera.org_id == org.id, Camera.enabled.is_(True))
            .group_by(Camera.status)
        ).all()
    )
    open_total = db.scalar(select(func.count()).select_from(Alert).where(Alert.org_id == org.id, Alert.status == "new"))
    moved = db.execute(
        select(func.coalesce(func.sum(CountBucket.entered), 0), func.coalesce(func.sum(CountBucket.exited), 0)).where(
            CountBucket.org_id == org.id, CountBucket.what == "people", CountBucket.hour >= lo, CountBucket.hour < hi
        )
    ).one()
    rows = attendance.register(db, org, day, day)
    return {
        "day": day,
        "day_start": lo,
        "day_end": hi,
        "alerts": [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "source": a.source,
                "kind": a.kind,
                "title": a.title,
                "severity": a.severity,
                "status": a.status,
                "occurred_at": a.occurred_at,
            }
            for a in today_alerts[-500:]
        ],
        "open_alerts": open_total,
        "cameras": {
            "total": sum(cams.values()),
            "online": cams.get("online", 0),
            "offline": cams.get("offline", 0),
        },
        "footfall": {"entered": int(moved[0]), "exited": int(moved[1])},
        "attendance": {
            "expected": len(rows),
            "present": sum(r["status"] != "absent" for r in rows),
            "late": sum(r["status"] == "late" for r in rows),
        },
    }


@router.get("/insights")
def insights(user: CurrentUser, db: Db, days: Annotated[int, Query(ge=1, le=90)] = 7):
    org = org_of(db, user)
    tz, end = ZoneInfo(org.timezone), attendance.today(org)
    start = end - timedelta(days=days - 1)
    lo, hi = attendance.day_bounds(start, tz)[0], attendance.day_bounds(end, tz)[1]
    by_day = {start + timedelta(days=i): Counter() for i in range(days)}
    by_hour = [Counter() for _ in range(24)]
    kinds, cams, status = Counter(), Counter(), Counter()
    for when, kind, source, st in db.execute(
        select(Alert.occurred_at, Alert.kind, Alert.source, Alert.status).where(
            Alert.org_id == org.id, Alert.occurred_at >= lo, Alert.occurred_at < hi
        )
    ):
        local = when.astimezone(tz)
        by_day[local.date()]["alerts"] += 1
        by_hour[local.hour]["alerts"] += 1
        kinds[kind] += 1
        cams[source] += 1
        status[st] += 1
    for hour, what, entered, exited in db.execute(
        select(CountBucket.hour, CountBucket.what, CountBucket.entered, CountBucket.exited).where(
            CountBucket.org_id == org.id, CountBucket.hour >= lo, CountBucket.hour < hi
        )
    ):
        local = hour.astimezone(tz)
        for c in (by_day[local.date()], by_hour[local.hour]):
            if what == "people":
                c["entered"] += entered
                c["exited"] += exited
            else:
                c["vehicles"] += entered + exited
    cols = ("alerts", "entered", "exited", "vehicles")
    return {
        "start": start,
        "end": end,
        "days": [{"day": d, **{k: c[k] for k in cols}} for d, c in by_day.items()],
        "hours": [{"hour": h, **{k: c[k] for k in cols}} for h, c in enumerate(by_hour)],
        "kinds": kinds.most_common(),
        "cameras": cams.most_common(10),
        "status": dict(status),
    }


# --- people ---------------------------------------------------------------------------------
class PersonIn(BaseModel):
    name: Name
    code: Annotated[str, Field(min_length=1, max_length=40, pattern=r"^\S.*$")]
    department: Annotated[str, Field(max_length=80)] = ""
    active: bool = True


def person_out(db, p: Person) -> dict:
    jobs = db.scalars(
        select(FaceJob).where(FaceJob.person_id == p.id, FaceJob.status != "done").order_by(FaceJob.created_at)
    ).all()
    return {
        "id": p.id,
        "name": p.name,
        "code": p.code,
        "department": p.department,
        "active": p.active,
        "consent_at": p.consent_at,
        "consent_by": p.consent_by,
        "faces": len(p.faces),
        "pending": sum(j.status == "pending" for j in jobs),
        "failed": [{"id": j.id, "error": j.error} for j in jobs if j.status == "failed"],
    }


@router.get("/people")
def people(user: Operator, db: Db):
    rows = db.scalars(select(Person).where(Person.org_id == user.org_id).order_by(Person.name)).all()
    return [person_out(db, p) for p in rows]


@router.post("/people", status_code=201)
def add_person(body: PersonIn, request: Request, user: Admin, db: Db):
    p = Person(org_id=user.org_id, **body.model_dump())
    db.add(p)
    audit(db, request, user, "Added person", p.name)
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, f"Employee code {body.code} is already used") from None
    return person_out(db, p)


@router.put("/people/{id_}")
def edit_person(id_: str, body: PersonIn, request: Request, user: Admin, db: Db):
    p = owned(db, Person, id_, user.org_id)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit(db, request, user, "Changed person", p.name)
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, f"Employee code {body.code} is already used") from None
    tell_org_agents(db, user.org_id)
    return person_out(db, p)


def forget_faces(db, p: Person):
    for j in db.scalars(select(FaceJob).where(FaceJob.person_id == p.id)).all():
        media.delete(j.photo)
        db.delete(j)
    for f in list(p.faces):
        db.delete(f)
    p.consent_at, p.consent_by = None, ""


@router.delete("/people/{id_}", status_code=204)
def delete_person(id_: str, request: Request, user: Admin, db: Db):
    p = owned(db, Person, id_, user.org_id)
    forget_faces(db, p)
    audit(db, request, user, "Deleted person and their attendance", p.name)
    db.flush()
    db.delete(p)
    db.commit()
    tell_org_agents(db, user.org_id)


@router.post("/people/{id_}/photos", status_code=202)
def add_photo(
    id_: str,
    request: Request,
    user: Admin,
    db: Db,
    photo: Annotated[UploadFile, File()],
    consent: bool = False,
):
    p = owned(db, Person, id_, user.org_id)
    if not p.consent_at and not consent:
        raise HTTPException(400, "Confirm that this person agreed to face attendance")
    if len(p.faces) >= 8:
        raise HTTPException(409, "Eight photos are enough. Remove the face data to start again.")
    try:
        rel = media.save(user.org_id, "enrol", photo.file.read(8_000_001))
    except media.BadImage as e:
        raise HTTPException(422, str(e)) from None
    if not p.consent_at:
        p.consent_at, p.consent_by = utcnow(), user.name
        audit(db, request, user, "Recorded face consent for", p.name)
    db.add(FaceJob(org_id=user.org_id, person_id=p.id, photo=rel))
    db.commit()
    tell_org_agents(db, user.org_id)
    return person_out(db, p)


@router.delete("/people/{id_}/faces")
def delete_faces(id_: str, request: Request, user: Admin, db: Db):
    p = owned(db, Person, id_, user.org_id)
    forget_faces(db, p)
    audit(db, request, user, "Removed face data of", p.name)
    db.commit()
    db.refresh(p)
    tell_org_agents(db, user.org_id)
    return person_out(db, p)


# --- attendance --------------------------------------------------------------------------------
class MarkIn(BaseModel):
    person_id: str
    direction: Literal["in", "out"]
    occurred_at: datetime
    note: Annotated[str, Field(min_length=3, max_length=255)]


def check_range(start: date, end: date):
    if end < start or (end - start).days > 92:
        raise HTTPException(422, "Pick a range of up to three months")


@router.get("/attendance")
def attendance_list(user: Operator, db: Db, start: date, end: date):
    check_range(start, end)
    return {"rows": attendance.register(db, org_of(db, user), start, end)}


@router.get("/attendance/marks")
def marks(user: Operator, db: Db, person_id: str, day: date):
    owned(db, Person, person_id, user.org_id)
    lo, hi = attendance.day_bounds(day, ZoneInfo(org_of(db, user).timezone))
    rows = db.scalars(
        select(AttendanceMark)
        .where(
            AttendanceMark.org_id == user.org_id,
            AttendanceMark.person_id == person_id,
            AttendanceMark.occurred_at >= lo,
            AttendanceMark.occurred_at < hi,
        )
        .order_by(AttendanceMark.occurred_at)
    ).all()
    return [
        {
            "id": m.id,
            "direction": m.direction,
            "source": m.source,
            "manual": m.manual,
            "score": m.score,
            "note": m.note,
            "occurred_at": m.occurred_at,
        }
        for m in rows
    ]


@router.post("/attendance/marks", status_code=201)
def add_mark(body: MarkIn, request: Request, user: Admin, db: Db):
    p = owned(db, Person, body.person_id, user.org_id)
    if body.occurred_at.tzinfo is None:
        raise HTTPException(422, "The time needs a time zone")
    if body.occurred_at.astimezone(UTC) > utcnow() + timedelta(minutes=1):
        raise HTTPException(422, "The time is in the future")
    db.add(
        AttendanceMark(
            org_id=user.org_id,
            uid=new_id(),
            person_id=p.id,
            direction=body.direction,
            manual=True,
            source=user.name,
            note=body.note,
            occurred_at=body.occurred_at,
        )
    )
    audit(db, request, user, f"Added a manual {body.direction} mark for", p.name)
    db.commit()
    hub.publish(user.org_id, "attendance")
    return {"ok": True}


def csv_safe(v) -> str:
    """Stops a name such as =HYPERLINK(...) from running as a formula in a spreadsheet."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/attendance.csv")
def attendance_csv(user: Operator, db: Db, start: date, end: date):
    check_range(start, end)
    org = org_of(db, user)
    tz = ZoneInfo(org.timezone)

    def clock(t):
        return t.astimezone(tz).strftime("%H:%M") if t else ""

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Date", "Code", "Name", "Department", "Status", "Arrived", "Left", "Hours", "Late (minutes)"])
    for r in attendance.register(db, org, start, end):
        w.writerow(
            [
                r["day"],
                csv_safe(r["code"]),
                csv_safe(r["name"]),
                csv_safe(r["department"]),
                r["status"],
                clock(r["first_in"]),
                clock(r["last_out"]),
                f"{r['minutes'] / 60:.2f}",
                r["late_minutes"],
            ]
        )
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="attendance_{start}_{end}.csv"'},
    )
