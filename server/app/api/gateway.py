"""Everything the connector on site talks to. It only ever dials out, so no router changes are needed."""

import asyncio
import json
import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..catalog import KINDS
from ..core.config import get_settings
from ..core.db import SessionLocal, utcnow
from ..core.security import decrypt, encrypt, new_token, token_hash
from ..models import (
    Agent,
    Alert,
    AttendanceMark,
    Camera,
    CountBucket,
    FaceJob,
    FaceTemplate,
    Organization,
    Person,
    Recorder,
    Rule,
    SeenUpload,
)
from ..services import media, streams
from ..services.alerts import raise_alert
from ..services.hub import AgentLink, Browser, hub
from ..services.limits import limiter
from .deps import COOKIE, CurrentAgent, Db, agent_for_token, bearer, client_ip, user_for_token

log = logging.getLogger("pehrio.gateway")
router = APIRouter(tags=["connector"])
SAME_FACE = 0.55  # cosine similarity above which two enrolled people are taken for the same person


# --- pairing and configuration ------------------------------------------------------------
class PairIn(BaseModel):
    key: Annotated[str, Field(max_length=40)]
    version: Annotated[str, Field(max_length=32)]
    platform: Annotated[str, Field(max_length=120)]


@router.post("/agent/pair")
def pair(body: PairIn, request: Request, db: Db):
    limiter.check(f"pair:{client_ip(request)}", 20, 900)
    key = body.key.upper().replace("-", "").replace(" ", "")
    a = db.scalar(select(Agent).where(Agent.pairing_hash == token_hash(key)).with_for_update())
    if not a or not a.pairing_expires_at or a.pairing_expires_at < utcnow():
        raise HTTPException(400, "This key is wrong, already used or older than a day. Make a new one.")
    token = new_token("pa_")
    a.token_hash, a.pairing_hash, a.pairing_expires_at = token_hash(token), None, None
    a.version, a.platform, a.last_seen_at, a.offline_alerted = body.version, body.platform, utcnow(), False
    db.commit()
    hub.drop_agent(a.id)  # an older computer that held this connector's identity is out now
    hub.publish(a.org_id, "agents")
    return {"token": token, "agent_id": a.id, "name": a.name}


def my_cameras(db, agent: Agent) -> list[Camera]:
    return list(
        db.scalars(
            select(Camera)
            .join(Recorder)
            .where(Recorder.agent_id == agent.id)
            .order_by(Camera.created_at, Camera.channel)
        )
    )


@router.get("/agent/config")
def config(agent: CurrentAgent, db: Db):
    org = db.get(Organization, agent.org_id)
    cams = my_cameras(db, agent)
    faces = []
    if any(c.enabled and c.attendance != "off" for c in cams):
        for f, name in db.execute(
            select(FaceTemplate, Person.name).join(Person).where(FaceTemplate.org_id == org.id, Person.active.is_(True))
        ):
            faces.append(
                {
                    "person_id": f.person_id,
                    "name": name,
                    "model": f.model,
                    "embedding": json.loads(decrypt(f.embedding_enc)),
                }
            )
    jobs = db.scalars(select(FaceJob.id).where(FaceJob.org_id == org.id, FaceJob.status == "pending"))
    return {
        "timezone": org.timezone,
        "cameras": [
            {
                "id": c.id,
                "name": c.name,
                "url": streams.camera_url(c.recorder, c),
                "attendance": c.attendance,
                "rules": [
                    {
                        "id": r.id,
                        "name": r.name,
                        "kind": r.kind,
                        "zone": r.zone,
                        "params": r.params,
                        "schedule": r.schedule,
                        "cooldown_seconds": r.cooldown_seconds,
                    }
                    for r in c.rules
                    if r.enabled
                ],
            }
            for c in cams
            if c.enabled
        ],
        "faces": faces,
        "face_jobs": list(jobs),
    }


# --- uploads: each has a uid made on site, so a repeated upload changes nothing ------------------
class AlertIn(BaseModel):
    uid: Annotated[str, Field(min_length=16, max_length=64)]
    camera_id: str
    rule_id: str
    kind: str
    title: Annotated[str, Field(max_length=200)]
    detail: Annotated[str, Field(max_length=500)] = ""
    occurred_at: AwareDatetime


