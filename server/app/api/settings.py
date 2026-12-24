"""Organization, team, notification channels and the audit trail."""

import re
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import delete, func, select

from ..catalog import KINDS
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.security import decrypt, encrypt
from ..models import AuditEntry, Channel, Delivery, LoginSession, Phone, User
from ..services import notify
from ..services.limits import limiter
from .auth import Email, Name, TimeZone, make_password_link, me_out
from .deps import Admin, CurrentUser, Db, audit, org_of, owned
from .devices import tell_org_agents

router = APIRouter(tags=["settings"])


def check_clock(v: str) -> str:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("Use a 24-hour time such as 09:30")
    return v


Clock = Annotated[str, AfterValidator(check_clock)]


class OrgIn(BaseModel):
    name: Name
    timezone: TimeZone
    retention_days: Annotated[int, Field(ge=1, le=365)]
    shift_start: Clock
    grace_minutes: Annotated[int, Field(ge=0, le=240)]


@router.put("/organization")
def update_org(body: OrgIn, request: Request, user: Admin, db: Db):
    org = org_of(db, user)
    for k, v in body.model_dump().items():
        setattr(org, k, v)
    audit(db, request, user, "Changed organization settings", org.name)
    db.commit()
    tell_org_agents(db, org.id)
    return me_out(db, user)


# --- team -------------------------------------------------------------------------
class Invite(BaseModel):
    email: Email
    name: Name
    role: Literal["admin", "operator", "viewer"]


class MemberPatch(BaseModel):
    role: Literal["admin", "operator", "viewer"] | None = None
    active: bool | None = None


def member_out(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "role": u.role,
        "active": u.active,
        "pending": u.password_hash is None,
        "last_login_at": u.last_login_at,
    }


def editable(db, admin: User, id_: str) -> User:
    member = owned(db, User, id_, admin.org_id)
    if member.id == admin.id:
        raise HTTPException(400, "You can't change your own access")
    if member.role == "owner" or (member.role == "admin" and admin.role != "owner"):
        raise HTTPException(403, "Only the owner can change an admin")
    return member


@router.get("/team")
def team(user: CurrentUser, db: Db):
    rows = db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.created_at)).all()
    return [member_out(u) for u in rows]


@router.post("/team", status_code=201)
def invite(body: Invite, request: Request, user: Admin, db: Db):
    if body.role == "admin" and user.role != "owner":
        raise HTTPException(403, "Only the owner can add an admin")
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(409, "This email already has an account")
    member = User(org_id=user.org_id, email=body.email, name=body.name, role=body.role, active=True)
    db.add(member)
    db.flush()
    link = make_password_link(db, member, hours=72)
    audit(db, request, user, "Invited", f"{member.name} as {member.role}")
    db.commit()
    return {"member": member_out(member), "link": link}


@router.post("/team/{id_}/link")
def member_link(id_: str, request: Request, user: Admin, db: Db):
    member = editable(db, user, id_)
    link = make_password_link(db, member, hours=72)
    audit(db, request, user, "Made a password link for", member.name)
    db.commit()
    return {"link": link}


@router.patch("/team/{id_}")
def change_member(id_: str, body: MemberPatch, request: Request, user: Admin, db: Db):
    member = editable(db, user, id_)
    if body.role:
        if body.role == "admin" and user.role != "owner":
            raise HTTPException(403, "Only the owner can add an admin")
        member.role = body.role
        audit(db, request, user, "Changed the role of", f"{member.name} to {body.role}")
    if body.active is not None:
        member.active = body.active
        if not body.active:
            db.execute(delete(LoginSession).where(LoginSession.user_id == member.id))
        audit(db, request, user, "Turned on" if body.active else "Turned off", member.name)
    db.commit()
    return member_out(member)


@router.delete("/team/{id_}", status_code=204)
def remove_member(id_: str, request: Request, user: Admin, db: Db):
    member = editable(db, user, id_)
    audit(db, request, user, "Removed", member.name)
    db.delete(member)
    db.commit()


# --- notification channels ----------------------------------------------------------
class ChannelIn(BaseModel):
    kind: Literal["email", "webhook"]
    name: Name
    target: Annotated[str, Field(min_length=3, max_length=500)]
    min_severity: Literal["low", "medium", "high"] = "medium"
    kinds: Annotated[list[str], Field(max_length=60)] = []
    moment: Literal["raised", "confirmed"] = "raised"
    enabled: bool = True


