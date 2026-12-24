"""Background work: send notifications, notice silent connectors, delete old data."""

import asyncio
import logging
from datetime import timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select

from ..core.db import SessionLocal, utcnow
from ..models import (
    Agent,
    Alert,
    AttendanceMark,
    Camera,
    EntryCheck,
    FaceJob,
    LoginSession,
    Organization,
    PasswordLink,
    SeenUpload,
    new_id,
)
from . import media, notify
from .alerts import raise_alert
from .hub import hub

log = logging.getLogger("pehrio.jobs")
AGENT_SILENT = timedelta(minutes=2)
FACE_PHOTO_LIFE = timedelta(days=2)


def send_notifications():
    with SessionLocal() as db:
        notify.run_due(db)
        notify.push_to_phones(db)


def check_agents():
    now = utcnow()
    with SessionLocal() as db:
        stale = db.scalars(
            select(Agent).where(
                Agent.token_hash.is_not(None),
                Agent.offline_alerted.is_(False),
                Agent.last_seen_at < now - AGENT_SILENT,
            )
        )
        for a in stale.all():
            a.offline_alerted = True
            for cam in db.scalars(select(Camera).join(Camera.recorder).where(Camera.recorder.has(agent_id=a.id))):
                cam.status, cam.status_detail = "offline", "The connector is offline"
            raise_alert(
                db,
                Alert(
                    org_id=a.org_id,
                    uid=new_id(),
                    kind="connector",
                    severity="high",
                    title=f"Connector offline: {a.name}",
                    source=a.name,
                    occurred_at=now,
                    detail="No camera on this connector is being watched. Check the computer, its power and internet.",
                ),
            )
            hub.publish(a.org_id, "cameras")


def clean_up():
    now = utcnow()
    with SessionLocal() as db:
        for org in db.scalars(select(Organization)).all():
            cutoff = now - timedelta(days=org.retention_days)
            old = db.scalars(select(Alert).where(Alert.org_id == org.id, Alert.occurred_at < cutoff).limit(5000)).all()
            for a in old:
                media.delete(a.snapshot)
                db.delete(a)
            for e in db.scalars(
                select(EntryCheck).where(EntryCheck.org_id == org.id, EntryCheck.created_at < cutoff).limit(5000)
            ).all():
                media.delete(e.photo)
                db.delete(e)
            db.commit()
        # Attendance is a business record: kept 400 days whatever the picture retention.
        db.execute(delete(AttendanceMark).where(AttendanceMark.occurred_at < now - timedelta(days=400)))
        for job in db.scalars(
            select(FaceJob).where(FaceJob.photo != "", FaceJob.created_at < now - FACE_PHOTO_LIFE)
        ).all():
            media.delete(job.photo)
            job.photo = ""
            if job.status == "pending":
                job.status, job.error = (
                    "failed",
                    "The connector was offline for two days. Add the photo again.",
                )
        db.execute(delete(LoginSession).where(LoginSession.expires_at < now))
        db.execute(delete(PasswordLink).where(PasswordLink.expires_at < now))
        db.execute(delete(SeenUpload).where(SeenUpload.created_at < now - timedelta(days=30)))
        db.commit()


async def _every(seconds: float, fn):
    while True:
        try:
            await run_in_threadpool(fn)
        except Exception:
            log.exception("job %s failed", fn.__name__)
        await asyncio.sleep(seconds)


def start() -> list[asyncio.Task]:
    return [
        asyncio.create_task(_every(5, send_notifications)),
        asyncio.create_task(_every(30, check_agents)),
        asyncio.create_task(_every(3600, clean_up)),
    ]
