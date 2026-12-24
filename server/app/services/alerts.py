from sqlalchemy.orm import Session

from ..models import Alert
from . import notify
from .hub import hub


def alert_out(a: Alert) -> dict:
    return {
        "id": a.id,
        "camera_id": a.camera_id,
        "rule_id": a.rule_id,
        "kind": a.kind,
        "severity": a.severity,
        "title": a.title,
        "detail": a.detail,
        "source": a.source,
        "status": a.status,
        "note": a.note,
        "handled_by": a.handled_by,
        "handled_at": a.handled_at,
        "occurred_at": a.occurred_at,
        "has_snapshot": bool(a.snapshot),
    }


def raise_alert(db: Session, alert: Alert):
    db.add(alert)
    db.flush()
    notify.queue_for_alert(db, alert)
    db.commit()
    out = alert_out(alert)
    out["occurred_at"] = alert.occurred_at.isoformat()
    hub.publish(alert.org_id, "alert", alert=out)
