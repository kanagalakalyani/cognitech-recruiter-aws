"""Print (and optionally email) a set-password link for a user, e.g. to let the first admin in.

    python -m app.seed.password_link someone@company.com          # print the link only
    python -m app.seed.password_link someone@company.com --send   # also email it to them
"""
from __future__ import annotations

import argparse
import sys

from ..db import SessionLocal, create_all
from ..models import User
from ..passwords import link_token, link_url, send_link


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("email")
    p.add_argument("--send", action="store_true", help="email the link to the user as well")
    a = p.parse_args()
    create_all()
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == a.email.strip().lower()).one_or_none()
        if u is None or not u.is_active:
            print(f"No active user with email {a.email}", file=sys.stderr)
            return 1
        purpose = "reset" if u.password_hash else "invite"
        url = send_link(db, u, purpose) if a.send else link_url(link_token(u, purpose))
        db.commit()
        print(url)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
