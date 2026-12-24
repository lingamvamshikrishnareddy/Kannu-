from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import get_db, utcnow
from ..core.security import token_hash
from ..models import Agent, AuditEntry, LoginSession, Organization, User

COOKIE = "pehrio_session"
ROLES = ["viewer", "operator", "admin", "owner"]  # each one can do everything the one before it can

Db = Annotated[Session, Depends(get_db)]


def client_ip(request) -> str:
    if get_settings().trust_proxy:
        # The proxy appends the address it saw, so the last entry is the one that can be trusted.
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[-1].strip()[:64]
    return request.client.host if request.client else ""


def user_for_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.get(LoginSession, token_hash(token))
    if not row or row.expires_at < utcnow() or not row.user.active:
        return None
    # Sliding expiry, written at most once a day.
    full = timedelta(days=get_settings().session_days)
    if row.expires_at - utcnow() < full - timedelta(days=1):
        row.expires_at = utcnow() + full
        db.commit()
    return row.user


def bearer(headers) -> str:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def session_token(request: Request) -> str:
    """The phone app sends its token in a header; browsers use the cookie, which scripts can't read."""
    return bearer(request.headers) or request.cookies.get(COOKIE, "")


def current_user(request: Request, db: Db) -> User:
    # A custom header can't be sent by another website without a CORS yes, which is never given.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-pehrio") != "1":
        raise HTTPException(403, "Missing request header")
    user = user_for_token(db, session_token(request))
    if not user:
        raise HTTPException(401, "Sign in to continue")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def need(role: str):
    def check(user: CurrentUser) -> User:
        if ROLES.index(user.role) < ROLES.index(role):
            raise HTTPException(403, f"This needs the {role} role")
        return user

    return check


Operator = Annotated[User, Depends(need("operator"))]
Admin = Annotated[User, Depends(need("admin"))]


def current_agent(request: Request, db: Db) -> Agent:
    agent = agent_for_token(db, bearer(request.headers))
    if not agent:
        raise HTTPException(401, "Unknown connector. Pair it again.")
    return agent


def agent_for_token(db: Session, token: str) -> Agent | None:
    from sqlalchemy import select

    return db.scalar(select(Agent).where(Agent.token_hash == token_hash(token))) if token else None


CurrentAgent = Annotated[Agent, Depends(current_agent)]


def owned(db: Session, model, id_: str, org_id: str):
    """Loads a row of this organization, or answers 404 without hinting that another one owns it."""
    row = db.get(model, id_)
    if row is None or row.org_id != org_id:
        raise HTTPException(404, "Not found")
    return row


def org_of(db: Session, user: User) -> Organization:
    return db.get(Organization, user.org_id)


def audit(db: Session, request: Request, user: User, action: str, target: str = ""):
    db.add(AuditEntry(org_id=user.org_id, actor=user.name, action=action, target=target[:200], ip=client_ip(request)))