def check_target(body: ChannelIn):
    if any(k not in KINDS and k != "connector" for k in body.kinds):
        raise HTTPException(422, "Unknown kind of alert")
    if body.kind == "email":
        try:
            TypeAdapter(Email).validate_python(body.target)
        except ValidationError:
            raise HTTPException(422, "Enter a valid email address") from None
    elif not body.target.startswith("https://"):
        raise HTTPException(422, "Webhook addresses must start with https://")


def channel_out(db, c: Channel) -> dict:
    last = db.scalar(
        select(Delivery)
        .where(Delivery.channel_id == c.id, Delivery.attempts > 0)
        .order_by(Delivery.created_at.desc())
        .limit(1)
    )
    return {
        "id": c.id,
        "kind": c.kind,
        "name": c.name,
        "target": c.target,
        "min_severity": c.min_severity,
        "kinds": c.kinds,
        "moment": c.moment,
        "enabled": c.enabled,
        "last": {"status": last.status, "error": last.error, "at": last.created_at} if last else None,
    }


@router.get("/channels")
def channels(user: Admin, db: Db):
    rows = db.scalars(select(Channel).where(Channel.org_id == user.org_id).order_by(Channel.created_at)).all()
    return {"channels": [channel_out(db, c) for c in rows], "email_enabled": bool(get_settings().smtp_host)}


@router.post("/channels", status_code=201)
def add_channel(body: ChannelIn, request: Request, user: Admin, db: Db):
    check_target(body)
    secret = secrets.token_urlsafe(32) if body.kind == "webhook" else ""
    c = Channel(org_id=user.org_id, secret_enc=encrypt(secret) if secret else "", **body.model_dump())
    db.add(c)
    audit(db, request, user, f"Added {body.kind} notifications", body.name)
    db.commit()
    return {**channel_out(db, c), "secret": secret}  # shown once


@router.put("/channels/{id_}")
def edit_channel(id_: str, body: ChannelIn, request: Request, user: Admin, db: Db):
    c = owned(db, Channel, id_, user.org_id)
    if c.kind != body.kind:
        raise HTTPException(400, "The kind can't be changed. Add a new one instead.")
    check_target(body)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    audit(db, request, user, "Changed notifications", c.name)
    db.commit()
    return channel_out(db, c)


@router.delete("/channels/{id_}", status_code=204)
def delete_channel(id_: str, request: Request, user: Admin, db: Db):
    c = owned(db, Channel, id_, user.org_id)
    audit(db, request, user, "Removed notifications", c.name)
    db.delete(c)
    db.commit()


@router.post("/channels/{id_}/test")
def test_channel(id_: str, user: Admin, db: Db):
    limiter.check(f"channeltest:{user.org_id}", 10, 600)
    c = owned(db, Channel, id_, user.org_id)
    org = org_of(db, user)
    try:
        if c.kind == "email":
            notify.send_email(c.target, "Pehrio test", f"Alerts for {org.name} will arrive at this address.")
        else:
            notify.send_webhook(
                c.target,
                decrypt(c.secret_enc),
                {"event": "test", "organization": org.name, "sent_at": utcnow().isoformat()},
            )
    except notify.DeliveryError as e:
        raise HTTPException(502, str(e)) from None
    return {"message": "Test sent"}


# --- audit ---------------------------------------------------------------------------
@router.get("/audit")
def audit_list(user: Admin, db: Db, page: Annotated[int, Field(ge=1)] = 1):
    q = select(AuditEntry).where(AuditEntry.org_id == user.org_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(AuditEntry.created_at.desc()).offset((page - 1) * 50).limit(50)).all()
    return {
        "total": total,
        "page": page,
        "pages": max(1, -(-total // 50)),
        "items": [
            {
                "id": a.id,
                "at": a.created_at,
                "actor": a.actor,
                "action": a.action,
                "target": a.target,
                "ip": a.ip,
            }
            for a in rows
        ],
    }


# --- phones -------------------------------------------------------------------------------
class PhoneIn(BaseModel):
    token: Annotated[str, Field(pattern=r"^Expo(nent)?PushToken\[[A-Za-z0-9_\-]{10,150}\]$")]
    min_severity: Literal["low", "medium", "high"] = "medium"


@router.put("/phone", status_code=204)
def register_phone(body: PhoneIn, user: CurrentUser, db: Db):
    p = db.scalar(select(Phone).where(Phone.token == body.token)) or Phone(token=body.token)
    p.org_id, p.user_id, p.min_severity = user.org_id, user.id, body.min_severity
    db.add(p)
    db.commit()


@router.delete("/phone", status_code=204)
def forget_phone(token: str, user: CurrentUser, db: Db):
    db.execute(delete(Phone).where(Phone.token == token, Phone.user_id == user.id))
    db.commit()