class MarkUpload(BaseModel):
    uid: Annotated[str, Field(min_length=16, max_length=64)]
    camera_id: str
    person_id: str
    score: float
    occurred_at: AwareDatetime


class CountUpload(BaseModel):
    uid: Annotated[str, Field(min_length=16, max_length=64)]
    camera_id: str
    hour: AwareDatetime
    what: Literal["people", "vehicles"] = "people"
    entered: Annotated[int, Field(ge=0, le=100000)]
    exited: Annotated[int, Field(ge=0, le=100000)]


def not_future(t: datetime) -> datetime:
    return min(t.astimezone(UTC), utcnow() + timedelta(seconds=30))


def agent_camera(db, agent: Agent, camera_id: str) -> Camera | None:
    c = db.get(Camera, camera_id)
    return c if c and c.org_id == agent.org_id and c.recorder.agent_id == agent.id else None


@router.post("/agent/alerts")
def upload_alert(
    agent: CurrentAgent,
    db: Db,
    data: Annotated[str, Form(max_length=5000)],
    snapshot: Annotated[UploadFile | None, File()] = None,
):
    try:
        body = AlertIn.model_validate_json(data)
    except ValidationError as e:
        raise HTTPException(422, str(e)[:500]) from None
    cam, rule = agent_camera(db, agent, body.camera_id), db.get(Rule, body.rule_id)
    if not cam or not rule or rule.camera_id != cam.id or body.kind not in KINDS:
        return {"status": "ignored"}  # removed while the connector was offline
    if db.scalar(select(Alert.id).where(Alert.uid == body.uid)):
        return {"status": "duplicate"}
    when, picture = not_future(body.occurred_at), ""
    if snapshot:
        try:
            picture = media.save(agent.org_id, "alerts", snapshot.file.read(3_000_001), when)
        except media.BadImage as e:
            log.warning("alert picture refused: %s", e)
    try:
        raise_alert(
            db,
            Alert(
                org_id=agent.org_id,
                uid=body.uid,
                camera_id=cam.id,
                rule_id=rule.id,
                kind=body.kind,
                severity=rule.severity,
                title=body.title,
                detail=body.detail,
                source=cam.name,
                occurred_at=when,
                snapshot=picture,
            ),
        )
    except IntegrityError:
        db.rollback()
        media.delete(picture)
        return {"status": "duplicate"}
    return {"status": "stored"}


