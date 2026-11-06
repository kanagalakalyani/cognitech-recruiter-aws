from datetime import date

from app.models import AuditLog, Candidate
from tests.conftest import fill_item, grant_consent


def _login(client, user):
    return {"Authorization": f"Bearer {client.post('/api/auth/login', json={'email': user.email}).json()['token']}"}


def test_only_onboarding_and_admin_edit_the_profile(client, auth, db, make_candidate):
    c = make_candidate(stage="onboarding")
    db.commit()
    url = f"/api/candidates/{c.id}/profile"
    for role in ("recruiter", "ta_lead", "payroll", "coordinator"):
        assert client.patch(url, json={"job_role": "Engineer"}, headers=auth(role)).status_code == 403, role
    body = {
        "full_name": "Priya Nair",
        "phone": "(214) 555-0101",
        "email": "Priya.Nair@Example.com",
        "address": {"street": "12 Elm St", "apt": "", "city": "Dallas", "state": "TX", "zip": "75201"},
        "work_authorization": "STEM OPT",
        "ssn": "123 45 6789",
        "university": "UT Dallas",
        "passport_expiry_date": "2031-04-30",
        "date_of_birth": "1996-02-10",
        "employment_start_date": "2026-01-05",
        "dso_contact": {"name": "Jordan Ellis", "email": "dso@university.example", "phone": "(555) 010-0199"},
        "job_role": "Data Engineer",
        "current_project_status": "On a project",
        "linkedin_url": "https://www.linkedin.com/in/priya-nair/",
        "source": "Referral",
        "skills": "Python, SQL",
    }
    r = client.patch(url, json=body, headers=auth("onboarding"))
    assert r.status_code == 200, r.text
    cand, prof = r.json()["candidate"], r.json()["profile"]
    assert cand["email"] == "priya.nair@example.com" and cand["phone"] == "2145550101" and cand["skills"] == ["Python", "SQL"]
    assert cand["linkedin_url"] == "linkedin.com/in/priya-nair" and "ssn_encrypted" not in cand and "date_of_birth" not in cand
    assert prof["ssn"] == "123-45-6789" and prof["address"]["city"] == "Dallas" and prof["employment_status"] == "active"
    db.expire_all()
    stored = db.get(Candidate, c.id)
    assert stored.ssn_encrypted and "6789" not in stored.ssn_encrypted  # encrypted at rest
    log = db.query(AuditLog).filter_by(action="candidate.updated", entity_id=str(c.id)).one()
    assert "ssn" in log.detail["fields"] and "6789" not in str(log.detail)  # values are never logged
    assert client.patch(url, json={"job_role": "Lead"}, headers=auth("admin")).status_code == 200


def test_profile_edits_are_validated_and_all_or_nothing(client, auth, db, make_candidate):
    c = make_candidate(stage="onboarding", full_name="Keep Me")
    db.commit()
    url = f"/api/candidates/{c.id}/profile"
    bad = [
        {"ssn": "12345"},
        {"email": "nope"},
        {"address": {"zip": "123"}},
        {"work_authorization": "Green Card"},
        {"date_of_birth": "2999-01-01"},
        {"employment_end_date": "2026-03-01"},
        {"employment_start_date": "2026-03-01", "employment_end_date": "2026-01-01"},
        {"dso_contact": {"email": "x"}},
        {"full_name": " "},
    ]
    for b in bad:
        assert client.patch(url, json={"full_name": "Changed", **b} if "full_name" not in b else b, headers=auth("onboarding")).status_code == 422, b
    db.expire_all()
    assert db.get(Candidate, c.id).full_name == "Keep Me"
    # An older work authorization can stay as it is while other fields change.
    c2 = make_candidate(stage="onboarding", work_authorization="Green Card")
    db.commit()
    assert client.patch(f"/api/candidates/{c2.id}/profile", json={"work_authorization": "Green Card", "job_role": "QA"}, headers=auth("onboarding")).status_code == 200


def test_sensitive_fields_are_masked_by_role(client, auth, db, make_candidate, users):
    c = make_candidate(stage="placed", owner_id=users["recruiters"][0].id)
    db.commit()
    client.patch(
        f"/api/candidates/{c.id}/profile",
        json={"ssn": "123456789", "date_of_birth": "1996-02-10", "passport_expiry_date": "2031-04-30", "address": {"city": "Dallas"}, "job_role": "Engineer"},
        headers=auth("onboarding"),
    )
    for role in ("onboarding", "payroll", "ta_lead", "admin"):
        p = client.get(f"/api/candidates/{c.id}", headers=auth(role)).json()["profile"]
        assert p["pii_visible"] and p["ssn"] == "123-45-6789" and p["date_of_birth"] == "1996-02-10", role
    for headers in (_login(client, users["recruiters"][0]), auth("immigration"), auth("marketing")):
        p = client.get(f"/api/candidates/{c.id}", headers=headers).json()["profile"]
        assert not p["pii_visible"] and p["ssn"] == "•••-••-6789"
        assert p["date_of_birth"] is None and p["passport_expiry_date"] is None and p["address"] == {}
        assert p["job_role"] == "Engineer"  # not sensitive


