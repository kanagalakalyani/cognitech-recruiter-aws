from __future__ import annotations

import re

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import get_db
from ..deps import client_ip, current_user, require_roles
from ..models import LoginEvent, Notification, OutboundEmail, User
from ..passwords import password_problem, send_link, set_password, user_for_link, verify_password
from ..serializers import row, user as ser_user
from ..util import now, sign

router = APIRouter(prefix="/api", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str = ""


BAD_LOGIN = "Incorrect email or password"
BAD_LINK = "This link is invalid, has expired or has already been used. Request a new one from the sign-in page."


def _session_token(u: User) -> str:
    return sign({"t": "session", "uid": u.id, "iat": int(now().timestamp())}, ttl_seconds=get_settings().token_ttl_hours * 3600)


def _log_attempt(db: Session, request: Request, email: str, u: User | None, success: bool, reason: str) -> None:
    db.add(LoginEvent(user_id=u.id if u else None, email=email[:200], success=success, reason=reason, ip=client_ip(request),
                      user_agent=(request.headers.get("user-agent") or "")[:300] or None, at=now()))


def _signed_in(db: Session, request: Request, u: User, how: str) -> dict:
    u.last_login_at = now()
    _log_attempt(db, request, u.email, u, True, how)
    audit(db, "auth.login", "user", u.id, u.id, {"mode": how}, ip=client_ip(request))
    db.commit()
    return {"token": _session_token(u), "user": ser_user(u)}


def _password_mode() -> None:
    if get_settings().auth_mode == "oidc":
        raise HTTPException(400, "Password sign-in is turned off; sign in with SSO")


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    _password_mode()
    email = body.email.strip().lower()
    u = db.query(User).filter(User.email == email).one_or_none()
    ok = verify_password(body.password, u.password_hash if u else None)
    reason = None
    if u is None:
        reason = "unknown_email"
    elif not ok:
        reason = "no_password" if not u.password_hash else "wrong_password"
    elif not u.is_active:
        reason = "inactive"
    if reason:
        _log_attempt(db, request, email, u, False, reason)
        db.commit()
        # The same message whatever went wrong, so the form doesn't reveal which emails have accounts.
        raise HTTPException(401, BAD_LOGIN)
    return _signed_in(db, request, u, "password")


@router.get("/auth/config")
def auth_config():
    s = get_settings()
    return {"mode": "oidc" if s.auth_mode == "oidc" else "password", "issuer": s.oidc_issuer, "client_id": s.oidc_client_id}


class ForgotIn(BaseModel):
    email: str


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    """Email a reset link if the address belongs to an active user. The answer is the same either way."""
    _password_mode()
    u = db.query(User).filter(User.email == body.email.strip().lower(), User.is_active.is_(True)).one_or_none()
    if u is not None:
        recent = (
            db.query(OutboundEmail)
            .filter(OutboundEmail.user_id == u.id, OutboundEmail.kind == "system", OutboundEmail.subject.like("Reset your %"),
                    OutboundEmail.created_at >= now() - timedelta(minutes=2))
            .first()
        )
        if recent is None:
            send_link(db, u, "reset")
            audit(db, "auth.reset_requested", "user", u.id, None, {}, ip=client_ip(request))
            db.commit()
    return {"ok": True}


@router.get("/auth/set-password/{token}")
def check_link(token: str, db: Session = Depends(get_db)):
    found = user_for_link(db, token)
    if found is None:
        raise HTTPException(400, BAD_LINK)
    u, purpose = found
    return {"name": u.name, "email": u.email, "purpose": purpose}


class SetPasswordIn(BaseModel):
    token: str
    password: str


@router.post("/auth/set-password")
def use_link(body: SetPasswordIn, request: Request, db: Session = Depends(get_db)):
    """Set a password from an invite or reset link, then sign the user in."""
    _password_mode()
    found = user_for_link(db, body.token)
    if found is None:
        raise HTTPException(400, BAD_LINK)
    u, purpose = found
    problem = password_problem(body.password, u.email)
    if problem:
        raise HTTPException(422, problem)
    set_password(u, body.password)
    audit(db, "auth.password_set", "user", u.id, u.id, {"via": purpose}, ip=client_ip(request))
    return _signed_in(db, request, u, f"{purpose}_link")


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, request: Request, db: Session = Depends(get_db), u: User = Depends(current_user)):
    """Change your own password. Other signed-in devices are signed out; this one gets a fresh session."""
    _password_mode()
    if not verify_password(body.current_password, u.password_hash):
        raise HTTPException(400, "Your current password is incorrect")
    problem = password_problem(body.new_password, u.email)
    if problem:
        raise HTTPException(422, problem)
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password different from your current one")
    set_password(u, body.new_password)
    audit(db, "auth.password_changed", "user", u.id, u.id, {}, ip=client_ip(request))
    db.commit()
    return {"token": _session_token(u)}


