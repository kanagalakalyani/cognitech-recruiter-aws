"""Offer letters: Onboarding uploads a PDF once, Payroll approves it, Onboarding emails it to the candidate."""
from datetime import datetime, timedelta

from app.models import Interaction, OfferLetter, OutboundEmail, Ticket
from app.util import now, to_local

PDF = b"%PDF-1.4\n" + b"0" * 2048 + b"\n%%EOF"


def _onboarding_candidate(db, make_candidate):
    c = make_candidate(stage="onboarding")
    db.add(Ticket(team="onboarding", kind="onboarding", subject="Onboard", candidate_id=c.id, due_at=now() + timedelta(days=1)))
    db.commit()
    return c


def _upload(client, h, cid, data=PDF, ctype="application/pdf", notes="Rate $70/hr, start Nov 3"):
    return client.post(f"/api/candidates/{cid}/offer-letters", files={"file": ("offer.pdf", data, ctype)}, data={"notes": notes}, headers=h)


def _token_from_email(db, approver):
    e = db.query(OutboundEmail).filter_by(to_email=approver.email).order_by(OutboundEmail.created_at.desc()).first()
    assert e is not None and "Approval needed: offer letter" in e.subject
    url = next(w for w in e.text.split() if "/api/public/offer-approval/" in w)
    return url.split("/api/public/offer-approval/")[1]


def test_upload_requires_pdf_and_editor_role(client, auth, db, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    assert _upload(client, auth("recruiter"), c.id).status_code == 403
    assert _upload(client, auth("ta_lead"), c.id).status_code == 403
    r = _upload(client, auth("onboarding"), c.id, data=b"hello" * 100, ctype="text/plain")
    assert r.status_code == 422 and "PDF" in r.json()["detail"]
    r = _upload(client, auth("onboarding"), c.id)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "uploaded" and "storage_key" not in r.json()


def test_submit_emails_approver_and_approve_from_email_link(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]

    # The candidate page lists the letter and who can approve it.
    d = client.get(f"/api/candidates/{c.id}", headers=h).json()
    assert d["offer_letters"][0]["id"] == oid
    assert {a["role"] for a in d["offer_approvers"]} == {"payroll"}

    approver = users["payroll"]
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": approver.id}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending_approval"

    token = _token_from_email(db, approver)
    page = client.get(f"/api/public/offer-approval/{token}")
    assert page.status_code == 200 and "confirm my approval" in page.text
    # Payroll decides from Onboarding's notes; the PDF isn't linked or served.
    assert "Rate $70/hr" in page.text and "offer.pdf" not in page.text
    assert not client.get(f"/api/public/offer-approval/{token}/file").content.startswith(b"%PDF")

    # Approving without ticking the confirmation box is refused.
    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "approve"})
    assert "confirmation box" in r.text
    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "approve", "confirm": "1"})
    assert "approved" in r.text

    db.expire_all()
    o = db.get(OfferLetter, oid)
    assert o.status == "approved" and o.decided_via == "email"
    # The submitter is told by email; the decision is on the timeline.
    assert db.query(OutboundEmail).filter_by(to_email=users["onboarding"].email).filter(OutboundEmail.subject.like("Offer letter approved%")).count() == 1
    assert db.query(Interaction).filter_by(candidate_id=c.id, type="offer_letter").count() == 3
    # The link can't be used twice.
    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "reject", "note": "late"})
    assert "already approved" in r.text


def test_reject_in_app_requires_reason_and_only_assigned_approver(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)

    # Only the assigned Payroll approver decides: not Onboarding, a TA lead or an admin.
    for role in ("onboarding", "ta_lead", "admin"):
        assert client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "approve"}, headers=auth(role)).status_code == 403
    payroll = auth("payroll")
    # The approver can open the candidate even without a Payroll ticket.
    assert client.get(f"/api/candidates/{c.id}", headers=payroll).status_code == 200
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "reject"}, headers=payroll)
    assert r.status_code == 422
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "reject", "note": "Wrong start date"}, headers=payroll)
    assert r.status_code == 200 and r.json()["status"] == "rejected"

    # After a rejection a corrected version can be uploaded and submitted again.
    oid2 = _upload(client, h, c.id).json()["id"]
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid2}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    assert r.status_code == 200


