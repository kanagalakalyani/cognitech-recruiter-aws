"""Form I-983: Onboarding requests it, the candidate uploads it filled, Onboarding sends back the signed form."""
from app.models import I983Form, Interaction, Notification, OutboundEmail

PDF = b"%PDF-1.4\n" + b"0" * 2048 + b"\n%%EOF"


def _request(client, h, cid, message="Use your school's DSO details", blank=PDF):
    files = {"file": ("i983_blank.pdf", blank, "application/pdf")} if blank else None
    return client.post(f"/api/candidates/{cid}/i983", data={"message": message}, files=files, headers=h)


def _token_from_email(db, c, subject="Please fill in your Form I-983"):
    e = db.query(OutboundEmail).filter_by(to_email=c.email, subject=subject).order_by(OutboundEmail.created_at.desc()).first()
    assert e is not None
    url = next(w for w in e.text.split() if "/i983/" in w)
    return url.split("/i983/")[1]


def _candidate_upload(client, token, data=PDF, ctype="application/pdf", note=""):
    return client.post(f"/api/public/i983/{token}", files={"file": ("my_i983.pdf", data, ctype)}, data={"note": note})


def test_full_flow_request_fill_sign_send(client, auth, db, users, make_candidate):
    c = make_candidate(stage="onboarding")
    db.commit()
    h = auth("onboarding")
    assert _request(client, auth("recruiter"), c.id).status_code == 403
    # The initial request must carry the blank form.
    r = _request(client, h, c.id, blank=None)
    assert r.status_code == 422 and "blank I-983" in r.json()["detail"]

    r = _request(client, h, c.id, blank=PDF)
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert r.json()["status"] == "requested" and "blank_key" not in r.json()
    # Only one I-983 open at a time.
    assert _request(client, h, c.id).status_code == 422

    token = _token_from_email(db, c)
    page = client.get(f"/api/public/i983/{token}").json()
    assert page["status"] == "requested" and page["has_blank"] and page["message"] == "Use your school's DSO details"
    assert client.get(f"/api/public/i983/{token}/file/blank").content.startswith(b"%PDF")
    # The signed form isn't available to the candidate before it is sent.
    assert client.get(f"/api/public/i983/{token}/file/signed").status_code == 404

    r = _candidate_upload(client, token, data=b"hello" * 100, ctype="text/plain")
    assert r.status_code == 422 and "PDF" in r.json()["detail"]
    r = _candidate_upload(client, token, note="Signed page 5")
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    # Onboarding is notified.
    assert db.query(Notification).filter(Notification.user_id == users["onboarding"].id, Notification.title.like("I-983 received%")).count() == 1

    d = client.get(f"/api/candidates/{c.id}", headers=h).json()
    f = d["i983_forms"][0]
    assert f["id"] == fid and f["status"] == "submitted" and f["has_filled"] and f["candidate_note"] == "Signed page 5"
    assert client.get(f"/api/candidates/{c.id}/i983/{fid}/filled", headers=h).content.startswith(b"%PDF")
    assert client.get(f"/api/candidates/{c.id}/i983/{fid}/filled", headers=auth("payroll")).status_code == 403

    # Can't send before the signed form is uploaded.
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/send", json={}, headers=h).status_code == 422
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("i983_signed.pdf", PDF, "application/pdf")}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "signed"
    # The candidate can no longer replace their upload once it is signed.
    assert _candidate_upload(client, token).status_code == 409

    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/send", json={"message": "Welcome aboard"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    e = db.query(OutboundEmail).filter_by(to_email=c.email, subject="Your signed Form I-983 from Cognitech Technologies").one()
    assert "Welcome aboard" in e.text
    assert client.get(f"/api/public/i983/{token}/file/signed").content.startswith(b"%PDF")
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/send", json={}, headers=h).status_code == 422

    assert db.query(Interaction).filter_by(candidate_id=c.id, type="i983").count() == 4
    # A new form can be requested once the previous one is completed.
    assert _request(client, h, c.id).status_code == 200


