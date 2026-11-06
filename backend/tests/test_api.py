"""API-level tests: auth, roles, task map, candidate flows, portal, webhooks, impact."""
import hashlib
import hmac
import json
import os
from datetime import timedelta

from app.models import Candidate, DocumentItem, DocumentRequest, TaskItem, Ticket
from app.util import now
from tests.conftest import fill_item, grant_consent


def test_auth_required(client):
    assert client.get("/api/tasks").status_code == 401


def test_task_map_seeded_every_task_in_one_category(client, auth):
    r = client.get("/api/tasks", headers=auth())
    data = r.json()
    items = data["items"]
    assert len(items) == 56
    assert {i["category"] for i in items} == {"Automate", "Delegate", "Simplify", "Keep Human"}
    # Every Automate task has an implementation (workflow, guardrail or built-in dashboard).
    for t in items:
        if t["category"] == "Automate":
            assert t["implementation"], t["id"]
        if t["category"] == "Delegate":
            assert t["delegate_to"] and t["sla_hours"]
    assert data["summary"]["per_recruiter_week"]["hours_saved"] > 0


def test_task_edit_permissions_and_validation(client, auth, db):
    r = client.patch("/api/tasks/A01", json={"category": "Automate"}, headers=auth("recruiter"))
    assert r.status_code == 403
    h = auth("ta_lead")
    r = client.patch("/api/tasks/A01", json={"category": "Delegate"}, headers=h)
    assert r.status_code == 422  # Delegate needs a team
    r = client.patch("/api/tasks/A01", json={"category": "Delegate", "delegate_to": "coordinator", "sla_hours": 24}, headers=h)
    assert r.status_code == 200 and r.json()["delegate_to"] == "coordinator"
    r = client.patch("/api/tasks/A01", json={"category": "Simplify"}, headers=h)
    assert r.json()["delegate_to"] is None
    r = client.patch("/api/tasks/A01", json={"est_minutes_saved_per_week": 99}, headers=h)
    assert r.json()["est_minutes_saved_per_week"] == 99


def test_impact_report(client, auth):
    r = client.get("/api/analytics/impact", headers=auth())
    d = r.json()
    assert {k: v["count"] for k, v in d["by_category"].items()} == {"Automate": 29, "Delegate": 4, "Simplify": 13, "Keep Human": 10}
    pr = d["per_recruiter_week"]
    assert pr["baseline_hours"] > pr["after_hours"] > 0
    assert round(pr["baseline_hours"] - pr["hours_saved"], 1) == pr["after_hours"]


def test_role_based_candidate_access(client, auth, db, make_candidate, users):
    c = make_candidate()
    db.commit()
    assert client.get(f"/api/candidates/{c.id}", headers=auth("payroll")).status_code == 403
    db.add(Ticket(team="payroll", kind="q", subject="s", candidate_id=c.id, due_at=now() + timedelta(hours=5)))
    db.commit()
    assert client.get(f"/api/candidates/{c.id}", headers=auth("payroll")).status_code == 200
    assert client.get("/api/candidates", headers=auth("payroll")).status_code == 403


def test_candidate_360_and_access_is_audited(client, auth, db, make_candidate):
    from app.models import AuditLog

    c = make_candidate()
    db.commit()
    r = client.get(f"/api/candidates/{c.id}", headers=auth())
    d = r.json()
    assert d["candidate"]["full_name"] == c.full_name
    assert set(d["gates"]) == {"comfort_check_complete", "consent_granted", "documents_verified", "missing_qualification_fields"}
    db.expire_all()
    assert db.query(AuditLog).filter_by(action="candidate.viewed", entity_id=str(c.id)).count() == 1