def test_portal_answers_fill_the_profile(db, make_candidate):
    from app.engine import documents

    c = make_candidate(stage="process_explained", phone=None)
    grant_consent(db, c)
    req = documents.create_request(db, c)
    item = {i.doc_type: i for i in req.items}
    assert fill_item(db, item["dso_contact"])["ok"]
    assert fill_item(db, item["passport"], date_of_birth="1995-01-01")["ok"]
    assert fill_item(db, item["job_details"], job_title="Data Engineer")["ok"]
    assert fill_item(db, item["current_address"])["ok"]
    assert fill_item(db, item["contact_number"])["ok"]
    assert c.dso_contact["email"] == "dso@university.example"
    assert c.date_of_birth == date(1995, 1, 1) and c.passport_expiry_date == item["passport"].expiry_date
    assert c.job_role == "Data Engineer" and c.address["city"] == "Dallas" and c.phone == "5550100199"


def test_ssn_card_takes_the_ssn_number(client, auth, db, make_candidate):
    from app.engine import documents

    c = make_candidate(stage="process_explained")
    grant_consent(db, c)
    req = documents.create_request(db, c)
    item = next(i for i in req.items if i.doc_type == "ssn")
    assert "9 digits" in fill_item(db, item, ssn="12345")["errors"][0]
    assert fill_item(db, item, ssn="123 45 6789")["ok"]
    # Encrypted on the profile; the item only keeps the last 4 digits.
    assert c.ssn_encrypted and "6789" not in c.ssn_encrypted
    assert item.field_values == {"ssn": "•••-••-6789"}
    # Resubmitting the masked value from the portal keeps the SSN on file.
    assert documents.submit_item(db, item, {"ssn": "•••-••-6789"})["ok"]
    db.commit()
    docs = client.get(f"/api/candidates/{c.id}", headers=auth("ta_lead")).json()["documents"]["items"]
    assert next(i for i in docs if i["doc_type"] == "ssn")["field_values"] == {"ssn": "•••-••-6789"}
    # Only Onboarding and admins reveal the full number, and each reveal is audit-logged.
    for role in ("ta_lead", "recruiter", "payroll"):
        assert client.get(f"/api/candidates/{c.id}/ssn", headers=auth(role)).status_code == 403, role
    assert client.get(f"/api/candidates/{c.id}/ssn", headers=auth("admin")).json() == {"ssn": "123-45-6789"}
    assert db.query(AuditLog).filter_by(action="candidate.ssn_revealed", entity_id=str(c.id)).count() == 1


def test_contact_number_takes_ten_digits(db, make_candidate):
    from app.engine import documents

    c = make_candidate(stage="process_explained", phone=None)
    grant_consent(db, c)
    req = documents.create_request(db, c)
    item = next(i for i in req.items if i.doc_type == "contact_number")
    for bad in ("555-010-019", "1-555-010-0199"):
        assert fill_item(db, item, phone=bad)["errors"] == ["Contact Number must have 10 digits"], bad
    assert fill_item(db, item, phone="(555) 010 0199")["ok"]
    assert item.field_values == {"phone": "555-010-0199"} and c.phone == "5550100199"


def test_backfill_fills_only_blank_profile_fields(db, make_candidate):
    from app.engine import documents
    from app.engine.profile import backfill_profiles

    c = make_candidate(stage="process_explained")
    grant_consent(db, c)
    req = documents.create_request(db, c)
    item = {i.doc_type: i for i in req.items}
    assert fill_item(db, item["job_details"], job_title="Data Engineer")["ok"]
    assert fill_item(db, item["current_address"])["ok"]
    # As if these answers came in before profiles existed, and Onboarding has since set a job role.
    c.address, c.job_role = None, "Lead Data Engineer"
    db.commit()
    backfill_profiles(db)
    assert c.address["city"] == "Dallas" and c.job_role == "Lead Data Engineer"


def test_recruiters_still_edit_the_original_record(client, auth, db, make_candidate):
    c = make_candidate(stage="contacted")
    db.commit()
    r = client.patch(f"/api/candidates/{c.id}", json={"availability": "Immediate", "skills": "Go, Rust"}, headers=auth("recruiter"))
    assert r.status_code == 200 and r.json()["availability"] == "Immediate" and r.json()["skills"] == ["Go", "Rust"]
    assert client.patch(f"/api/candidates/{c.id}", json={"availability": "x"}, headers=auth("onboarding")).status_code == 403


def test_backfill_sets_start_date_from_sent_offer_letter(db, make_candidate, users):
    from datetime import datetime, timezone

    from app.engine.profile import backfill_profiles
    from app.models import OfferLetter

    sent = datetime(2026, 2, 3, 15, 0, tzinfo=timezone.utc)
    c = make_candidate(stage="onboarding")
    kept = make_candidate(stage="onboarding", employment_start_date=date(2026, 1, 5))
    for cand in (c, kept):
        db.add(OfferLetter(candidate_id=cand.id, status="sent", sent_at=sent, uploaded_by=users["onboarding"].id, storage_key="x", filename="offer.pdf"))
    db.commit()
    backfill_profiles(db)
    assert c.employment_start_date == date(2026, 2, 3) and kept.employment_start_date == date(2026, 1, 5)


def test_app_seeds_only_the_live_users(db):
    from app.models import User
    from app.seed.sample_data import USERS, seed_users

    # A fresh database, as the app seeds it: just the five live users, active.
    for u in db.query(User).all():
        db.delete(u)
    db.flush()
    seed_users(db)
    assert {(u.name, u.email, u.role) for u in db.query(User).filter_by(is_active=True)} == set(USERS)
    assert db.query(User).count() == len(USERS)
    # An admin's later change is kept on the next start.
    varun = db.query(User).filter_by(email="kanagalakalyani@cognitek.io").one()
    varun.is_active = False
    seed_users(db)
    assert not varun.is_active
