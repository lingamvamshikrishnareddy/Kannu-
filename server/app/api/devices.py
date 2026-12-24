"""Connectors (agents), recorders, cameras and rules."""

import io
import re
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select

from ..catalog import BRANDS, GROUPS, KINDS, clean_params, clean_zone
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.security import encrypt, new_pairing_key, token_hash
from ..models import Agent, Camera, Recorder, Rule
from ..services import media, streams
from ..services.hub import AgentUnavailable, hub
from .auth import Name
from .deps import Admin, CurrentUser, Db, audit, owned

router = APIRouter(tags=["devices"])
PAIRING_HOURS = 24
MAX_CHANNELS = 64


def tell_org_agents(db, org_id: str):
    for aid in db.scalars(select(Agent.id).where(Agent.org_id == org_id)):
        hub.tell_agent(aid, "config_changed")


# --- connectors ------------------------------------------------------------------------
class AgentIn(BaseModel):
    name: Name


def agent_out(a: Agent) -> dict:
    return {
        "id": a.id,
        "name": a.name,
        "paired": a.token_hash is not None,
        "online": hub.agent_online(a.id),
        "version": a.version,
        "platform": a.platform,
        "last_seen_at": a.last_seen_at,
        "stats": a.stats or {},
    }


def new_pairing(a: Agent) -> str:
    key = new_pairing_key()
    a.pairing_hash = token_hash(key.replace("-", ""))
    a.pairing_expires_at = utcnow() + timedelta(hours=PAIRING_HOURS)
    return key


@router.get("/agents")
def agents(user: CurrentUser, db: Db):
    rows = db.scalars(select(Agent).where(Agent.org_id == user.org_id).order_by(Agent.created_at)).all()
    return [agent_out(a) for a in rows]


@router.post("/agents", status_code=201)
def add_agent(body: AgentIn, request: Request, user: Admin, db: Db):
    a = Agent(org_id=user.org_id, name=body.name)
    key = new_pairing(a)
    db.add(a)
    audit(db, request, user, "Added connector", a.name)
    db.commit()
    return {"agent": agent_out(a), "pairing_key": key, "hours": PAIRING_HOURS}


@router.post("/agents/{id_}/pairing-key")
def pairing_key(id_: str, request: Request, user: Admin, db: Db):
    a = owned(db, Agent, id_, user.org_id)
    key = new_pairing(a)
    audit(db, request, user, "Made a pairing key for", a.name)
    db.commit()
    return {"agent": agent_out(a), "pairing_key": key, "hours": PAIRING_HOURS}


@router.patch("/agents/{id_}")
def rename_agent(id_: str, body: AgentIn, request: Request, user: Admin, db: Db):
    a = owned(db, Agent, id_, user.org_id)
    a.name = body.name
    audit(db, request, user, "Renamed connector", a.name)
    db.commit()
    return agent_out(a)


@router.delete("/agents/{id_}", status_code=204)
def delete_agent(id_: str, request: Request, user: Admin, db: Db):
    a = owned(db, Agent, id_, user.org_id)
    for cam in db.scalars(select(Camera).where(Camera.recorder.has(agent_id=a.id))):
        media.delete(cam.snapshot)
    audit(db, request, user, "Removed connector", a.name)
    db.delete(a)
    db.commit()
    hub.drop_agent(id_)
    hub.publish(user.org_id, "cameras")


@router.post("/agents/{id_}/discover")
async def discover(id_: str, user: Admin, db: Db):
    a = await run_in_threadpool(owned, db, Agent, id_, user.org_id)
    try:
        r = await hub.request(a.id, "discover", timeout=20)
    except AgentUnavailable as e:
        raise HTTPException(409, str(e)) from None
    return {"devices": r.get("devices", [])[:100]}


@router.get("/agent-package")
def agent_package(user: Admin):
    """The connector's source with its installers, as a zip."""
    here = Path(__file__).resolve()
    src = get_settings().agent_source_dir or here.parents[3] / "agent"
    if not (src / "pehrio_agent").is_dir():
        raise HTTPException(404, "The connector files are missing on this server (PEHRIO_AGENT_SOURCE_DIR)")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            rel = p.relative_to(src)
            if (
                p.is_file()
                and rel.parts[0]
                in ("pehrio_agent", "pyproject.toml", "README.md", "install.ps1", "install.cmd", "install.sh")
                and p.suffix != ".pyc"
            ):
                packed = zipfile.ZIP_STORED if p.suffix == ".onnx" else zipfile.ZIP_DEFLATED
                z.write(p, Path("pehrio-connector") / rel, packed)
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="pehrio-connector.zip"'},
    )