def test_corrections_send_form_back_to_candidate(client, auth, db, make_candidate):
    c = make_candidate(stage="onboarding")
    db.commit()
    h = auth("immigration")
    fid = _request(client, h, c.id).json()["id"]
    token = _token_from_email(db, c)
    e = db.query(OutboundEmail).filter_by(to_email=c.email).one()
    assert "A blank form is attached" in e.text and e.attachments and e.attachments[0]["content_type"] == "application/pdf"
    assert _candidate_upload(client, token).status_code == 200

    url = f"/api/candidates/{c.id}/i983/{fid}/corrections"
    assert client.post(url, json={"note": " "}, headers=h).status_code == 422
    # What Onboarding types still goes through the compliance check; the form stays with Onboarding.
    r = client.post(url, json={"note": "Your visa status means you should change employers"}, headers=h)
    assert r.status_code == 422 and "immigration" in r.json()["detail"]
    db.expire_all()
    assert db.get(I983Form, fid).status == "submitted"
    r = client.post(url, json={"note": "Section 5 needs your end date"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "requested"
    e = db.query(OutboundEmail).filter_by(to_email=c.email, subject="Corrections needed on your Form I-983").one()
    assert "Section 5 needs your end date" in e.text
    new_token = _token_from_email(db, c, "Corrections needed on your Form I-983")
    assert client.get(f"/api/public/i983/{new_token}").json()["correction_note"] == "Section 5 needs your end date"
    assert _candidate_upload(client, new_token).status_code == 200
    db.expire_all()
    assert db.get(I983Form, fid).status == "submitted"


def test_request_needs_candidate_email_and_old_links_are_closed(client, auth, db, make_candidate):
    c = make_candidate(stage="onboarding", email_opt_out=True)
    c2 = make_candidate(stage="onboarding")
    db.commit()
    h = auth("onboarding")
    r = _request(client, h, c.id)
    assert r.status_code == 422 and "unsubscribed" in r.json()["detail"]
    assert db.query(I983Form).count() == 0

    fid = _request(client, h, c2.id).json()["id"]
    old = _token_from_email(db, c2)
    assert _candidate_upload(client, old).status_code == 200
    client.post(f"/api/candidates/{c2.id}/i983/{fid}/signed", files={"file": ("s.pdf", PDF, "application/pdf")}, headers=h)
    client.post(f"/api/candidates/{c2.id}/i983/{fid}/send", json={}, headers=h)
    _request(client, h, c2.id)
    page = client.get(f"/api/public/i983/{old}").json()
    assert page["latest"] is False
    assert client.get("/api/public/i983/not-a-token").status_code == 404


def _complete(client, db, h, c):
    fid = _request(client, h, c.id).json()["id"]
    token = _token_from_email(db, c)
    assert _candidate_upload(client, token).status_code == 200
    client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed.pdf", PDF, "application/pdf")}, headers=h)
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/send", json={}, headers=h).status_code == 200
    return fid, token


def test_candidate_requests_changes_and_gets_revised_signed_form(client, auth, db, users, make_candidate):
    c = make_candidate(stage="onboarding")
    db.commit()
    h = auth("onboarding")
    fid, token = _complete(client, db, h, c)
    # The signed-form email links back to the same page.
    e = db.query(OutboundEmail).filter_by(to_email=c.email, subject="Your signed Form I-983 from Cognitech Technologies").one()
    assert "/i983/" in e.text and "what should change" in e.text

    respond = f"/api/public/i983/{token}/respond"
    assert client.post(respond, json={"action": "changes", "note": " "}).status_code == 422
    r = client.post(respond, json={"action": "changes", "note": "My job title is wrong on page 2"})
    assert r.status_code == 200 and r.json()["response"] == "changes_requested"
    assert client.post(respond, json={"action": "accept"}).status_code == 409
    assert db.query(Notification).filter(Notification.user_id == users["onboarding"].id, Notification.title.like("%asked for changes to the I-983")).count() == 1
    page = client.get(f"/api/public/i983/{token}").json()
    assert page["response"] == "changes_requested" and page["response_note"] == "My job title is wrong on page 2"
    # No fresh request while the change request is open.
    assert _request(client, h, c.id).status_code == 422

    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed_v2.pdf", PDF, "application/pdf")}, headers=h)
    assert r.status_code == 200, r.text
    new_id = r.json()["id"]
    assert new_id != fid and r.json()["status"] == "signed" and r.json()["revision_of"] == fid
    # Only one revision per change request.
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("x.pdf", PDF, "application/pdf")}, headers=h).status_code == 422

    assert client.post(f"/api/candidates/{c.id}/i983/{new_id}/send", json={}, headers=h).status_code == 200
    e = db.query(OutboundEmail).filter_by(to_email=c.email, subject="Your revised signed Form I-983 from Cognitech Technologies").one()
    new_token = e.text.split("/i983/")[1].split()[0]
    page = client.get(f"/api/public/i983/{new_token}").json()
    assert page["revised"] and page["status"] == "completed" and page["filled_filename"] == "my_i983.pdf"
    # The old link now points the candidate at the newer form.
    assert client.get(f"/api/public/i983/{token}").json()["latest"] is False
    assert client.post(respond, json={"action": "accept"}).status_code == 409

    r = client.post(f"/api/public/i983/{new_token}/respond", json={"action": "accept"})
    assert r.status_code == 200 and r.json()["response"] == "accepted"
    d = client.get(f"/api/candidates/{c.id}", headers=h).json()
    assert [f["id"] for f in d["i983_forms"]] == [new_id, fid]
    assert d["i983_forms"][0]["candidate_response"] == "accepted"


