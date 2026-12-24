"""Entry checks, the way airports do them: a fair random draw, a person who checks, and a written result.

A camera can't tell what is inside a packet or pocket, so nothing here names anyone a suspect by itself.
"""

import csv
import io
import secrets
from datetime import date
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..core.db import utcnow
from ..models import EntryCheck
from ..services import attendance, media
from .deps import Db, Operator, audit, org_of, owned
from .monitor import check_range, csv_safe

router = APIRouter(prefix="/entry-checks", tags=["entry checks"])

RESULTS = {
    "cleared": "Cleared",
    "tobacco": "Gutka or tobacco",
    "drugs": "Suspected drugs",
    "weapon": "Weapon",
    "other": "Other item not allowed",
    "refused": "Refused the check",
}
Text = Annotated[str, Field(max_length=120)]


class DrawIn(BaseModel):
    gate: Annotated[str, Field(max_length=80)] = ""
    one_in: Annotated[int, Field(ge=1, le=1000)]


class CheckIn(BaseModel):
    gate: Annotated[str, Field(max_length=80)] = ""
    reason: Literal["alarm", "request"]


class DecideIn(BaseModel):
    result: Literal["cleared", "tobacco", "drugs", "weapon", "other", "refused"]
    subject: Text = ""
    note: Annotated[str, Field(max_length=2000)] = ""


def check_out(e: EntryCheck) -> dict:
    return {
        "id": e.id,
        "gate": e.gate,
        "reason": e.reason,
        "result": e.result,
        "subject": e.subject,
        "note": e.note,
        "guard": e.guard,
        "has_photo": bool(e.photo),
        "created_at": e.created_at,
        "decided_at": e.decided_at,
    }


@router.post("/draw", status_code=201)
def draw(body: DrawIn, user: Operator, db: Db):
    """Picks one in N people. The guard can't influence it, and people who were not picked are counted as well,
    so that anyone can check later that the draw was fair."""
    picked = secrets.randbelow(body.one_in) == 0
    e = EntryCheck(
        org_id=user.org_id,
        gate=body.gate.strip(),
        reason="random",
        guard=user.name,
        result="open" if picked else "passed",
    )
    db.add(e)
    db.commit()
    return {"picked": picked, "check": check_out(e) if picked else None}


@router.post("", status_code=201)
def start(body: CheckIn, user: Operator, db: Db):
    e = EntryCheck(org_id=user.org_id, gate=body.gate.strip(), reason=body.reason, guard=user.name)
    db.add(e)
    db.commit()
    return check_out(e)


@router.post("/{id_}/decide")
def decide(id_: str, body: DecideIn, request: Request, user: Operator, db: Db):
    e = owned(db, EntryCheck, id_, user.org_id)
    if e.result != "open":
        raise HTTPException(409, "This check is already finished. Results can't be changed later.")
    if body.result != "cleared" and len(body.note.strip()) < 3:
        raise HTTPException(422, "Write a short note about what was found")
    e.result, e.note, e.guard, e.decided_at = body.result, body.note.strip(), user.name, utcnow()
    # Nothing found: no reason to keep who it was.
    e.subject = "" if body.result == "cleared" else body.subject.strip()
    if body.result == "cleared":
        media.delete(e.photo)
        e.photo = ""
    else:
        audit(db, request, user, "Recorded entry check", RESULTS[body.result])
    db.commit()
    return check_out(e)


@router.post("/{id_}/photo")
def add_photo(id_: str, user: Operator, db: Db, photo: Annotated[UploadFile, File()]):
    e = owned(db, EntryCheck, id_, user.org_id)
    if e.result != "open":
        raise HTTPException(409, "This check is already finished")
    try:
        new = media.save(user.org_id, "entry", photo.file.read(8_000_001), utcnow())
    except media.BadImage as err:
        raise HTTPException(422, str(err)) from None
    media.delete(e.photo)
    e.photo = new
    db.commit()
    return check_out(e)


@router.get("/{id_}/photo")
def photo(id_: str, user: Operator, db: Db):
    path = media.resolve(owned(db, EntryCheck, id_, user.org_id).photo)
    if not path:
        raise HTTPException(404, "No photo")
    return FileResponse(path)


def in_range(user, db, start: date, end: date):
    check_range(start, end)
    tz = ZoneInfo(org_of(db, user).timezone)
    lo, hi = attendance.day_bounds(start, tz)[0], attendance.day_bounds(end, tz)[1]
    return select(EntryCheck).where(
        EntryCheck.org_id == user.org_id, EntryCheck.created_at >= lo, EntryCheck.created_at < hi
    ), tz


@router.get("")
def checks(user: Operator, db: Db, start: date, end: date, page: Annotated[int, Query(ge=1)] = 1):
    q, _ = in_range(user, db, start, end)
    sub = q.subquery()
    counts = dict(db.execute(select(sub.c.result, func.count()).group_by(sub.c.result)).all())
    listed = q.where(EntryCheck.result != "passed")
    total = sum(v for k, v in counts.items() if k != "passed")
    rows = db.scalars(listed.order_by(EntryCheck.created_at.desc()).offset((page - 1) * 30).limit(30)).all()
    return {
        "items": [check_out(e) for e in rows],
        "counts": counts,
        "people": sum(counts.values()),
        "page": page,
        "pages": max(1, -(-total // 30)),
        "results": RESULTS,
    }


@router.get("/export.csv")
def export(user: Operator, db: Db, start: date, end: date):
    q, tz = in_range(user, db, start, end)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Time", "Gate", "Why", "Result", "Person", "Note", "Guard"])
    for e in db.scalars(q.where(EntryCheck.result != "passed").order_by(EntryCheck.created_at)):
        when = e.created_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")
        cells = (e.gate, e.reason, RESULTS.get(e.result, e.result), e.subject, e.note, e.guard)
        w.writerow([when, *map(csv_safe, cells)])
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="entry_checks_{start}_{end}.csv"'},
    )
