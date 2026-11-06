"""Candidate profile kept by Onboarding: basic details, employment details and extras.

Only Onboarding (and admins) edit it. Sensitive details (SSN, date of birth, address, passport expiry)
are shown in full to Onboarding, Payroll, TA leads and admins; everyone else sees them masked.
The documents portal fills the same fields when the candidate submits them.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy.orm import Session

from ..constants import WORK_AUTHORIZATIONS
from ..models import Candidate, User
from ..storage import decrypt_text, encrypt_text
from ..util import normalize_email, normalize_linkedin, normalize_phone, now, to_local

PII_ROLES = ("onboarding", "payroll", "ta_lead", "admin")
ADDRESS_KEYS = ("street", "apt", "city", "state", "zip")
DSO_KEYS = ("name", "email", "phone")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ZIP_RE = re.compile(r"^\d{5}(-\d{4})?$")


class ProfileError(ValueError):
    pass


def can_see_pii(u: User) -> bool:
    return u.role in PII_ROLES


def employment_status(c: Candidate) -> str:
    return "terminated" if c.employment_end_date else "active" if c.employment_start_date else "not_started"


def ssn_of(c: Candidate) -> str | None:
    return decrypt_text(c.ssn_encrypted) if c.ssn_encrypted else None


def mask_ssn(ssn: str | None) -> str:
    return f"•••-••-{ssn[-4:]}" if ssn else ""


def profile(c: Candidate, u: User) -> dict:
    """The profile-only fields for the candidate page. Sensitive values are masked for roles outside PII_ROLES."""
    out = {
        "employment_status": employment_status(c),
        "dso_contact": c.dso_contact or {},
        "job_role": c.job_role or "",
        "pii_visible": can_see_pii(u),
    }
    ssn = ssn_of(c)
    if can_see_pii(u):
        out |= {
            "ssn": ssn or "",
            "date_of_birth": c.date_of_birth.isoformat() if c.date_of_birth else None,
            "passport_expiry_date": c.passport_expiry_date.isoformat() if c.passport_expiry_date else None,
            "address": c.address or {},
        }
    else:
        out |= {"ssn": mask_ssn(ssn), "date_of_birth": None, "passport_expiry_date": None, "address": {}}
    return out


# ---------------------------------------------------------------------------
# Editing (Onboarding / admin)
# ---------------------------------------------------------------------------
def _text(v, field: str, limit: int = 200) -> str:
    v = str(v or "").strip()
    if len(v) > limit:
        raise ProfileError(f"{field} is too long")
    return v


def _email(v, field: str) -> str | None:
    v = _text(v, field)
    if v and not EMAIL_RE.match(v):
        raise ProfileError(f"{field} doesn't look like an email address")
    return v or None


def _phone(v, field: str) -> str | None:
    v = _text(v, field, 40)
    if v and not 10 <= len(re.sub(r"\D", "", v)) <= 15:
        raise ProfileError(f"{field} should have 10 to 15 digits")
    return v or None


def normalize_ssn(v) -> str | None:
    digits = re.sub(r"\D", "", str(v or ""))
    if not digits:
        return None
    if len(digits) != 9:
        raise ProfileError("SSN must have 9 digits")
    return f"{digits[:3]}-{digits[3:5]}-{digits[5:]}"


def apply_update(c: Candidate, data: dict) -> list[str]:
    """Validate and apply a profile edit. Returns the names of the fields that changed (values are never logged)."""
    changed: list[str] = []

    def put(attr: str, value) -> None:
        if getattr(c, attr) != value:
            setattr(c, attr, value)
            changed.append(attr)

    if "full_name" in data:
        name = _text(data["full_name"], "Name", 160)
        if not name:
            raise ProfileError("Name can't be empty")
        put("full_name", name)
    if "email" in data:
        put("email", normalize_email(_email(data["email"], "Email")))
    if "phone" in data:
        put("phone", normalize_phone(_phone(data["phone"], "Phone")))
    if "address" in data:
        addr = {k: _text((data["address"] or {}).get(k), k) for k in ADDRESS_KEYS}
        if addr["zip"] and not ZIP_RE.match(addr["zip"]):
            raise ProfileError("ZIP code should be 5 digits (or ZIP+4)")
        put("address", addr if any(addr.values()) else None)
    if "work_authorization" in data:
        wa = _text(data["work_authorization"], "Work authorization", 40)
        if wa and wa not in WORK_AUTHORIZATIONS and wa != c.work_authorization:
            raise ProfileError(f"Work authorization must be one of: {', '.join(WORK_AUTHORIZATIONS)}")
        put("work_authorization", wa)
    if "ssn" in data:
        ssn = normalize_ssn(data["ssn"])
        if ssn != ssn_of(c):
            c.ssn_encrypted = encrypt_text(ssn) if ssn else None
            changed.append("ssn")
    if "university" in data:
        put("university", _text(data["university"], "University", 160))
    today = to_local(now()).date()
    for attr in ("date_of_birth", "passport_expiry_date", "employment_start_date", "employment_end_date"):
        if attr in data:
            put(attr, data[attr])
    if c.date_of_birth and c.date_of_birth >= today:
        raise ProfileError("Date of birth must be in the past")
    if c.employment_end_date and not c.employment_start_date:
        raise ProfileError("Set the start date before an end date")
    if c.employment_start_date and c.employment_end_date and c.employment_end_date < c.employment_start_date:
        raise ProfileError("End date can't be before the start date")
    if "dso_contact" in data:
        raw = data["dso_contact"] or {}
        dso = {"name": _text(raw.get("name"), "DSO name"), "email": _email(raw.get("email"), "DSO email") or "", "phone": _phone(raw.get("phone"), "DSO phone") or ""}
        put("dso_contact", dso if any(dso.values()) else None)
    if "job_role" in data:
        put("job_role", _text(data["job_role"], "Job role", 160) or None)
    if "current_project_status" in data:
        put("current_project_status", _text(data["current_project_status"], "Project status", 120))
    if "linkedin_url" in data:
        put("linkedin_url", normalize_linkedin(_text(data["linkedin_url"], "LinkedIn URL", 300)))
    if "source" in data:
        put("source", _text(data["source"], "Sourced by", 40) or "Other")
    if "skills" in data:
        skills = data["skills"]
        if isinstance(skills, str):
            skills = skills.split(",")
        put("skills", [s.strip() for s in skills or [] if str(s).strip()])
    return changed


# ---------------------------------------------------------------------------
# Filled from the documents portal
# ---------------------------------------------------------------------------
def sync_from_document(c: Candidate, doc_type: str, values: dict, only_empty: bool = False) -> None:
    """Copy a candidate's checklist answers onto their profile.

    A new submission wins over what's there; with only_empty, only blank fields are filled. Phone only ever fills a blank.
    """

    def put(attr: str, value) -> None:
        if value and not (only_empty and getattr(c, attr)):
            setattr(c, attr, value)

    if doc_type == "dso_contact":
        put("dso_contact", {k: values.get(k, "") for k in DSO_KEYS})
    elif doc_type == "passport":
        put("passport_expiry_date", date.fromisoformat(values["expiry_date"]) if values.get("expiry_date") else None)
        put("date_of_birth", date.fromisoformat(values["date_of_birth"]) if values.get("date_of_birth") else None)
    elif doc_type == "job_details":
        put("job_role", values.get("job_title"))
    elif doc_type == "current_address":
        put("address", {k: values.get(k, "") for k in ADDRESS_KEYS})
    elif doc_type == "ssn":
        try:
            ssn = normalize_ssn(values.get("ssn"))
        except ProfileError:  # a masked copy kept on the item
            ssn = None
        if ssn and not (only_empty and c.ssn_encrypted):
            c.ssn_encrypted = encrypt_text(ssn)
    elif doc_type == "contact_number" and not c.phone:
        put("phone", normalize_phone(values.get("phone")))


def backfill_profiles(db: Session) -> None:
    """Fill blank profile fields from earlier checklist answers and sent offer letters. Safe to run on every start."""
    from ..models import DocumentItem, OfferLetter

    items = (
        db.query(DocumentItem)
        .filter(DocumentItem.field_values.is_not(None), DocumentItem.status.in_(("uploaded", "verified")))
        .order_by(DocumentItem.uploaded_at.desc())
        .all()
    )
    for item in items:
        c = db.get(Candidate, item.candidate_id)
        if c and not c.purged:
            sync_from_document(c, item.doc_type, item.field_values or {}, only_empty=True)
    # The start date is the day the (first) offer letter was emailed.
    for o in db.query(OfferLetter).filter(OfferLetter.status == "sent", OfferLetter.sent_at.is_not(None)).order_by(OfferLetter.sent_at).all():
        c = db.get(Candidate, o.candidate_id)
        if c and not c.employment_start_date:
            c.employment_start_date = to_local(o.sent_at).date()
    db.commit()