def test_offer_letter_is_uploaded_only_once(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    r = _upload(client, h, c.id)
    assert r.status_code == 422 and "already been uploaded" in r.json()["detail"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    assert _upload(client, h, c.id).status_code == 422
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "approve"}, headers=auth("payroll"))
    assert _upload(client, h, c.id).status_code == 422
    db.expire_all()
    assert db.query(OfferLetter).filter_by(candidate_id=c.id).count() == 1


def test_submit_requires_a_payroll_approver(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    oid = _upload(client, auth("onboarding"), c.id).json()["id"]
    for role in ("recruiter", "ta_lead", "admin"):
        r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users[role].id}, headers=auth("onboarding"))
        assert r.status_code == 422 and "Payroll" in r.json()["detail"]


def test_tampered_link_is_rejected(client):
    r = client.get("/api/public/offer-approval/not-a-real-token")
    assert "not valid" in r.text


def _approved(client, auth, db, users, make_candidate, **kw):
    c = _onboarding_candidate(db, make_candidate)
    if kw:
        for k, v in kw.items():
            setattr(c, k, v)
        db.commit()
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "approve"}, headers=auth("payroll"))
    assert r.status_code == 200, r.text
    return c, oid


def test_send_approved_offer_letter_to_candidate_with_pdf_attached(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    # Not approved yet: can't be sent.
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=h)
    assert r.status_code == 422 and "approved" in r.json()["detail"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "approve"}, headers=auth("payroll"))

    # Only Onboarding sends it to the candidate.
    for role in ("recruiter", "ta_lead", "payroll"):
        assert client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=auth(role)).status_code == 403
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={"message": "Your start date is in the letter."}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["sent_to"] == c.email

    e = db.query(OutboundEmail).filter_by(to_email=c.email, kind="candidate").one()
    assert e.status == "sent" and "offer letter" in e.subject.lower()
    assert e.attachments == [{"filename": "offer.pdf", "content_type": "application/pdf"}]
    assert "Your start date is in the letter." in e.text
    d = client.get(f"/api/candidates/{c.id}", headers=h).json()
    assert d["offer_letters"][0]["sent_by_name"] == users["onboarding"].name
    # Employment starts the day the offer letter is sent.
    sent_day = to_local(datetime.fromisoformat(r.json()["sent_at"])).date().isoformat()
    assert d["candidate"]["employment_start_date"] == sent_day and d["profile"]["employment_status"] == "active"

    # Sending twice is refused.
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=h)
    assert r.status_code == 422 and "already been sent" in r.json()["detail"]


def test_send_refused_when_candidate_unsubscribed_or_message_not_compliant(client, auth, db, users, make_candidate):
    c, oid = _approved(client, auth, db, users, make_candidate, email_opt_out=True)
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=auth("onboarding"))
    assert r.status_code == 422 and "unsubscribed" in r.json()["detail"]

    c, oid = _approved(client, auth, db, users, make_candidate)
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={"message": "We guarantee your H-1B transfer."}, headers=auth("onboarding"))
    assert r.status_code == 422 and "Compliance" in r.json()["detail"]
    db.expire_all()
    assert db.get(OfferLetter, oid).status == "approved"


def test_sent_email_carries_the_approved_pdf_bytes(client, auth, db, users, make_candidate, monkeypatch):
    from app import mail

    sent = []
    monkeypatch.setattr(mail, "_transport", lambda to, subject, text, html, attachments, unsubscribe: sent.append((to, attachments)) or "test")
    c, oid = _approved(client, auth, db, users, make_candidate)
    sent.clear()
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=auth("onboarding"))
    assert r.status_code == 200, r.text
    assert len(sent) == 1
    to, attachments = sent[0]
    assert to == c.email
    assert attachments == [{"filename": "offer.pdf", "content": PDF, "content_type": "application/pdf"}]