@router.get("/me")
def me(u: User = Depends(current_user)):
    return ser_user(u)


@router.get("/users")
def users(db: Session = Depends(get_db), u: User = Depends(current_user)):
    return [ser_user(x) for x in db.query(User).order_by(User.name).all()]


class UserIn(BaseModel):
    name: str | None = None
    email: str | None = None
    role: str | None = None
    is_active: bool | None = None
    digest_enabled: bool | None = None
    digest_prefs: dict | None = None


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_identity(db: Session, changes: dict, uid: int | None = None) -> None:
    """Trim and check a user's name and email; the email is unique and is what they sign in with."""
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(422, "Name can't be empty")
        if len(changes["name"]) > 120:
            raise HTTPException(422, "Name is too long")
    if "email" in changes:
        changes["email"] = changes["email"].strip().lower()
        if not EMAIL_RE.match(changes["email"]) or len(changes["email"]) > 200:
            raise HTTPException(422, "Enter a valid email address")
        if db.query(User).filter(User.email == changes["email"], User.id != uid).first():
            raise HTTPException(409, "Another user already has that email")


@router.post("/users")
def create_user(body: UserIn, db: Session = Depends(get_db), u: User = Depends(require_roles("admin"))):
    data = {"name": body.name or "", "email": body.email or ""}
    _clean_identity(db, data)
    nu = User(name=data["name"], email=data["email"], role=body.role or "recruiter")
    db.add(nu)
    db.flush()
    audit(db, "user.created", "user", nu.id, u.id, {"role": nu.role})
    if get_settings().auth_mode != "oidc":
        send_link(db, nu, "invite")
    db.commit()
    return ser_user(nu)


@router.post("/users/{uid}/password-link")
def send_password_link(uid: int, db: Session = Depends(get_db), u: User = Depends(require_roles("admin"))):
    """Email the user a link to set their password: an invite if they've never set one, otherwise a reset."""
    _password_mode()
    target = db.get(User, uid)
    if target is None:
        raise HTTPException(404)
    if not target.is_active:
        raise HTTPException(409, "Reactivate this user first")
    purpose = "reset" if target.password_hash else "invite"
    url = send_link(db, target, purpose)
    audit(db, "auth.password_link_sent", "user", uid, u.id, {"purpose": purpose})
    db.commit()
    return {"purpose": purpose, "email": target.email, "url": url}


@router.get("/users/{uid}/logins")
def login_history(uid: int, db: Session = Depends(get_db), u: User = Depends(require_roles("admin"))):
    if db.get(User, uid) is None:
        raise HTTPException(404)
    rows = db.query(LoginEvent).filter_by(user_id=uid).order_by(LoginEvent.at.desc(), LoginEvent.id.desc()).limit(50).all()
    return [{"at": r.at, "success": r.success, "reason": r.reason, "ip": r.ip, "user_agent": r.user_agent} for r in rows]


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserIn, db: Session = Depends(get_db), u: User = Depends(current_user)):
    target = db.get(User, uid)
    if target is None:
        raise HTTPException(404)
    changes = body.model_dump(exclude_none=True)
    if uid != u.id and u.role != "admin":
        raise HTTPException(403)
    # Only admins change names, emails, roles and access; everyone else only their own digest.
    if u.role != "admin":
        changes = {k: v for k, v in changes.items() if k in ("digest_enabled", "digest_prefs")}
    _clean_identity(db, changes, uid)
    for k, v in changes.items():
        setattr(target, k, v)
    audit(db, "user.updated", "user", uid, u.id, changes)
    db.commit()
    return ser_user(target)


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), u: User = Depends(current_user)):
    rows = db.query(Notification).filter_by(user_id=u.id).order_by(Notification.created_at.desc()).limit(50).all()
    return {"unread": sum(1 for n in rows if not n.read), "items": [row(n) for n in rows]}


@router.post("/notifications/read")
def read_all(db: Session = Depends(get_db), u: User = Depends(current_user)):
    db.query(Notification).filter_by(user_id=u.id, read=False).update({Notification.read: True})
    db.commit()
    return {"ok": True}