# --- recorders --------------------------------------------------------------------------
def check_host(v: str) -> str:
    v = v.strip()
    if v and not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?|\[?[0-9A-Fa-f:]+\]?", v):
        raise ValueError("Enter only the address, such as 192.168.1.64")
    return v


def check_stream(v: str) -> str:
    v = v.strip()
    if v and not re.match(r"(rtsps?|https?)://[^\s/]+", v):
        raise ValueError("Stream addresses start with rtsp:// or http://")
    return v


Host = Annotated[str, Field(max_length=255), AfterValidator(check_host)]
StreamUrl = Annotated[str, Field(max_length=1000), AfterValidator(check_stream)]
Attendance = Literal["off", "in", "out", "both"]


class CameraIn(BaseModel):
    name: Annotated[str, Field(max_length=120)] = ""
    channel: Annotated[int, Field(ge=1, le=256)]
    stream_url: StreamUrl = ""


class RecorderBase(BaseModel):
    name: Name
    host: Host = ""
    port: Annotated[int, Field(ge=1, le=65535)] = 554
    username: Annotated[str, Field(max_length=120)] = ""


class RecorderIn(RecorderBase):
    agent_id: str
    brand: Literal["hikvision", "dahua", "uniview", "custom"]
    password: Annotated[str, Field(max_length=200)] = ""
    cameras: Annotated[list[CameraIn], Field(min_length=1, max_length=MAX_CHANNELS)]


class RecorderPatch(RecorderBase):
    password: Annotated[str, Field(max_length=200)] | None = None  # None keeps the saved one


class ProbeIn(BaseModel):
    agent_id: str
    brand: Literal["hikvision", "dahua", "uniview", "custom"]
    host: Host = ""
    port: Annotated[int, Field(ge=1, le=65535)] = 554
    username: Annotated[str, Field(max_length=120)] = ""
    password: Annotated[str, Field(max_length=200)] = ""
    channel: Annotated[int, Field(ge=1, le=256)] = 1
    stream_url: StreamUrl = ""


def rule_out(r: Rule) -> dict:
    return {
        "id": r.id,
        "camera_id": r.camera_id,
        "name": r.name,
        "kind": r.kind,
        "enabled": r.enabled,
        "severity": r.severity,
        "zone": r.zone,
        "params": r.params,
        "schedule": r.schedule,
        "cooldown_seconds": r.cooldown_seconds,
    }


def camera_out(c: Camera) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "channel": c.channel,
        "enabled": c.enabled,
        "attendance": c.attendance,
        "status": c.status,
        "status_detail": c.status_detail,
        "last_frame_at": c.last_frame_at,
        "has_snapshot": bool(c.snapshot),
        "snapshot_key": c.snapshot[-14:],
        "recorder": {"id": c.recorder.id, "name": c.recorder.name, "agent_id": c.recorder.agent_id},
        "levels": c.levels or {},
        "rules": [rule_out(r) for r in c.rules],
    }


def recorder_out(r: Recorder) -> dict:
    return {
        "id": r.id,
        "agent_id": r.agent_id,
        "name": r.name,
        "brand": r.brand,
        "brand_label": BRANDS[r.brand],
        "host": r.host,
        "port": r.port,
        "username": r.username,
        "has_password": bool(r.password_enc),
        "cameras": [{"id": c.id, "name": c.name, "channel": c.channel} for c in r.cameras],
    }


def make_camera(org_id: str, body: CameraIn, brand: str) -> Camera:
    if brand == "custom" and not body.stream_url:
        raise HTTPException(422, f"Enter the stream address for camera {body.channel}")
    cam = Camera(
        org_id=org_id,
        channel=body.channel,
        name=body.name.strip() or f"Camera {body.channel}",
        stream_url_enc=encrypt(body.stream_url) if brand == "custom" else "",
    )
    # Camera health is worth watching from the first minute. Everything else is the person's choice.
    for kind in ("offline", "tamper"):
        cam.rules.append(
            Rule(
                org_id=org_id,
                name=KINDS[kind]["label"],
                kind=kind,
                zone=[],
                schedule=None,
                severity=KINDS[kind]["severity"],
                params=clean_params(kind, {}),
            )
        )
    return cam