def test_payroll_can_hold_then_approve_but_never_opens_the_pdf(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    payroll = auth("payroll")
    url = f"/api/candidates/{c.id}/offer-letters/{oid}"

    assert client.get(f"{url}/download", headers=payroll).status_code == 403
    for role in ("onboarding", "ta_lead", "admin"):
        assert client.get(f"{url}/download", headers=auth(role)).status_code == 200

    # Hold needs a reason, tells Onboarding, and blocks a new upload.
    assert client.post(f"{url}/decision", json={"decision": "hold"}, headers=payroll).status_code == 422
    r = client.post(f"{url}/decision", json={"decision": "hold", "note": "Waiting on rate sign-off"}, headers=payroll)
    assert r.status_code == 200 and r.json()["status"] == "on_hold"
    assert db.query(OutboundEmail).filter_by(to_email=users["onboarding"].email).filter(OutboundEmail.subject.like("Offer letter put on hold%")).count() == 1
    assert _upload(client, h, c.id).status_code == 422
    assert client.post(f"{url}/decision", json={"decision": "hold", "note": "again"}, headers=payroll).status_code == 422
    # Not sendable while on hold.
    assert client.post(f"{url}/send", json={}, headers=h).status_code == 422

    r = client.post(f"{url}/decision", json={"decision": "approve"}, headers=payroll)
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_hold_from_email_link(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    token = _token_from_email(db, users["payroll"])
    assert "Hold" in client.get(f"/api/public/offer-approval/{token}").text

    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "hold"})
    assert "reason" in r.text
    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "hold", "note": "Need start date confirmed"})
    assert "on hold" in r.text
    db.expire_all()
    assert db.get(OfferLetter, oid).status == "on_hold"

    # The same link still works to decide later; Hold isn't offered again.
    page = client.get(f"/api/public/offer-approval/{token}").text
    assert "Need start date confirmed" in page and "value=hold" not in page
    r = client.post(f"/api/public/offer-approval/{token}", data={"decision": "reject", "note": "Start date moved"})
    assert "rejected" in r.text


def test_approval_request_is_a_payroll_ticket_in_the_delegation_center(client, auth, db, users, make_candidate):
    from app.engine.offers import ensure_approval_tickets

    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    t = db.query(Ticket).filter_by(candidate_id=c.id, team="payroll", kind="offer_approval").one()
    assert t.status == "open" and t.assignee_id == users["payroll"].id and t.requested_by == users["onboarding"].id
    assert c.full_name in t.subject and "Rate $70/hr" in t.description
    queue = client.get("/api/tickets?team=payroll&status=open,in_progress", headers=auth("payroll"))
    assert queue.status_code == 200 and any(x["id"] == t.id for x in queue.json()["items"])

    # Hold keeps it in Payroll's queue; approval resolves it.
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "hold", "note": "Waiting on rate"}, headers=auth("payroll"))
    db.expire_all()
    t = db.get(Ticket, t.id)
    assert t.status == "in_progress" and "Waiting on rate" in t.resolution
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "approve"}, headers=auth("payroll"))
    db.expire_all()
    t = db.get(Ticket, t.id)
    assert t.status == "resolved" and t.resolution == "Offer letter approved"

    # Offer letters already waiting before this change get a ticket on startup.
    c2 = _onboarding_candidate(db, make_candidate)
    o = OfferLetter(candidate_id=c2.id, status="pending_approval", storage_key="x", filename="offer.pdf", uploaded_by=users["onboarding"].id,
                    submitted_by=users["onboarding"].id, submitted_at=now(), approver_id=users["payroll"].id)
    db.add(o)
    db.commit()
    ensure_approval_tickets(db)
    ensure_approval_tickets(db)
    assert db.query(Ticket).filter_by(candidate_id=c2.id, kind="offer_approval").count() == 1