def _signed(client, db, h, c, **req):
    r = client.post(f"/api/candidates/{c.id}/i983", data={"message": "", **req}, headers=h)
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    e = db.query(OutboundEmail).filter_by(to_email=c.email).order_by(OutboundEmail.created_at.desc()).first()
    token = e.text.split("/i983/")[1].split()[0]
    assert _candidate_upload(client, token).status_code == 200
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed.pdf", PDF, "application/pdf")}, headers=h)
    assert r.status_code == 200, r.text
    return fid, token, e


def test_evaluation_needs_6_or_12_months_and_goes_straight_out(client, auth, db, make_candidate):
    c = make_candidate(stage="onboarding")
    db.commit()
    h = auth("onboarding")
    r = client.post(f"/api/candidates/{c.id}/i983", data={"kind": "evaluation"}, headers=h)
    assert r.status_code == 422 and "6-month or 12-month" in r.json()["detail"]
    assert client.post(f"/api/candidates/{c.id}/i983", data={"kind": "evaluation", "eval_months": "9"}, headers=h).status_code == 422
    assert client.post(f"/api/candidates/{c.id}/i983", data={"kind": "other"}, headers=h).status_code == 422

    # Evaluations are a plain request: a blank form sent along is not attached or stored.
    r = client.post(f"/api/candidates/{c.id}/i983", data={"kind": "evaluation", "eval_months": "6"}, files={"file": ("blank.pdf", PDF, "application/pdf")}, headers=h)
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    e = db.query(OutboundEmail).filter_by(to_email=c.email).order_by(OutboundEmail.created_at.desc()).first()
    assert e.subject == "Please fill in your Form I-983 (6-month evaluation)" and "6-month evaluation" in e.text
    assert not e.attachments and "blank form" not in e.text
    token = e.text.split("/i983/")[1].split()[0]
    assert client.get(f"/api/public/i983/{token}").json()["has_blank"] is False
    assert _candidate_upload(client, token).status_code == 200
    client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed.pdf", PDF, "application/pdf")}, headers=h)
    page = client.get(f"/api/public/i983/{token}").json()
    assert page["kind"] == "evaluation" and page["label"] == "6-month evaluation"
    d = client.get(f"/api/candidates/{c.id}", headers=h).json()["i983_forms"][0]
    assert d["label"] == "6-month evaluation" and d["eval_months"] == 6 and d["needs_approval"] is False
    # No Payroll step for evaluations.
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/submit", json={"approver_id": 1}, headers=h).status_code == 422
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/send", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert db.query(OutboundEmail).filter_by(to_email=c.email, subject="Your signed Form I-983 (6-month evaluation) from Cognitech Technologies").count() == 1


