"""Sends alerts out by email and webhook, with retries."""

import hashlib
import hmac
import ipaddress
import json
import logging
import smtplib
import socket
import ssl
import time
from datetime import timedelta
from email.message import EmailMessage
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import SEVERITIES
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.security import decrypt
from ..models import Alert, Channel, Delivery, Organization, Phone, PhonePush, User
from . import media

log = logging.getLogger("pehrio.notify")
RETRY_AFTER = [30, 120, 600, 3600]  # seconds; then the delivery is marked failed


class DeliveryError(Exception):
    pass


def queue_for_alert(db: Session, alert: Alert, moment: str = "raised"):
    """moment "confirmed" is for things that must wait for a person, such as doors and sirens."""
    rank = SEVERITIES.index(alert.severity)
    if moment == "raised" and db.scalar(select(Phone.id).where(Phone.org_id == alert.org_id).limit(1)):
        db.add(PhonePush(org_id=alert.org_id, alert_id=alert.id))
    channels = db.scalars(
        select(Channel).where(Channel.org_id == alert.org_id, Channel.enabled.is_(True), Channel.moment == moment)
    )
    for ch in channels:
        if rank >= SEVERITIES.index(ch.min_severity) and (not ch.kinds or alert.kind in ch.kinds):
            db.add(Delivery(org_id=alert.org_id, alert_id=alert.id, channel_id=ch.id))


def send_email(to: str, subject: str, text: str, image: bytes | None = None):
    s = get_settings()
    if not s.smtp_host:
        raise DeliveryError("Email is not set up on this server (PEHRIO_SMTP_HOST)")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, " ".join(subject.split())
    msg.set_content(text)
    if image:
        msg.add_attachment(image, maintype="image", subtype="jpeg", filename="snapshot.jpg")
    try:
        cls = smtplib.SMTP_SSL if s.smtp_port == 465 else smtplib.SMTP
        with cls(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            if s.smtp_tls and s.smtp_port != 465:
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        raise DeliveryError(f"Email failed: {e}") from e


def public_address(host: str, port: int) -> str:
    """Resolves a webhook host and refuses private addresses, so a webhook can't reach internal services."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise DeliveryError(f"Cannot find {host}") from e
    ips = {i[4][0] for i in infos}
    for ip in ips:
        addr = ipaddress.ip_address(ip.split("%")[0])
        if not addr.is_global or addr.is_multicast:
            raise DeliveryError(f"{host} is a private address, which webhooks may not use")
    return sorted(ips, key=lambda i: ":" in i)[0]


def send_webhook(url: str, secret: str, payload: dict):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise DeliveryError("Webhook addresses must start with https://")
    port = parts.port or 443
    ip = public_address(parts.hostname, port)
    body = json.dumps(payload).encode()
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    # Connect to the address that was checked, while TLS still verifies the real host name.
    netloc = f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}"
    try:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            r = client.post(
                urlunsplit(("https", netloc, parts.path or "/", parts.query, "")),
                content=body,
                headers={
                    "Host": parts.netloc.split("@")[-1],
                    "Content-Type": "application/json",
                    "User-Agent": "Pehrio-Webhook/1",
                    "X-Pehrio-Timestamp": ts,
                    "X-Pehrio-Signature": f"sha256={sig}",
                },
                extensions={"sni_hostname": parts.hostname},
            )
    except httpx.HTTPError as e:
        raise DeliveryError(f"Webhook failed: {type(e).__name__}") from e
    if not 200 <= r.status_code < 300:
        raise DeliveryError(f"Webhook answered {r.status_code}")


def alert_payload(alert: Alert, org: Organization, moment: str) -> dict:
    return {
        "event": "alert.confirmed" if moment == "confirmed" else "alert.created",
        "alert": {
            "id": alert.id,
            "kind": alert.kind,
            "severity": alert.severity,
            "title": alert.title,
            "detail": alert.detail,
            "camera": alert.source,
            "occurred_at": alert.occurred_at.isoformat(),
            "confirmed_by": alert.handled_by if moment == "confirmed" else None,
            "url": f"{get_settings().public_url}/alerts/{alert.id}",
        },
        "organization": org.name,
    }


def deliver(db: Session, d: Delivery):
    alert, ch = d.alert, d.channel
    org = db.get(Organization, d.org_id)
    if ch.kind == "email":
        from zoneinfo import ZoneInfo

        when = alert.occurred_at.astimezone(ZoneInfo(org.timezone)).strftime("%d %b %Y, %H:%M:%S")
        path = media.resolve(alert.snapshot)
        text = (
            f"{alert.title}\n\nWhere: {alert.source}\nWhen: {when} ({org.timezone})\n{alert.detail}\n\n"
            f"Open it: {get_settings().public_url}/alerts/{alert.id}\n"
        )
        send_email(ch.target, f"[{alert.severity}] {alert.title}", text, path.read_bytes() if path else None)
    else:
        send_webhook(ch.target, decrypt(ch.secret_enc), alert_payload(alert, org, ch.moment))


def run_due(db: Session, limit: int = 50) -> int:
    due = db.scalars(
        select(Delivery)
        .where(Delivery.status == "pending", Delivery.next_at <= utcnow())
        .order_by(Delivery.next_at)
        .limit(limit)
    ).all()
    for d in due:
        try:
            deliver(db, d)
            d.status, d.error = "sent", ""
        except Exception as e:
            if not isinstance(e, DeliveryError):
                log.exception("delivery %s", d.id)
            d.error = (str(e) or type(e).__name__)[:255]
            if d.attempts >= len(RETRY_AFTER):
                d.status = "failed"
            else:
                d.next_at = utcnow() + timedelta(seconds=RETRY_AFTER[d.attempts])
        d.attempts += 1
        db.commit()
    return len(due)


EXPO_PUSH = "https://exp.host/--/api/v2/push/send"


def push_to_phones(db: Session, limit: int = 20):
    """Phones get a title and place, never the picture: push messages pass through Expo, Google and Apple."""
    for p in db.scalars(select(PhonePush).order_by(PhonePush.created_at).limit(limit)).all():
        alert = db.get(Alert, p.alert_id)
        rank = SEVERITIES.index(alert.severity)
        phones = [
            f
            for f in db.scalars(select(Phone).join(User).where(Phone.org_id == p.org_id, User.active.is_(True)))
            if rank >= SEVERITIES.index(f.min_severity)
        ]
        done = True
        for i in range(0, len(phones), 100):
            batch = phones[i : i + 100]
            messages = [
                {
                    "to": f.token,
                    "title": alert.title,
                    "body": alert.source,
                    "sound": "default",
                    "priority": "high" if alert.severity == "high" else "default",
                    "channelId": "alerts",
                    "data": {"alert": alert.id},
                }
                for f in batch
            ]
            try:
                r = httpx.post(EXPO_PUSH, json=messages, timeout=15)
                r.raise_for_status()
                for f, ticket in zip(batch, r.json().get("data", []), strict=False):
                    if ticket.get("details", {}).get("error") == "DeviceNotRegistered":
                        db.delete(f)  # the app was removed from that phone
            except (httpx.HTTPError, ValueError) as e:
                log.warning("phone push failed: %s", type(e).__name__)
                done = False
        p.tries += 1
        if done or p.tries >= 5:
            db.delete(p)
        db.commit()