def test_rejected_offer_resolves_the_ticket(client, auth, db, users, make_candidate):
    c = _onboarding_candidate(db, make_candidate)
    h = auth("onboarding")
    oid = _upload(client, h, c.id).json()["id"]
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/decision", json={"decision": "reject", "note": "Wrong rate"}, headers=auth("payroll"))
    t = db.query(Ticket).filter_by(candidate_id=c.id, kind="offer_approval").one()
    assert t.status == "resolved" and t.resolution == "Offer letter rejected: Wrong rate"


def _sent(client, auth, db, users, make_candidate):
    c, oid = _approved(client, auth, db, users, make_candidate)
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{oid}/send", json={}, headers=auth("onboarding"))
    assert r.status_code == 200, r.text
    return c, oid


def _review_token(db, c, subject="Your offer letter%"):
    e = db.query(OutboundEmail).filter_by(to_email=c.email, kind="candidate").filter(OutboundEmail.subject.like(subject)).one()
    url = next(w for w in e.text.split() if "/offer/" in w)
    return url.split("/offer/")[1]


def test_candidate_requests_changes_and_onboarding_sends_a_revision(client, auth, db, users, make_candidate):
    from app.models import Notification

    c, oid = _sent(client, auth, db, users, make_candidate)
    h = auth("onboarding")
    # A new letter can't be uploaded while the candidate hasn't asked for changes.
    assert _upload(client, h, c.id).status_code == 422

    token = _review_token(db, c)
    page = client.get(f"/api/public/offer/{token}").json()
    assert page["response"] is None and page["latest"] and not page["revised"]
    assert client.get(f"/api/public/offer/{token}/file").content.startswith(b"%PDF")
    # A change request needs a note.
    assert client.post(f"/api/public/offer/{token}", json={"action": "changes", "note": " "}).status_code == 422
    r = client.post(f"/api/public/offer/{token}", json={"action": "changes", "note": "Start date Nov 10 please"})
    assert r.status_code == 200 and r.json()["response"] == "changes_requested"
    assert db.query(Notification).filter_by(user_id=users["onboarding"].id).filter(Notification.title.like("%asked for changes%")).count() == 1
    # Answering twice is refused.
    assert client.post(f"/api/public/offer/{token}", json={"action": "accept"}).status_code == 409

    # Onboarding uploads a revision; it can't go to Payroll, it goes straight to the candidate.
    rev = _upload(client, h, c.id).json()
    assert rev["revision_of"] == oid and rev["status"] == "uploaded"
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{rev['id']}/submit", json={"approver_id": users["payroll"].id}, headers=h)
    assert r.status_code == 422 and "Payroll" in r.json()["detail"]
    r = client.post(f"/api/candidates/{c.id}/offer-letters/{rev['id']}/send", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    assert db.query(OutboundEmail).filter_by(to_email=c.email, kind="candidate").filter(OutboundEmail.subject.like("Your revised offer letter%")).count() == 1

    # Admins and Payroll are told a revised letter went out.
    for role in ("admin", "payroll"):
        n = db.query(Notification).filter_by(user_id=users[role].id).filter(Notification.title.like("Revised offer letter sent%")).one()
        assert f"{users['onboarding'].name} sent a revised offer letter to {c.full_name}" in n.body

    # The old link now points the candidate to the newer letter; the new one can be accepted.
    assert client.get(f"/api/public/offer/{token}").json()["latest"] is False
    assert client.post(f"/api/public/offer/{token}", json={"action": "accept"}).status_code == 409
    new_token = _review_token(db, c, "Your revised offer letter%")
    assert client.get(f"/api/public/offer/{new_token}").json()["revised"] is True
    assert client.post(f"/api/public/offer/{new_token}", json={"action": "accept"}).json()["response"] == "accepted"
    db.expire_all()
    assert db.get(OfferLetter, rev["id"]).candidate_response == "accepted"


def test_candidate_offer_link_is_signed(client):
    assert client.get("/api/public/offer/not-a-token").status_code == 404
