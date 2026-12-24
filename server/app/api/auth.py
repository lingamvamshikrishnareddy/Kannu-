from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import delete, select

from ..core.config import get_settings
from ..core.db import utcnow
from ..core.security import hash_password, new_token, token_hash, verify_password
from ..models import LoginSession, Organization, PasswordLink, User
from ..services import notify
from ..services.limits import limiter
from .deps import COOKIE, CurrentUser, Db, audit, client_ip, org_of, session_token

router = APIRouter(prefix="/auth", tags=["auth"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, Field(min_length=10, max_length=200)]
Email = Annotated[EmailStr, AfterValidator(str.lower)]


def check_timezone(v: str) -> str:
    from zoneinfo import available_timezones

    if v not in available_timezones():
        raise ValueError("Unknown time zone")
    return v


TimeZone = Annotated[str, AfterValidator(check_timezone)]


class SignUp(BaseModel):
    organization: Name
    name: Name
    email: Email
    password: Password
    timezone: TimeZone = "UTC"


class SignIn(BaseModel):
    email: Email
    password: Annotated[str, Field(max_length=200)]
    app: bool = False  # the phone app asks for the token itself instead of a cookie


class Forgot(BaseModel):
    email: Email


class SetPassword(BaseModel):
    token: Annotated[str, Field(max_length=200)]
    password: Password


class ChangePassword(BaseModel):
    current: Annotated[str, Field(max_length=200)]
    password: Password


def start_session(db, request: Request, response: Response, user: User, cookie: bool = True) -> str:
    s = get_settings()
    token = new_token()
    db.add(
        LoginSession(
            token_hash=token_hash(token),
            user_id=user.id,
            ip=client_ip(request),
            expires_at=utcnow() + timedelta(days=s.session_days),
            user_agent=request.headers.get("user-agent", "")[:255],
        )
    )
    user.last_login_at = utcnow()
    if cookie:
        response.set_cookie(
            COOKIE,
            token,
            max_age=s.session_days * 86400,
            httponly=True,
            samesite="lax",
            secure=s.cookie_secure,
            path="/",
        )
    return token


def me_out(db, user: User) -> dict:
    org = org_of(db, user)
    return {
        "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role},
        "organization": {
            "id": org.id,
            "name": org.name,
            "timezone": org.timezone,
            "retention_days": org.retention_days,
            "shift_start": org.shift_start,
            "grace_minutes": org.grace_minutes,
        },
        "email_enabled": bool(get_settings().smtp_host),
    }


def make_password_link(db, user: User, hours: int) -> str:
    token = new_token()
    db.execute(delete(PasswordLink).where(PasswordLink.user_id == user.id))
    db.add(PasswordLink(token_hash=token_hash(token), user_id=user.id, expires_at=utcnow() + timedelta(hours=hours)))
    return f"{get_settings().public_url}/set-password#{token}"


@router.get("/options")
def options():
    return {"signup": get_settings().allow_signup, "email_enabled": bool(get_settings().smtp_host)}


@router.post("/signup", status_code=201)
def signup(body: SignUp, request: Request, response: Response, db: Db):
    if not get_settings().allow_signup:
        raise HTTPException(403, "Sign-up is closed on this server. Ask an admin for an invite.")
    limiter.check(f"signup:{client_ip(request)}", 10, 3600)
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(409, "This email already has an account. Sign in instead.")
    org = Organization(name=body.organization, timezone=body.timezone)
    db.add(org)
    db.flush()
    user = User(
        org_id=org.id,
        email=body.email,
        name=body.name,
        role="owner",
        password_hash=hash_password(body.password),
        active=True,
    )
    db.add(user)
    db.flush()
    start_session(db, request, response, user)
    audit(db, request, user, "Created the organization", org.name)
    db.commit()
    return me_out(db, user)


@router.post("/signin")
def signin(body: SignIn, request: Request, response: Response, db: Db):
    ip = client_ip(request)
    limiter.check(f"signin-ip:{ip}", 60, 900)
    limiter.check(f"signin:{ip}:{body.email}", 8, 900)
    limiter.check(f"signin-account:{body.email}", 50, 3600)
    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(body.password, user.password_hash if user else None) or not user.active:
        raise HTTPException(401, "Email or password is wrong")
    limiter.reset(f"signin:{ip}:{body.email}")
    token = start_session(db, request, response, user, cookie=not body.app)
    audit(db, request, user, "Signed in")
    db.commit()
    return me_out(db, user) | ({"token": token} if body.app else {})


@router.post("/signout", status_code=204)
def signout(request: Request, response: Response, user: CurrentUser, db: Db):
    db.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash(session_token(request))))
    db.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser, db: Db):
    return me_out(db, user)


@router.post("/forgot", status_code=202)
def forgot(body: Forgot, request: Request, db: Db):
    limiter.check(f"forgot:{client_ip(request)}", 10, 3600)
    if not get_settings().smtp_host:
        raise HTTPException(400, "This server can't send email. Ask an admin for a new password link.")
    limiter.check(f"forgot:{body.email}", 3, 3600)
    user = db.scalar(select(User).where(User.email == body.email, User.active.is_(True)))
    if user:
        link = make_password_link(db, user, hours=1)
        db.commit()
        try:
            notify.send_email(
                user.email,
                "Choose a new Pehrio password",
                f"Open this link within one hour to choose a new password:\n\n{link}\n\n"
                "If you did not ask for this, ignore this email.",
            )
        except notify.DeliveryError:
            raise HTTPException(502, "The email could not be sent. Try again later.") from None
    return {"message": "If that email has an account, a link is on its way."}


@router.post("/set-password")
def set_password(body: SetPassword, request: Request, response: Response, db: Db):
    limiter.check(f"setpw:{client_ip(request)}", 20, 3600)
    link = db.get(PasswordLink, token_hash(body.token))
    if not link or link.expires_at < utcnow():
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    user = db.get(User, link.user_id)
    if not user.active:
        raise HTTPException(403, "This account is turned off")
    user.password_hash = hash_password(body.password)
    db.delete(link)
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    start_session(db, request, response, user)
    audit(db, request, user, "Set a password by link")
    db.commit()
    return me_out(db, user)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePassword, request: Request, user: CurrentUser, db: Db):
    limiter.check(f"changepw:{user.id}", 10, 900)
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(400, "Your current password is wrong")
    user.password_hash = hash_password(body.password)
    db.execute(
        delete(LoginSession).where(
            LoginSession.user_id == user.id, LoginSession.token_hash != token_hash(session_token(request))
        )
    )
    audit(db, request, user, "Changed their password")
    db.commit()
