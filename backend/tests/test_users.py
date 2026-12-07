from tests.conftest import login


def test_only_admins_edit_names_and_emails(client, auth, db, users):
    target = users["payroll"]
    url = f"/api/users/{target.id}"
    for role in ("recruiter", "onboarding", "ta_lead", "payroll"):
        client.patch(url, json={"name": "Hacked", "email": "hacked@example.com"}, headers=auth(role))
    db.refresh(target)
    assert target.name != "Hacked" and target.email != "hacked@example.com"

    r = client.patch(url, json={"name": "  Ravi K  ", "email": " Ravi.K@Example.com "}, headers=auth("admin"))
    assert r.status_code == 200 and r.json()["name"] == "Ravi K" and r.json()["email"] == "ravi.k@example.com"
    # They now sign in with the new email.
    assert login(client, "ravi.k@example.com").status_code == 200


def test_user_name_and_email_are_checked(client, auth, users):
    admin = auth("admin")
    url = f"/api/users/{users['payroll'].id}"
    assert client.patch(url, json={"name": "   "}, headers=admin).status_code == 422
    assert client.patch(url, json={"email": "not-an-email"}, headers=admin).status_code == 422
    taken = users["onboarding"].email.upper()
    assert client.patch(url, json={"email": taken}, headers=admin).status_code == 409
    assert client.post("/api/users", json={"name": "New", "email": taken}, headers=admin).status_code == 409
    # Saving a user's own unchanged email is fine.
    assert client.patch(url, json={"email": users["payroll"].email}, headers=admin).status_code == 200