def test_manual_stage_move_api(client, auth, db, make_candidate):
    c = make_candidate(stage="process_explained")
    db.commit()
    h = auth()
    r = client.post(f"/api/candidates/{c.id}/stage", json={"to": "docs_requested", "reason": "Skip please"}, headers=h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "comfort_check_required"
    r = client.post(f"/api/candidates/{c.id}/stage", json={"to": "hold", "reason": ""}, headers=h)
    assert r.json()["detail"]["code"] == "reason_required"
    r = client.post(f"/api/candidates/{c.id}/stage", json={"to": "hold", "reason": "Candidate travelling for a month"}, headers=h)
    assert r.status_code == 200 and r.json()["stage"] == "hold"


def test_call_logging_updates_fields_and_stage(client, auth, db, make_candidate):
    c = make_candidate(availability="", preferred_type="")
    db.commit()
    r = client.post(
        f"/api/candidates/{c.id}/calls",
        headers=auth(),
        json={"outcome": "interested", "notes": "Great call, open to hybrid in Dallas, wants W-2.", "checkpoints": list(range(10)), "fields": {"availability": "Immediate", "preferred_type": "W-2"}},
    )
    assert r.status_code == 200
    db.expire_all()
    c = db.get(Candidate, c.id)
    assert c.availability == "Immediate" and c.preferred_type == "W-2"
    assert c.stage == "interested" and c.last_contact_at is not None


def test_call_form_numbers_arrive_as_text(client, auth, db, make_candidate, make_requirement):
    make_requirement(min_years=3)
    c = make_candidate()
    db.commit()
    r = client.post(f"/api/candidates/{c.id}/calls", headers=auth(), json={"outcome": "connected", "fields": {"years_experience": "5", "grad_year": "2021"}})
    assert r.status_code == 200, r.text
    db.expire_all()
    c = db.get(Candidate, c.id)
    assert c.years_experience == 5.0 and c.grad_year == 2021
    r = client.post(f"/api/candidates/{c.id}/calls", headers=auth(), json={"outcome": "connected", "fields": {"years_experience": "five"}})
    assert r.status_code == 422 and "years_experience" in r.json()["detail"]


def test_summarize_call_prefills(client, auth, db, make_candidate):
    c = make_candidate()
    db.commit()
    r = client.post(f"/api/candidates/{c.id}/summarize-call", headers=auth(), json={"transcript": "She's based in Austin, TX, prefers W-2, remote, available in 2 weeks. 7 years of Python and AWS."})
    s = r.json()["suggestions"]
    assert s["preferred_type"] == "W-2" and s["work_arrangement"] == "Remote" and s["years_experience"] == 7.0
    assert "Python" in s["skills"]


def test_comfort_check_and_consent_via_api(client, auth, db, make_candidate):
    c = make_candidate(stage="process_explained")
    db.commit()
    h = auth()
    r = client.post(f"/api/candidates/{c.id}/comfort-check", headers=h, json={"answers": [{"answer": "yes"}] * 4 + [{"answer": "no", "note": "Wants to think"}]})
    assert r.json()["complete"] is False
    r = client.post(f"/api/candidates/{c.id}/comfort-check", headers=h, json={"answers": [{"answer": "yes"}] * 5})
    assert r.json()["complete"] is True
    db.expire_all()
    from app.models import ConsentRecord

    rec = db.query(ConsentRecord).filter_by(candidate_id=c.id).one()
    r = client.get(f"/api/public/consent/{rec.token}")
    assert "not a final employment commitment" in r.json()["text"]
    r = client.post(f"/api/public/consent/{rec.token}", json={"granted": True})
    assert r.json()["status"] == "granted"
    db.expire_all()
    c = db.get(Candidate, c.id)
    assert c.stage == "docs_requested"
    assert db.query(DocumentRequest).filter_by(candidate_id=c.id).count() == 1
    assert client.post(f"/api/public/consent/{rec.token}", json={"granted": True}).status_code == 409


def test_portal_upload_is_encrypted_at_rest(client, db, make_candidate):
    from app.engine import documents

    c = make_candidate(stage="process_explained")
    grant_consent(db, c)
    req = documents.create_request(db, c)
    db.commit()
    r = client.get(f"/api/public/portal/{req.token}")
    items = r.json()["items"]
    i20 = next(i for i in items if i["label"] == "Current I-20")
    assert i20["file_types"] == ["PDF"] and i20["fields"] == []
    secret = b"%PDF-1.4 SECRET-I20-CONTENT" + b" " * 2000
    r = client.post(f"/api/public/portal/{req.token}/items/{i20['id']}", files={"file": ("i20.pdf", secret, "application/pdf")})
    assert r.status_code == 200 and r.json()["ok"]
    db.expire_all()
    item = db.get(DocumentItem, i20["id"])
    path = os.path.join(os.environ["STORAGE_PATH"], item.storage_key)
    assert b"SECRET-I20-CONTENT" not in open(path, "rb").read()
    from app.storage import get_storage

    assert get_storage().get(item.storage_key) == secret
    # bad type rejected
    passport = next(i for i in items if i["label"] == "Passport")
    assert [f["key"] for f in passport["fields"]] == ["expiry_date", "date_of_birth"]
    r = client.post(f"/api/public/portal/{req.token}/items/{passport['id']}", files={"file": ("x.exe", b"x" * 3000, "application/octet-stream")})
    assert r.json()["ok"] is False
    # typed answers only, no file
    addr = next(i for i in items if i["label"] == "Current address")
    answers = {"street": "100 Example Street", "apt": "", "city": "Dallas", "state": "TX", "zip": "75001"}
    r = client.post(f"/api/public/portal/{req.token}/items/{addr['id']}", data={"fields": json.dumps(answers)})
    assert r.status_code == 200 and r.json()["ok"], r.json()
    again = next(i for i in client.get(f"/api/public/portal/{req.token}").json()["items"] if i["id"] == addr["id"])
    assert again["status"] == "uploaded" and again["values"]["city"] == "Dallas"
    assert client.post(f"/api/public/portal/{req.token}/items/{addr['id']}", data={"fields": "[1]"}).status_code == 422
    # expired link
    db.get(DocumentRequest, req.id).expires_at = now() - timedelta(minutes=1)
    db.commit()
    assert client.get(f"/api/public/portal/{req.token}").status_code == 410


def test_document_download_restricted_and_audited(client, auth, db, make_candidate, users):
    from app.engine import documents
    from app.models import AuditLog

    c = make_candidate(stage="process_explained", owner_id=users["recruiters"][1].id)
    grant_consent(db, c)
    req = documents.create_request(db, c)
    item = req.items[0]
    assert fill_item(db, item)["ok"]
    dso = next(i for i in req.items if i.doc_type == "dso_contact")
    assert fill_item(db, dso)["ok"]
    db.commit()
    # Recruiters, even the owner, don't see typed answers, the portal link or the folder, and can't open files.
    token = client.post("/api/auth/login", json={"email": users["recruiters"][1].email}).json()["token"]
    owner_h = {"Authorization": f"Bearer {token}"}
    docs = client.get(f"/api/candidates/{c.id}", headers=owner_h).json()["documents"]
    shown = {i["doc_type"]: i for i in docs["items"]}
    assert "field_values" not in shown["dso_contact"] and shown["dso_contact"]["fields"]
    assert docs["portal_url"] is None and docs["folder"] is None
    for h in (owner_h, auth("recruiter")):
        assert client.get(f"/api/candidates/{c.id}/documents/{item.id}/download", headers=h).status_code == 403
    r = client.get(f"/api/candidates/{c.id}/documents/{item.id}/download", headers=auth("onboarding"))
    assert r.status_code == 403  # onboarding needs a ticket for this candidate
    db.add(Ticket(team="onboarding", kind="document_verification", subject="Verify", candidate_id=c.id, due_at=now() + timedelta(hours=24)))
    db.commit()
    lead = client.get(f"/api/candidates/{c.id}", headers=auth("ta_lead")).json()["documents"]
    assert lead["portal_url"] and {i["doc_type"]: i for i in lead["items"]}["dso_contact"]["field_values"]["email"] == "dso@university.example"
    r = client.get(f"/api/candidates/{c.id}/documents/{item.id}/download", headers=auth("onboarding"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-disposition"].startswith("attachment")
    r = client.get(f"/api/candidates/{c.id}/documents/{item.id}/download?view=true", headers=auth("onboarding"))
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("inline")
    db.expire_all()
    assert db.query(AuditLog).filter_by(action="document.downloaded").count() == 1
    assert db.query(AuditLog).filter_by(action="document.viewed").count() == 1


def test_onboarding_emails_missing_documents_with_the_link(client, auth, db, make_candidate):
    from app.engine import documents
    from app.models import OutboundEmail

    c = make_candidate(stage="onboarding")
    grant_consent(db, c)
    req = documents.create_request(db, c)
    i20 = next(i for i in req.items if i.doc_type == "i20")
    assert fill_item(db, i20)["ok"]
    req.expires_at = now() - timedelta(days=1)  # the link has expired
    db.commit()
    url = f"/api/candidates/{c.id}/documents/email-missing"
    assert client.post(url, headers=auth("recruiter")).status_code == 403
    assert client.post(url, headers=auth("payroll")).status_code == 403
    r = client.post(url, headers=auth("onboarding"))
    assert r.status_code == 200, r.text
    assert "Current I-20" not in r.json()["items"] and "Passport" in r.json()["items"]
    mail = db.query(OutboundEmail).filter(OutboundEmail.candidate_id == c.id, OutboundEmail.subject.like("Reminder%")).one()
    assert "Passport" in mail.text and "Current I-20" not in mail.text and f"/portal/{req.token}" in mail.text
    db.expire_all()
    assert db.get(DocumentRequest, req.id).expires_at > now()  # link renewed
    assert client.get(f"/api/public/portal/{req.token}").status_code == 200
    # Nothing missing: refused.
    for item in db.get(DocumentRequest, req.id).items:
        if item.status == "missing":
            assert fill_item(db, item)["ok"]
    db.commit()
    r = client.post(url, headers=auth("onboarding"))
    assert r.status_code == 422 and "Nothing is missing" in r.json()["detail"]


def test_webhooks_require_signature(client, db, make_requirement):
    r = make_requirement()
    db.commit()
    payload = {"full_name": "Hook Person", "email": "hook@example.com", "skills": ["Java"], "requirement_id": r.id}
    assert client.post("/api/webhooks/application", json=payload).status_code == 401
    raw = json.dumps(payload).encode()
    sig = hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
    resp = client.post("/api/webhooks/application", content=raw, headers={"X-Signature": f"sha256={sig}", "content-type": "application/json"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["candidate_id"]


def test_inbound_requirement_email_parsed(client, db):
    body = "Client: Litware Insurance\nRole: Python Data Engineer\nLocation: Remote\nSkills: Python, Airflow, Snowflake\n6+ years\nType: W2 only\nRate: $60/hr\nPriority: High"
    r = client.post("/api/webhooks/inbound-email", headers={"X-Webhook-Secret": "test-secret"}, json={"from_email": "am@litware.example.com", "to_email": "requirements@cognitech.example", "subject": "Req: Python Data Engineer", "body": body})
    assert r.json()["type"] == "requirement"
    from app.models import Requirement

    db.expire_all()
    req = db.get(Requirement, r.json()["requirement_id"])
    assert req.client == "Litware Insurance" and req.employment_type == "W-2" and req.min_years == 6 and req.work_arrangement == "Remote"
    assert req.priority == "High" and "Airflow" in ",".join(req.skills)


def test_home_endpoint_builds_call_list(client, auth, db, make_candidate):
    make_candidate(stage="contacted", last_contact_at=now() - timedelta(days=20))
    db.commit()
    d = client.get("/api/home", headers=auth()).json()
    assert d["call_list"] and d["call_list"][0]["rank"] == 1
    for key in ("follow_ups_today", "follow_ups_overdue", "hot_replies", "drafts", "tickets", "applicants"):
        assert key in d


def test_workflow_dry_run(client, auth, db, make_candidate):
    c = make_candidate(stage="process_explained")
    db.commit()
    h = auth("ta_lead")
    wfs = client.get("/api/workflows", headers=h).json()
    wid = next(w["id"] for w in wfs if w["key"] == "request_documents_on_consent")
    r = client.post(f"/api/workflows/{wid}/test", headers=h, json={"candidate_id": c.id})
    d = r.json()
    assert d["matched"] is False and "comfort_check_complete" in d["reasons"][0]


def test_openapi_available(client):
    assert client.get("/openapi.json").status_code == 200


def test_payroll_sees_the_document_checklist_only(client, auth, db, make_candidate):
    from app.engine import documents

    c = make_candidate(stage="onboarding")  # on the roster, so Payroll can open it
    grant_consent(db, c)
    req = documents.create_request(db, c)
    assert fill_item(db, req.items[0])["ok"]
    db.commit()
    docs = client.get(f"/api/candidates/{c.id}", headers=auth("payroll")).json()["documents"]
    assert docs["items"] and docs["portal_url"] is None and docs["folder"] is None
    assert all("field_values" not in i for i in docs["items"])
    assert client.get(f"/api/candidates/{c.id}/documents/{req.items[0].id}/download", headers=auth("payroll")).status_code == 403
    assert client.get(f"/api/candidates/{c.id}", headers=auth("onboarding")).json()["documents"]["portal_url"]


def test_delegate_twice_makes_one_ticket(client, auth, db, make_candidate):
    c = make_candidate(stage="contacted")
    db.commit()
    body = {"team": "payroll", "subject": "Pay schedule question", "description": "When is payday?", "acknowledge_candidate": False}
    first = client.post(f"/api/candidates/{c.id}/delegate", json=body, headers=auth("recruiter"))
    second = client.post(f"/api/candidates/{c.id}/delegate", json=body, headers=auth("recruiter"))
    assert first.status_code == second.status_code == 200 and first.json()["id"] == second.json()["id"]
    other = client.post(f"/api/candidates/{c.id}/delegate", json={**body, "subject": "Another question"}, headers=auth("recruiter"))
    assert other.json()["id"] != first.json()["id"]
    assert db.query(Ticket).filter_by(candidate_id=c.id, kind="candidate_question").count() == 2
