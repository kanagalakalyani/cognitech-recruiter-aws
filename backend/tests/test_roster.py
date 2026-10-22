from datetime import date

from app.models import Candidate, Requirement


def test_roster_is_for_team_roles_and_sorted_by_name(client, auth, db, make_candidate):
    make_candidate(full_name="zoe Park", stage="placed", work_authorization="OPT")
    make_candidate(full_name="Aaron Lee", stage="onboarding", work_authorization="H-1B")
    make_candidate(full_name="Mia Chen", stage="closed", employment_start_date=date(2025, 1, 6), employment_end_date=date(2025, 9, 30))
    make_candidate(full_name="Early Lead", stage="contacted")
    db.commit()
    assert client.get("/api/candidates/roster", headers=auth("recruiter")).status_code == 403
    for role in ("payroll", "onboarding", "immigration", "marketing"):
        r = client.get("/api/candidates/roster", headers=auth(role))
        assert r.status_code == 200, role
        assert [x["full_name"] for x in r.json()] == ["Aaron Lee", "Mia Chen", "zoe Park"]  # case-insensitive A-Z
    mia = next(x for x in r.json() if x["full_name"] == "Mia Chen")
    assert mia["employment_start_date"] == "2025-01-06" and mia["employment_end_date"] == "2025-09-30"
    assert set(mia) == {"id", "full_name", "email", "phone", "work_authorization", "employment_start_date", "employment_end_date", "stage"}


def test_old_work_authorization_names_are_renamed(db, make_candidate, make_requirement):
    from app.db import _rename_work_authorizations, get_engine

    opt = make_candidate(work_authorization="OPT EAD")
    stem = make_candidate(work_authorization="STEM OPT EAD")
    gc = make_candidate(work_authorization="Green Card")
    req = make_requirement(accepted_work_auth=["OPT EAD", "OPT", "H-1B"])
    db.commit()
    _rename_work_authorizations(get_engine())
    db.expire_all()
    assert [db.get(Candidate, c.id).work_authorization for c in (opt, stem, gc)] == ["OPT", "STEM OPT", "Green Card"]
    assert db.get(Requirement, req.id).accepted_work_auth == ["OPT", "H-1B"]


def test_team_roles_can_open_people_on_the_roster(client, auth, db, make_candidate):
    placed = make_candidate(stage="placed")
    former = make_candidate(stage="closed", employment_start_date=date(2025, 1, 6), employment_end_date=date(2025, 9, 30))
    lead = make_candidate(stage="contacted")
    db.commit()
    for role in ("payroll", "onboarding", "immigration", "marketing"):
        for c in (placed, former):
            r = client.get(f"/api/candidates/{c.id}", headers=auth(role))
            assert r.status_code == 200, (role, c.stage)
        assert client.get(f"/api/candidates/{lead.id}", headers=auth(role)).status_code == 403
    assert client.get(f"/api/candidates/{former.id}", headers=auth("payroll")).json()["candidate"]["employment_end_date"] == "2025-09-30"
