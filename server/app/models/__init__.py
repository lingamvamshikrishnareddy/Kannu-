"""Database tables. Every tenant-owned row carries org_id, and every query filters on it."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.db import Base, UTCDateTime, utcnow


def new_id() -> str:
    return uuid.uuid4().hex


class Row(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class OrgRow(Row):
    __abstract__ = True
    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


class Organization(Row):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    retention_days: Mapped[int] = mapped_column(default=30)
    shift_start: Mapped[str] = mapped_column(String(5), default="09:30")
    grace_minutes: Mapped[int] = mapped_column(default=10)


class User(OrgRow):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(16))  # owner | admin | operator | viewer
    password_hash: Mapped[str | None] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    org: Mapped[Organization] = relationship()


class LoginSession(Base):
    __tablename__ = "login_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    user: Mapped[User] = relationship()


class PasswordLink(Base):
    """One-time link that lets an invited or locked-out person choose a password."""

    __tablename__ = "password_links"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Agent(OrgRow):
    __tablename__ = "agents"
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    pairing_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    version: Mapped[str] = mapped_column(String(32), default="")
    platform: Mapped[str] = mapped_column(String(120), default="")
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    offline_alerted: Mapped[bool] = mapped_column(default=False)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)


class Recorder(OrgRow):
    __tablename__ = "recorders"
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    brand: Mapped[str] = mapped_column(String(24))
    host: Mapped[str] = mapped_column(String(255), default="")
    port: Mapped[int] = mapped_column(default=554)
    username: Mapped[str] = mapped_column(String(120), default="")
    password_enc: Mapped[str] = mapped_column(Text, default="")
    cameras: Mapped[list["Camera"]] = relationship(
        back_populates="recorder",
        cascade="all, delete-orphan",
        order_by="Camera.channel",
        passive_deletes=True,
    )


class Camera(OrgRow):
    __tablename__ = "cameras"
    recorder_id: Mapped[str] = mapped_column(ForeignKey("recorders.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    channel: Mapped[int] = mapped_column(default=1)
    stream_url_enc: Mapped[str] = mapped_column(Text, default="")  # only for brand "custom"
    enabled: Mapped[bool] = mapped_column(default=True)
    attendance: Mapped[str] = mapped_column(String(8), default="off")  # off | in | out | both
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting | online | offline
    status_detail: Mapped[str] = mapped_column(String(255), default="")
    last_frame_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    snapshot: Mapped[str] = mapped_column(String(255), default="")
    levels: Mapped[dict] = mapped_column(JSON, default=dict)  # rule id -> {"count", "capacity"}, newest
    recorder: Mapped[Recorder] = relationship(back_populates="cameras")
    rules: Mapped[list["Rule"]] = relationship(
        back_populates="camera",
        cascade="all, delete-orphan",
        order_by="Rule.created_at",
        passive_deletes=True,
    )


class Rule(OrgRow):
    __tablename__ = "rules"
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(24))
    enabled: Mapped[bool] = mapped_column(default=True)
    severity: Mapped[str] = mapped_column(String(8), default="medium")  # low | medium | high
    zone: Mapped[list] = mapped_column(JSON, default=list)  # [[x, y], ...] as fractions of the picture
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    schedule: Mapped[dict | None] = mapped_column(JSON)  # {"days": [0-6, Monday first], "start", "end"}
    cooldown_seconds: Mapped[int] = mapped_column(default=120)
    camera: Mapped[Camera] = relationship(back_populates="rules")


class Alert(OrgRow):
    __tablename__ = "alerts"
    uid: Mapped[str] = mapped_column(String(64), unique=True)  # made by the agent, so retries never duplicate
    camera_id: Mapped[str | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), index=True)
    rule_id: Mapped[str | None] = mapped_column(ForeignKey("rules.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(String(500), default="")
    source: Mapped[str] = mapped_column(String(120), default="")  # camera name when it happened
    status: Mapped[str] = mapped_column(String(12), default="new")  # new | confirmed | dismissed
    note: Mapped[str] = mapped_column(Text, default="")
    handled_by: Mapped[str] = mapped_column(String(120), default="")
    handled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime)
    snapshot: Mapped[str] = mapped_column(String(255), default="")
    __table_args__ = (Index("ix_alerts_org_occurred", "org_id", "occurred_at"),)


class Person(OrgRow):
    __tablename__ = "people"
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(40))
    department: Mapped[str] = mapped_column(String(80), default="")
    active: Mapped[bool] = mapped_column(default=True)
    consent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    consent_by: Mapped[str] = mapped_column(String(120), default="")
    faces: Mapped[list["FaceTemplate"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_people_org_code"),)


class FaceTemplate(OrgRow):
    """Numbers that describe a face, encrypted. The enrolment photo itself is deleted once these exist."""

    __tablename__ = "face_templates"
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(40))
    embedding_enc: Mapped[str] = mapped_column(Text)


class FaceJob(OrgRow):
    __tablename__ = "face_jobs"
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    photo: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | done | failed
    error: Mapped[str] = mapped_column(String(255), default="")


class AttendanceMark(OrgRow):
    __tablename__ = "attendance_marks"
    uid: Mapped[str] = mapped_column(String(64), unique=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id", ondelete="CASCADE"), index=True)
    camera_id: Mapped[str | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    direction: Mapped[str] = mapped_column(String(8))  # in | out | both
    source: Mapped[str] = mapped_column(String(120))  # camera name, or who entered it by hand
    manual: Mapped[bool] = mapped_column(default=False)
    score: Mapped[float | None] = mapped_column()
    note: Mapped[str] = mapped_column(String(255), default="")
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime)
    __table_args__ = (Index("ix_marks_org_occurred", "org_id", "occurred_at"),)


class CountBucket(OrgRow):
    """People or vehicles counted across a line, per hour."""

    __tablename__ = "count_buckets"
    camera_id: Mapped[str] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    hour: Mapped[datetime] = mapped_column(UTCDateTime)
    what: Mapped[str] = mapped_column(String(12), default="people")  # people | vehicles
    entered: Mapped[int] = mapped_column(default=0)
    exited: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("camera_id", "hour", "what", name="uq_count_camera_hour"),)


class SeenUpload(Base):
    """Ids of count uploads already added, so that a retried upload is not counted twice."""

    __tablename__ = "seen_uploads"
    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Channel(OrgRow):
    __tablename__ = "channels"
    kind: Mapped[str] = mapped_column(String(12))  # email | webhook
    name: Mapped[str] = mapped_column(String(120))
    target: Mapped[str] = mapped_column(String(500))
    secret_enc: Mapped[str] = mapped_column(Text, default="")
    min_severity: Mapped[str] = mapped_column(String(8), default="medium")
    kinds: Mapped[list] = mapped_column(JSON, default=list)  # empty means every kind
    moment: Mapped[str] = mapped_column(String(12), default="raised")  # raised | confirmed (by a person)
    enabled: Mapped[bool] = mapped_column(default=True)


class Phone(OrgRow):
    """A phone that gets alerts through Expo's push service."""

    __tablename__ = "phones"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(200), unique=True)
    min_severity: Mapped[str] = mapped_column(String(8), default="medium")


class PhonePush(OrgRow):
    __tablename__ = "phone_pushes"
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    tries: Mapped[int] = mapped_column(default=0)


class Delivery(OrgRow):
    __tablename__ = "deliveries"
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | sent | failed
    attempts: Mapped[int] = mapped_column(default=0)
    next_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str] = mapped_column(String(255), default="")
    alert: Mapped[Alert] = relationship()
    channel: Mapped[Channel] = relationship()
    __table_args__ = (Index("ix_deliveries_due", "status", "next_at"),)


class EntryCheck(OrgRow):
    """One person at an entrance: passed on by the random draw, or checked by a guard."""

    __tablename__ = "entry_checks"
    gate: Mapped[str] = mapped_column(String(80), default="")
    reason: Mapped[str] = mapped_column(String(12))  # random | alarm | request
    result: Mapped[str] = mapped_column(String(16), default="open")  # see api/entry.py
    subject: Mapped[str] = mapped_column(String(120), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    photo: Mapped[str] = mapped_column(String(255), default="")
    guard: Mapped[str] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    __table_args__ = (Index("ix_entry_org_created", "org_id", "created_at"),)


class AuditEntry(OrgRow):
    __tablename__ = "audit_entries"
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(200), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