@router.get("/catalog")
def catalog(user: CurrentUser):
    return {"kinds": KINDS, "groups": GROUPS, "brands": BRANDS}


@router.get("/recorders")
def recorders(user: Admin, db: Db):
    rows = db.scalars(select(Recorder).where(Recorder.org_id == user.org_id).order_by(Recorder.created_at)).all()
    return [recorder_out(r) for r in rows]


@router.post("/recorders/probe")
async def probe(body: ProbeIn, user: Admin, db: Db):
    """Asks the connector to open one channel and send back a picture. Nothing is saved."""
    a = await run_in_threadpool(owned, db, Agent, body.agent_id, user.org_id)
    if body.brand == "custom":
        if not body.stream_url:
            raise HTTPException(422, "Enter the stream address")
        url = streams.with_login(body.stream_url, body.username, body.password)
    else:
        if not body.host:
            raise HTTPException(422, "Enter the recorder's address")
        url = streams.recorder_url(
            body.brand, body.host, body.port, body.username, body.password, body.channel, sub=True
        )
    try:
        r = await hub.request(a.id, "probe", timeout=35, url=url)
    except AgentUnavailable as e:
        raise HTTPException(409, str(e)) from None
    return {
        "ok": bool(r.get("ok")),
        "error": str(r.get("error", ""))[:300],
        "image": r.get("image"),
        "width": r.get("width"),
        "height": r.get("height"),
    }


@router.post("/recorders", status_code=201)
def add_recorder(body: RecorderIn, request: Request, user: Admin, db: Db):
    owned(db, Agent, body.agent_id, user.org_id)
    if body.brand != "custom" and not body.host:
        raise HTTPException(422, "Enter the recorder's address")
    if len({c.channel for c in body.cameras}) != len(body.cameras):
        raise HTTPException(422, "Each camera needs its own channel number")
    r = Recorder(
        org_id=user.org_id,
        agent_id=body.agent_id,
        name=body.name,
        brand=body.brand,
        host=body.host,
        port=body.port,
        username=body.username,
        password_enc=encrypt(body.password) if body.password else "",
    )
    r.cameras = [make_camera(user.org_id, c, body.brand) for c in body.cameras]
    db.add(r)
    audit(db, request, user, "Added recorder", f"{r.name}, {len(r.cameras)} cameras")
    db.commit()
    hub.tell_agent(r.agent_id, "config_changed")
    hub.publish(user.org_id, "cameras")
    return recorder_out(r)


@router.put("/recorders/{id_}")
def edit_recorder(id_: str, body: RecorderPatch, request: Request, user: Admin, db: Db):
    r = owned(db, Recorder, id_, user.org_id)
    if r.brand != "custom" and not body.host:
        raise HTTPException(422, "Enter the recorder's address")
    if body.host != r.host and body.password is None and r.password_enc:
        # Otherwise a changed address could make the connector send the saved password somewhere new.
        raise HTTPException(422, "Enter the password again when you change the address")
    r.name, r.host, r.port, r.username = body.name, body.host, body.port, body.username
    if body.password is not None:
        r.password_enc = encrypt(body.password) if body.password else ""
    audit(db, request, user, "Changed recorder", r.name)
    db.commit()
    hub.tell_agent(r.agent_id, "config_changed")
    return recorder_out(r)


@router.post("/recorders/{id_}/cameras", status_code=201)
def add_camera(id_: str, body: CameraIn, request: Request, user: Admin, db: Db):
    r = owned(db, Recorder, id_, user.org_id)
    if any(c.channel == body.channel for c in r.cameras):
        raise HTTPException(409, f"Channel {body.channel} is already added")
    if len(r.cameras) >= MAX_CHANNELS:
        raise HTTPException(409, f"A recorder can hold {MAX_CHANNELS} cameras")
    cam = make_camera(user.org_id, body, r.brand)
    r.cameras.append(cam)
    audit(db, request, user, "Added camera", cam.name)
    db.commit()
    hub.tell_agent(r.agent_id, "config_changed")
    hub.publish(user.org_id, "cameras")
    return camera_out(cam)


@router.delete("/recorders/{id_}", status_code=204)
def delete_recorder(id_: str, request: Request, user: Admin, db: Db):
    r = owned(db, Recorder, id_, user.org_id)
    agent_id = r.agent_id
    for c in r.cameras:
        media.delete(c.snapshot)
    audit(db, request, user, "Removed recorder", r.name)
    db.delete(r)
    db.commit()
    hub.tell_agent(agent_id, "config_changed")
    hub.publish(user.org_id, "cameras")