@router.post("/agent/marks")
def upload_mark(body: MarkUpload, agent: CurrentAgent, db: Db):
    cam, person = agent_camera(db, agent, body.camera_id), db.get(Person, body.person_id)
    if not cam or not person or person.org_id != agent.org_id or not person.active or cam.attendance == "off":
        return {"status": "ignored"}
    db.add(
        AttendanceMark(
            org_id=agent.org_id,
            uid=body.uid,
            person_id=person.id,
            camera_id=cam.id,
            direction=cam.attendance,
            source=cam.name,
            score=round(body.score, 3),
            occurred_at=not_future(body.occurred_at),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        return {"status": "duplicate"}
    hub.publish(agent.org_id, "attendance", name=person.name, camera=cam.name)
    return {"status": "stored"}


@router.post("/agent/counts")
def upload_counts(body: CountUpload, agent: CurrentAgent, db: Db):
    if not agent_camera(db, agent, body.camera_id):
        return {"status": "ignored"}
    hour = not_future(body.hour).replace(minute=0, second=0, microsecond=0)
    db.add(SeenUpload(uid=body.uid))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate"}
    row = db.scalar(
        select(CountBucket)
        .where(CountBucket.camera_id == body.camera_id, CountBucket.hour == hour, CountBucket.what == body.what)
        .with_for_update()
    )
    if not row:
        row = CountBucket(org_id=agent.org_id, camera_id=body.camera_id, hour=hour, what=body.what, entered=0, exited=0)
        db.add(row)
    row.entered += body.entered
    row.exited += body.exited
    db.commit()  # a rare clash on a new hour rolls back whole, and the connector sends it again
    hub.publish(agent.org_id, "counts")
    return {"status": "stored"}


@router.post("/agent/cameras/{id_}/snapshot")
def upload_snapshot(id_: str, agent: CurrentAgent, db: Db, snapshot: Annotated[UploadFile, File()]):
    cam = agent_camera(db, agent, id_)
    if not cam:
        return {"status": "ignored"}
    try:
        new = media.save(agent.org_id, "cameras", snapshot.file.read(3_000_001))
    except media.BadImage as e:
        raise HTTPException(422, str(e)) from None
    old, cam.snapshot = cam.snapshot, new
    db.commit()
    media.delete(old)
    hub.publish(agent.org_id, "cameras")
    return {"status": "stored"}


# --- face enrolment --------------------------------------------------------------------------------
class FaceResult(BaseModel):
    ok: bool
    error: Annotated[str, Field(max_length=255)] = ""
    model: Annotated[str, Field(max_length=40)] = ""
    embedding: Annotated[list[float], Field(max_length=1024)] = []


@router.get("/agent/face-jobs/{id_}/photo")
def face_photo(id_: str, agent: CurrentAgent, db: Db):
    job = db.get(FaceJob, id_)
    path = media.resolve(job.photo) if job and job.org_id == agent.org_id and job.status == "pending" else None
    if not path:
        raise HTTPException(404, "Gone")
    return FileResponse(path)


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / ((math.hypot(*a) * math.hypot(*b)) or 1.0)


@router.post("/agent/face-jobs/{id_}")
def face_result(id_: str, body: FaceResult, agent: CurrentAgent, db: Db):
    job = db.get(FaceJob, id_)
    if not job or job.org_id != agent.org_id or job.status != "pending":
        return {"status": "ignored"}
    error = "" if body.ok and len(body.embedding) >= 64 else (body.error or "No clear face was found")
    if not error:
        for f, person in db.execute(
            select(FaceTemplate, Person)
            .join(Person)
            .where(
                FaceTemplate.org_id == agent.org_id,
                FaceTemplate.model == body.model,
                FaceTemplate.person_id != job.person_id,
            )
        ):
            if cosine(json.loads(decrypt(f.embedding_enc)), body.embedding) > SAME_FACE:
                error = f"This face already belongs to {person.name}"
                break
    if error:
        job.status, job.error = "failed", error
    else:
        db.add(
            FaceTemplate(
                org_id=agent.org_id,
                person_id=job.person_id,
                model=body.model,
                embedding_enc=encrypt(json.dumps(body.embedding)),
            )
        )
        job.status = "done"
    media.delete(job.photo)  # the photo has done its work
    job.photo = ""
    others = db.scalars(select(Agent.id).where(Agent.org_id == agent.org_id)).all()
    db.commit()
    hub.publish(agent.org_id, "people")
    for aid in others:
        hub.tell_agent(aid, "config_changed")
    return {"status": "stored"}


# --- live connection of a connector ----------------------------------------------------------------
class Level(BaseModel):
    count: Annotated[int, Field(ge=0, le=10000)]
    capacity: Annotated[int, Field(ge=0, le=10000)]


class CameraState(BaseModel):
    id: str
    status: Literal["waiting", "online", "offline"]
    detail: Annotated[str, Field(max_length=255)] = ""
    last_frame_at: AwareDatetime | None = None
    levels: Annotated[dict[Annotated[str, Field(max_length=40)], Level], Field(max_length=30)] = {}


class StatusIn(BaseModel):
    version: Annotated[str, Field(max_length=32)] = ""
    platform: Annotated[str, Field(max_length=120)] = ""
    stats: dict[Annotated[str, Field(max_length=40)], float | str | None] = {}
    cameras: list[CameraState] = []


def ws_agent(token: str) -> tuple[str, str] | None:
    with SessionLocal() as db:
        a = agent_for_token(db, token)
        if not a:
            return None
        a.last_seen_at, a.offline_alerted = utcnow(), False
        db.commit()
        return a.id, a.org_id


def ws_camera_ids(agent_id: str) -> set[str]:
    with SessionLocal() as db:
        return {c.id for c in my_cameras(db, db.get(Agent, agent_id))}


def store_status(agent_id: str, body: StatusIn) -> bool:
    """Returns True when something people see has changed."""
    with SessionLocal() as db:
        a = db.get(Agent, agent_id)
        if not a:
            return False
        a.last_seen_at, a.offline_alerted = utcnow(), False
        a.stats = dict(list(body.stats.items())[:20])
        a.version, a.platform = body.version or a.version, body.platform or a.platform
        states, changed = {c.id: c for c in body.cameras}, False
        for cam in my_cameras(db, a):
            s = states.get(cam.id)
            if s and cam.enabled:
                levels = {k: v.model_dump() for k, v in s.levels.items()}
                changed |= (cam.status, cam.status_detail, cam.levels) != (s.status, s.detail, levels)
                cam.levels = levels
                cam.status, cam.status_detail = s.status, s.detail
                cam.last_frame_at = s.last_frame_at or cam.last_frame_at
        db.commit()
        return changed


@router.websocket("/agent/ws")
async def agent_socket(ws: WebSocket):
    token = bearer(ws.headers)
    found = await run_in_threadpool(ws_agent, token)
    if not found:
        await ws.close(code=4401)
        return
    await ws.accept()
    link = AgentLink(ws, *found)
    link.cameras = await run_in_threadpool(ws_camera_ids, link.agent_id)
    old = hub.agents.get(link.agent_id)
    hub.agents[link.agent_id] = link
    if old:
        await hub._safe_close(old)
    hub.publish(link.org_id, "agents")
    await hub.refresh_watch(link.agent_id)
    try:
        while True:
            msg = await asyncio.wait_for(ws.receive(), timeout=90)
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                hub.relay_frame(link, msg["bytes"])
                continue
            try:
                data = json.loads(msg.get("text") or "{}")
                if data.get("type") == "reply":
                    fut = link.replies.get(data.get("request_id"))
                    if fut and not fut.done():
                        fut.set_result(data)
                elif data.get("type") == "status":
                    if await run_in_threadpool(store_status, link.agent_id, StatusIn.model_validate(data)):
                        hub.publish(link.org_id, "cameras")
                elif data.get("type") == "config_loaded":
                    link.cameras = await run_in_threadpool(ws_camera_ids, link.agent_id)
                    await hub.refresh_watch(link.agent_id)
            except (ValueError, AttributeError) as e:
                log.warning("bad message from connector %s: %s", link.agent_id, str(e)[:200])
    except (TimeoutError, WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if hub.agents.get(link.agent_id) is link:
            del hub.agents[link.agent_id]
            hub.publish(link.org_id, "agents")
        for fut in link.replies.values():
            if not fut.done():
                fut.set_exception(ConnectionError("closed"))


# --- live connection of a browser ---------------------------------------------------------------------
def ws_user(token: str | None) -> tuple[str, str] | None:
    with SessionLocal() as db:
        u = user_for_token(db, token)
        return (u.id, u.org_id) if u else None


def ws_org_cameras(org_id: str) -> set[str]:
    with SessionLocal() as db:
        return set(db.scalars(select(Camera.id).where(Camera.org_id == org_id)))


def same_site(ws: WebSocket) -> bool:
    """Browsers always send Origin on WebSockets; another site's page must not use this cookie."""
    origin = ws.headers.get("origin", "")
    return origin == get_settings().public_url or origin.split("://")[-1] == ws.headers.get("host")


@router.websocket("/live")
async def browser_socket(ws: WebSocket):
    app_token = bearer(ws.headers)  # a web page can't set this header, so only cookies need the origin check
    token = app_token or ws.cookies.get(COOKIE)
    user = await run_in_threadpool(ws_user, token) if app_token or same_site(ws) else None
    await ws.accept()
    if not user:
        await ws.close(code=4401)
        return
    org_id = user[1]
    b = Browser(ws, org_id)
    hub.browsers[org_id].add(b)
    pump = asyncio.create_task(b.pump())

    async def recheck():
        while True:  # a removed member or an ended session stops seeing video within a minute
            await asyncio.sleep(60)
            if not await run_in_threadpool(ws_user, token):
                await ws.close(code=4401)
                return

    guard = asyncio.create_task(recheck())
    try:
        while True:
            data = await ws.receive_json()
            if isinstance(data, dict) and data.get("type") == "watch" and isinstance(data.get("cameras"), list):
                asked = {c for c in data["cameras"][:64] if isinstance(c, str)}
                b.watching = asked & await run_in_threadpool(ws_org_cameras, org_id)
                await hub.refresh_org(org_id)
    except (WebSocketDisconnect, RuntimeError, ValueError, KeyError):
        pass
    finally:
        pump.cancel()
        guard.cancel()
        hub.browsers[org_id].discard(b)
        await hub.refresh_org(org_id)
