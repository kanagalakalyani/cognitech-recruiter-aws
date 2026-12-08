import re

from app.models import LoginEvent, OutboundEmail
from tests.conftest import TEST_PASSWORD, login


def _link_token(db, email: str) -> str:
    """The token from the latest set-password email sent to this address."""
    db.expire_all()
    mail = db.query(OutboundEmail).filter_by(to_email=email).order_by(OutboundEmail.created_at.desc(), OutboundEmail.id.desc()).first()
    assert mail is not None, "no email sent"
    return re.search(r"/set-password/(\S+)", mail.text).group(1)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_login_with_password(client, db, users):
    u = users["recruiter"]
    r = login(client, "  " + u.email.upper() + " ")
    assert r.status_code == 200
    assert client.get("/api/me", headers=_bearer(r.json()["token"])).json()["email"] == u.email
    db.refresh(u)
    assert u.last_login_at is not None
    assert r.json()["user"]["has_password"] is True


def test_bad_logins_all_look_the_same_and_are_logged(client, db, users):
    u = users["recruiter"]
    wrong = login(client, u.email, "not-the-password1")
    unknown = login(client, "nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Incorrect email or password"}

    users["payroll"].is_active = False
    db.commit()
    assert login(client, users["payroll"].email).status_code == 401
    # Email-only (old dev) login no longer works.
    assert client.post("/api/auth/login", json={"email": u.email}).status_code == 401

    reasons = {e.reason for e in db.query(LoginEvent).filter_by(success=False)}
    assert reasons == {"wrong_password", "unknown_email", "inactive"}


def test_forgot_password_link_signs_in_once_and_ends_old_sessions(client, db, users, clock):
    u = users["onboarding"]
    old = login(client, u.email).json()["token"]

    assert client.post("/api/auth/forgot-password", json={"email": u.email}).json() == {"ok": True}
    # Unknown addresses get the same answer and no email.
    assert client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"}).json() == {"ok": True}
    assert db.query(OutboundEmail).filter_by(to_email="nobody@example.com").count() == 0

    token = _link_token(db, u.email)
    assert client.get(f"/api/auth/set-password/{token}").json() == {"name": u.name, "email": u.email, "purpose": "reset"}
    assert client.post("/api/auth/set-password", json={"token": token, "password": "short1"}).status_code == 422

    clock.advance(seconds=5)
    r = client.post("/api/auth/set-password", json={"token": token, "password": "Brand-new-pass-9"})
    assert r.status_code == 200
    assert client.get("/api/me", headers=_bearer(r.json()["token"])).status_code == 200
    # The session from before the reset is signed out, and the link can't be used again.
    assert client.get("/api/me", headers=_bearer(old)).status_code == 401
    assert client.post("/api/auth/set-password", json={"token": token, "password": "Another-pass-9"}).status_code == 400
    assert login(client, u.email).status_code == 401
    assert login(client, u.email, "Brand-new-pass-9").status_code == 200


def test_reset_link_expires_after_an_hour(client, db, users):
    from app import passwords
    from app.util import sign

    u = users["payroll"]
    expired = sign({"t": "pwset", "p": "reset", "uid": u.id, "fp": passwords._fingerprint(u)}, ttl_seconds=-1)
    assert client.get(f"/api/auth/set-password/{expired}").status_code == 400


def test_change_password(client, db, users, clock):
    u = users["marketing"]
    token = login(client, u.email).json()["token"]
    h = _bearer(token)
    assert client.post("/api/auth/change-password", json={"current_password": "wrong", "new_password": "Changed-pass-1"}, headers=h).status_code == 400
    assert client.post("/api/auth/change-password", json={"current_password": TEST_PASSWORD, "new_password": "abc"}, headers=h).status_code == 422
    clock.advance(seconds=5)
    r = client.post("/api/auth/change-password", json={"current_password": TEST_PASSWORD, "new_password": "Changed-pass-1"}, headers=h)
    assert r.status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401
    assert client.get("/api/me", headers=_bearer(r.json()["token"])).status_code == 200
    assert login(client, u.email, "Changed-pass-1").status_code == 200


def test_new_user_is_emailed_an_invite(client, db, auth):
    r = client.post("/api/users", json={"name": "New Person", "email": "new.person@example.com", "role": "payroll"}, headers=auth("admin"))
    assert r.status_code == 200 and r.json()["has_password"] is False
    assert login(client, "new.person@example.com", "").status_code == 401

    token = _link_token(db, "new.person@example.com")
    assert client.get(f"/api/auth/set-password/{token}").json()["purpose"] == "invite"
    assert client.post("/api/auth/set-password", json={"token": token, "password": "First-pass-77"}).status_code == 200
    assert login(client, "new.person@example.com", "First-pass-77").status_code == 200


def test_admin_sends_links_and_sees_login_history(client, db, auth, users):
    target = users["immigration"]
    login(client, target.email)
    login(client, target.email, "bad-guess-123")

    for role in ("recruiter", "ta_lead", "payroll"):
        assert client.post(f"/api/users/{target.id}/password-link", headers=auth(role)).status_code == 403
        assert client.get(f"/api/users/{target.id}/logins", headers=auth(role)).status_code == 403

    r = client.post(f"/api/users/{target.id}/password-link", headers=auth("admin"))
    assert r.status_code == 200 and r.json()["purpose"] == "reset" and "/set-password/" in r.json()["url"]

    hist = client.get(f"/api/users/{target.id}/logins", headers=auth("admin")).json()
    assert [(h["success"], h["reason"]) for h in hist[:2]] == [(False, "wrong_password"), (True, "password")]
    assert client.get("/api/users", headers=auth("admin")).json()[0].keys() >= {"last_login_at", "has_password"}