# --- cameras ---------------------------------------------------------------------------------
class CameraPatch(BaseModel):
    name: Name | None = None
    enabled: bool | None = None
    attendance: Attendance | None = None


@router.get("/cameras")
def cameras(user: CurrentUser, db: Db):
    rows = db.scalars(
        select(Camera).where(Camera.org_id == user.org_id).order_by(Camera.created_at, Camera.channel)
    ).all()
    return [camera_out(c) for c in rows]


@router.get("/cameras/{id_}")
def camera(id_: str, user: CurrentUser, db: Db):
    return camera_out(owned(db, Camera, id_, user.org_id))


@router.get("/cameras/{id_}/snapshot")
def camera_snapshot(id_: str, user: CurrentUser, db: Db):
    path = media.resolve(owned(db, Camera, id_, user.org_id).snapshot)
    if not path:
        raise HTTPException(404, "No picture yet")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@router.patch("/cameras/{id_}")
def edit_camera(id_: str, body: CameraPatch, request: Request, user: Admin, db: Db):
    c = owned(db, Camera, id_, user.org_id)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(c, k, v)
    if body.enabled is False:
        c.status, c.status_detail = "waiting", "Turned off"
    audit(db, request, user, "Changed camera", f"{c.name}: {', '.join(changes)}")
    db.commit()
    hub.tell_agent(c.recorder.agent_id, "config_changed")
    hub.publish(user.org_id, "cameras")
    return camera_out(c)


@router.delete("/cameras/{id_}", status_code=204)
def delete_camera(id_: str, request: Request, user: Admin, db: Db):
    c = owned(db, Camera, id_, user.org_id)
    agent_id = c.recorder.agent_id
    media.delete(c.snapshot)
    audit(db, request, user, "Removed camera", c.name)
    db.delete(c)
    db.commit()
    hub.tell_agent(agent_id, "config_changed")
    hub.publish(user.org_id, "cameras")


# --- rules ------------------------------------------------------------------------------------
class Schedule(BaseModel):
    days: Annotated[list[Annotated[int, Field(ge=0, le=6)]], Field(min_length=1, max_length=7)]
    start: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    end: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class RuleIn(BaseModel):
    name: Name
    kind: str
    enabled: bool = True
    severity: Literal["low", "medium", "high"] = "medium"
    zone: list[list[float]] = []
    params: dict = {}
    schedule: Schedule | None = None
    cooldown_seconds: Annotated[int, Field(ge=5, le=86400)] = 120


def clean_rule(body: RuleIn) -> dict:
    if body.kind not in KINDS:
        raise HTTPException(422, "Unknown kind of rule")
    try:
        data = body.model_dump()
        data["params"] = clean_params(body.kind, body.params)
        data["zone"] = clean_zone(body.kind, body.zone)
        return data
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.post("/cameras/{id_}/rules", status_code=201)
def add_rule(id_: str, body: RuleIn, request: Request, user: Admin, db: Db):
    c = owned(db, Camera, id_, user.org_id)
    if len(c.rules) >= 30:
        raise HTTPException(409, "A camera can hold 30 rules")
    r = Rule(org_id=user.org_id, camera_id=c.id, **clean_rule(body))
    db.add(r)
    audit(db, request, user, "Added rule", f"{r.name} on {c.name}")
    db.commit()
    hub.tell_agent(c.recorder.agent_id, "config_changed")
    return rule_out(r)


@router.put("/rules/{id_}")
def edit_rule(id_: str, body: RuleIn, request: Request, user: Admin, db: Db):
    r = owned(db, Rule, id_, user.org_id)
    if body.kind != r.kind:
        raise HTTPException(400, "The kind can't be changed. Add a new rule instead.")
    for k, v in clean_rule(body).items():
        setattr(r, k, v)
    audit(db, request, user, "Changed rule", f"{r.name} on {r.camera.name}")
    db.commit()
    hub.tell_agent(r.camera.recorder.agent_id, "config_changed")
    return rule_out(r)


@router.delete("/rules/{id_}", status_code=204)
def delete_rule(id_: str, request: Request, user: Admin, db: Db):
    r = owned(db, Rule, id_, user.org_id)
    agent_id = r.camera.recorder.agent_id
    audit(db, request, user, "Removed rule", f"{r.name} on {r.camera.name}")
    db.delete(r)
    db.commit()
    hub.tell_agent(agent_id, "config_changed")