def test_exit_evaluation_needs_payroll_approval_before_sending(client, auth, db, users, make_candidate):
    from app.models import Ticket

    c = make_candidate(stage="onboarding")
    db.commit()
    h = auth("onboarding")
    fid, token, _ = _signed(client, db, h, c, kind="exit")
    send = f"/api/candidates/{c.id}/i983/{fid}/send"
    r = client.post(send, json={}, headers=h)
    assert r.status_code == 422 and "Payroll approves" in r.json()["detail"]

    approver = users["payroll"]
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/submit", json={"approver_id": approver.id, "notes": "Last day Nov 30"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "pending_approval"
    assert db.query(Ticket).filter_by(candidate_id=c.id, team="payroll", kind="i983_exit_approval", assignee_id=approver.id).count() == 1
    # The candidate's page doesn't show the Payroll step.
    assert client.get(f"/api/public/i983/{token}").json()["status"] == "signed"
    # Only the assigned approver decides in the app; a reason is needed to reject.
    decision = f"/api/candidates/{c.id}/i983/{fid}/decision"
    assert client.post(decision, json={"decision": "approve"}, headers=h).status_code == 403
    hp = auth("payroll")
    assert client.post(decision, json={"decision": "reject"}, headers=hp).status_code == 422
    r = client.post(decision, json={"decision": "reject", "note": "Wrong end date"}, headers=hp)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert db.query(Notification).filter(Notification.user_id == users["onboarding"].id, Notification.title.like("Exit evaluation rejected%")).count() == 1

    # Onboarding uploads a corrected signed form and submits it again; Payroll approves from the email link.
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed_v2.pdf", PDF, "application/pdf")}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "signed" and r.json()["id"] == fid
    client.post(f"/api/candidates/{c.id}/i983/{fid}/submit", json={"approver_id": approver.id}, headers=h)
    e = db.query(OutboundEmail).filter_by(to_email=approver.email, subject=f"Approval needed: exit evaluation for {c.full_name}").order_by(OutboundEmail.created_at.desc()).first()
    atoken = next(w for w in e.text.split() if "/api/public/i983-approval/" in w).split("/api/public/i983-approval/")[1]
    page = client.get(f"/api/public/i983-approval/{atoken}")
    assert "confirm my approval" in page.text and "signed_v2.pdf" not in page.text
    assert "confirmation box" in client.post(f"/api/public/i983-approval/{atoken}", data={"decision": "approve"}).text
    assert "approved" in client.post(f"/api/public/i983-approval/{atoken}", data={"decision": "approve", "confirm": "1"}).text
    db.expire_all()
    assert db.get(I983Form, fid).status == "approved" and db.get(I983Form, fid).decided_via == "email"
    # Approved: no more replacing the signed form, and it can now be sent.
    assert client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("x.pdf", PDF, "application/pdf")}, headers=h).status_code == 422
    r = client.post(send, json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert db.query(OutboundEmail).filter_by(to_email=c.email, subject="Your signed Form I-983 (Exit evaluation) from Cognitech Technologies").count() == 1

    # A revision after the candidate asks for changes goes straight out; Payroll is told.
    client.post(f"/api/public/i983/{token}/respond", json={"action": "changes", "note": "Typo in my name"})
    r = client.post(f"/api/candidates/{c.id}/i983/{fid}/signed", files={"file": ("signed_v3.pdf", PDF, "application/pdf")}, headers=h)
    new_id = r.json()["id"]
    assert r.json()["kind"] == "exit" and r.json()["status"] == "signed"
    assert client.post(f"/api/candidates/{c.id}/i983/{new_id}/send", json={}, headers=h).status_code == 200
    assert db.query(Notification).filter(Notification.user_id == approver.id, Notification.title.like("Revised exit evaluation sent%")).count() == 1
