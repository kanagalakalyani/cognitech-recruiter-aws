"""Document checklists, the secure upload portal, validation, reminders and verification.

Every candidate gets the same fixed checklist. Each item is a file upload, a set of typed fields
(e.g. DSO contact, current address), or both (e.g. passport + expiry date and date of birth).
There is no free-form document request, so recruiters can't collect documents that aren't needed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..models import Candidate, CandidateFolder, DocumentItem, DocumentRequest, Interaction, User
from ..settings_store import get_setting
from ..storage import get_storage
from ..util import aware, now, slugify, to_local

FOLDERS = ["01_Resume", "02_Identity", "03_Work_Authorization", "04_Offer", "05_Payroll", "06_Correspondence", "07_Education"]
FOLDER_ACL = ["recruiter:owner", "onboarding", "ta_lead", "admin"]

ALLOWED_TYPES = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}
FILE_TYPE_NAMES = {"pdf": "PDF", "jpg": "JPEG", "png": "PNG", "docx": "DOCX"}

# A typed field under this key is also stored in DocumentItem.expiry_date and checked for expiry.
EXPIRY_KEY = "expiry_date"
SSN_KEY = "ssn"
US_PHONE = "us_phone"  # Field.format: exactly 10 digits, stored as 123-456-7890
JOB_DUTIES_MIN, JOB_DUTIES_MAX = 6, 7


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"  # text | email | tel | date | textarea | zip
    required: bool = True
    cols: int = 6  # width on the portal's 6-column grid
    placeholder: str = ""
    format: str = ""


@dataclass(frozen=True)
class DocSpec:
    label: str
    folder: str
    file_types: tuple[str, ...] = ()  # accepted extensions; empty = nothing to upload
    fields: tuple[Field, ...] = ()
    hint: str = ""
    handled_by: str | None = None

    @property
    def needs_expiry(self) -> bool:
        return any(f.key == EXPIRY_KEY for f in self.fields)

    def to_dict(self) -> dict:
        return {
            "file_types": [FILE_TYPE_NAMES[t] for t in self.file_types],
            "fields": [{"key": f.key, "label": f.label, "kind": f.kind, "required": f.required, "cols": f.cols, "placeholder": f.placeholder, "format": f.format} for f in self.fields],
            "hint": self.hint,
        }


PDF, PDF_OR_JPEG = ("pdf",), ("pdf", "jpg")

DOC_SPECS: dict[str, DocSpec] = {
    "i20": DocSpec("Current I-20", "03_Work_Authorization", PDF),
    "dso_contact": DocSpec(
        "DSO contact information",
        "03_Work_Authorization",
        fields=(Field("name", "Name", cols=2), Field("email", "Email", "email", cols=2), Field("phone", "Phone", "tel", cols=2)),
        hint="Your Designated School Official (DSO) at your university.",
    ),
    "work_authorization": DocSpec(
        "Work authorization (front and back)",
        "03_Work_Authorization",
        PDF,
        fields=(Field("start_date", "Start date", "date"), Field(EXPIRY_KEY, "Expiry date", "date")),
        hint="Upload one PDF with both the front and the back of the card.",
    ),
    "masters_degree": DocSpec("Master's degree certificate", "07_Education", PDF_OR_JPEG),
    "masters_transcripts": DocSpec("Master's degree transcripts", "07_Education", PDF_OR_JPEG),
    "ssn": DocSpec(
        "SSN card (soft copy)",
        "02_Identity",
        PDF_OR_JPEG,
        # Saved encrypted on the profile; the item itself only keeps the last 4 digits.
        fields=(Field(SSN_KEY, "SSN number", cols=3, placeholder="123-45-6789"),),
    ),
    "visa_stamp": DocSpec("Visa stamp in your passport", "03_Work_Authorization", PDF_OR_JPEG),
    "entry_exit_stamp": DocSpec(
        "Entry/exit stamp in your passport",
        "03_Work_Authorization",
        PDF_OR_JPEG,
        hint="The round or rectangular stamp, in red or blue, from when you departed.",
    ),
    "job_details": DocSpec(
        "Job title and generic job duties",
        "04_Offer",
        fields=(
            Field("job_title", "Job title"),
            Field("job_duties", "Generic job duties", "textarea", placeholder="One duty per line, 6 to 7 points"),
        ),
    ),
    "passport": DocSpec(
        "Passport",
        "02_Identity",
        PDF_OR_JPEG,
        fields=(Field(EXPIRY_KEY, "Expiry date", "date"), Field("date_of_birth", "Date of birth", "date")),
    ),
    "contact_number": DocSpec("Contact number", "06_Correspondence", fields=(Field("phone", "Contact Number", "tel", cols=3, placeholder="123-456-7890", format=US_PHONE),)),
    "current_address": DocSpec(
        "Current address",
        "06_Correspondence",
        fields=(
            Field("street", "Street", cols=4),
            Field("apt", "Apt #", required=False, cols=2),
            Field("city", "City", cols=2),
            Field("state", "State", cols=2),
            Field("zip", "ZIP code", "zip", cols=2),
        ),
    ),
}

CHECKLIST = list(DOC_SPECS)


def spec_for(item: DocumentItem) -> DocSpec:
    """The item's spec. Items from the earlier checklist (e.g. resume, photo ID) fall back to a plain upload."""
    spec = DOC_SPECS.get(item.doc_type)
    if spec:
        return spec
    types = ("pdf", "jpg", "png", "docx") if item.doc_type == "resume" else ("pdf", "jpg", "png")
    fields = (Field(EXPIRY_KEY, "Expiry date", "date"),) if item.needs_expiry else ()
    return DocSpec(item.label, item.folder, types, fields, handled_by=item.handled_by)


class DocumentRuleError(Exception):
    pass


def build_checklist(c: Candidate) -> list[str]:
    return list(CHECKLIST)


def ensure_folder(db: Session, c: Candidate) -> CandidateFolder:
    f = db.query(CandidateFolder).filter_by(candidate_id=c.id).one_or_none()
    if f:
        return f
    path = f"candidates/{c.id:06d}-{slugify(c.full_name)}"
    get_storage().makedirs(path, FOLDERS)
    f = CandidateFolder(candidate_id=c.id, path=path, subfolders=FOLDERS, acl=FOLDER_ACL)
    db.add(f)
    audit(db, "folder.created", "candidate", c.id, None, {"path": path})
    db.flush()
    return f


def portal_url(req: DocumentRequest) -> str:
    return f"{get_settings().app_url}/portal/{req.token}"


def active_request(db: Session, c: Candidate) -> DocumentRequest | None:
    return (
        db.query(DocumentRequest)
        .filter(DocumentRequest.candidate_id == c.id, DocumentRequest.status.in_(["open", "complete", "verified"]))
        .order_by(DocumentRequest.id.desc())
        .first()
    )


def create_request(db: Session, c: Candidate, user_id: int | None = None, send: bool = True) -> DocumentRequest:
    existing = active_request(db, c)
    if existing and existing.status == "open":
        return existing
    docs = build_checklist(c)
    ensure_folder(db, c)
    ttl = int(get_setting(db, "documents.portal_ttl_days"))
    req = DocumentRequest(candidate_id=c.id, expires_at=now() + timedelta(days=ttl))
    db.add(req)
    db.flush()
    for d in docs:
        db.add(new_item(req, c, d))
    db.flush()
    audit(db, "documents.requested", "candidate", c.id, user_id, {"docs": docs})
    if send:
        send_request_email(db, c, req, "doc_request")
    return req


def new_item(req: DocumentRequest, c: Candidate, doc_type: str) -> DocumentItem:
    spec = DOC_SPECS[doc_type]
    return DocumentItem(
        request_id=req.id, candidate_id=c.id, doc_type=doc_type, label=spec.label, folder=spec.folder, needs_expiry=spec.needs_expiry, handled_by=spec.handled_by, required=True
    )


def _checklist_text(items: list[DocumentItem]) -> str:
    return "\n".join(f"• {i.label}" for i in items)


def send_request_email(db: Session, c: Candidate, req: DocumentRequest, template: str) -> bool:
    from ..mail import send_email
    from .ai import generate_draft

    if not c.email or c.email_opt_out:
        return False
    items = [i for i in req.items if i.required and i.status in ("missing", "rejected")] if template == "doc_reminder" else list(req.items)
    checklist = _checklist_text(items)
    recruiter = db.get(User, c.owner_id) if c.owner_id else None
    subject, body, _ = generate_draft(
        db, template, c, None, recruiter, {"checklist": checklist, "portal_link": portal_url(req), "portal_expiry": f"{to_local(aware(req.expires_at)):%B %d, %Y}"}
    )
    # The checklist labels come from rule config, not free text, so they're a trusted fragment.
    rec = send_email(db, c.email, subject, body, kind="candidate", candidate_id=c.id, trusted_fragments=[checklist])
    db.add(Interaction(candidate_id=c.id, type="email_out", direction="out", subject=subject, body=body, meta={"email_id": rec.id, "auto": True, "template": template, "status": rec.status}))
    c.last_contact_at = now()
    db.flush()
    return rec.status == "sent"


def missing_items(req: DocumentRequest) -> list[DocumentItem]:
    return [i for i in req.items if i.required and i.status in ("missing", "rejected")]


def email_missing(db: Session, c: Candidate, req: DocumentRequest, user_id: int) -> list[str]:
    """Onboarding asks the candidate for whatever is still missing (or was rejected), with the upload link.

    The link is renewed if it has expired or expires within two days.
    """
    missing = missing_items(req)
    if not missing:
        raise DocumentRuleError("Nothing is missing — every required item has been received")
    if not c.email:
        raise DocumentRuleError("This candidate has no email address")
    if c.email_opt_out:
        raise DocumentRuleError("This candidate has unsubscribed from emails")
    if aware(req.expires_at) < now() + timedelta(days=2):
        req.expires_at = now() + timedelta(days=int(get_setting(db, "documents.portal_ttl_days")))
    if not send_request_email(db, c, req, "doc_reminder"):
        raise DocumentRuleError("The email could not be sent. Please try again.")
    req.last_reminder_at = now()  # the automatic reminders count from here
    labels = [i.label for i in missing]
    audit(db, "documents.missing_emailed", "candidate", c.id, user_id, {"items": labels})
    db.flush()
    return labels


# ---------------------------------------------------------------------------
# Submission + validation
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ZIP_RE = re.compile(r"^\d{5}(-\d{4})?$")
BULLET_RE = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s*")


def duty_points(text: str) -> list[str]:
    """Job duties typed one per line, without any bullet or number prefix."""
    return [p for p in (BULLET_RE.sub("", line).strip() for line in text.splitlines()) if p]


def _validate_file(db: Session, spec: DocSpec, content_type: str, size: int, errors: list[str]) -> None:
    max_mb = float(get_setting(db, "documents.max_file_mb"))
    if ALLOWED_TYPES.get(content_type) not in spec.file_types:
        errors.append(f"File type not accepted ({' or '.join(FILE_TYPE_NAMES[t] for t in spec.file_types)} only)")
    if size > max_mb * 1024 * 1024:
        errors.append(f"File is larger than {max_mb:g} MB")
    if size < 1024:
        errors.append("File looks empty or unreadable")


def _validate_fields(db: Session, spec: DocSpec, raw: dict, errors: list[str], warnings: list[str]) -> dict:
    values: dict[str, str] = {}
    dates: dict[str, date] = {}
    today = to_local(now()).date()
    for f in spec.fields:
        v = str(raw.get(f.key) or "").strip()
        if len(v) > (3000 if f.kind == "textarea" else 200):
            errors.append(f"{f.label} is too long")
            continue
        values[f.key] = v
        if not v:
            if f.required:
                errors.append("Please enter the document's expiry date" if f.key == EXPIRY_KEY else f"Please enter the {f.label.lower()}")
            continue
        if f.format == US_PHONE:
            digits = re.sub(r"\D", "", v)
            if len(digits) != 10:
                errors.append(f"{f.label} must have 10 digits")
            else:
                values[f.key] = f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
        elif f.kind == "email" and not EMAIL_RE.match(v):
            errors.append(f"{f.label} doesn't look like an email address")
        elif f.kind == "tel" and not 10 <= len(re.sub(r"\D", "", v)) <= 15:
            errors.append(f"{f.label} should have 10 to 15 digits")
        elif f.kind == "zip" and not ZIP_RE.match(v):
            errors.append(f"{f.label} should be 5 digits (or ZIP+4)")
        elif f.kind == "date":
            try:
                dates[f.key] = date.fromisoformat(v)
            except ValueError:
                errors.append(f"{f.label} must be a date (YYYY-MM-DD)")
        elif f.key == SSN_KEY:
            from .profile import ProfileError, normalize_ssn

            try:
                values[f.key] = normalize_ssn(v)
            except ProfileError as e:
                errors.append(str(e))
        elif f.key == "job_duties":
            n = len(duty_points(v))
            if n < JOB_DUTIES_MIN:
                errors.append(f"Please list at least {JOB_DUTIES_MIN} job duties, one per line ({n} so far)")
            elif n > JOB_DUTIES_MAX:
                warnings.append(f"{n} job duties listed; {JOB_DUTIES_MIN} to {JOB_DUTIES_MAX} is usually enough")
    exp = dates.get(EXPIRY_KEY)
    if exp:
        if exp <= today:
            errors.append("This document has expired")
        elif exp <= today + timedelta(days=int(get_setting(db, "documents.expiry_warning_days"))):
            warnings.append(f"Expires soon ({exp:%b %d, %Y})")
    start = dates.get("start_date")
    if start and exp and start >= exp:
        errors.append("Start date must be before the expiry date")
    dob = dates.get("date_of_birth")
    if dob and dob >= today:
        errors.append("Date of birth must be in the past")
    return values


def validate_submission(db: Session, item: DocumentItem, fields: dict | None, content_type: str | None = None, size: int | None = None) -> tuple[dict, dict]:
    """Returns (result, cleaned field values). A file is required until one has been stored for the item."""
    spec = spec_for(item)
    errors: list[str] = []
    warnings: list[str] = []
    if spec.file_types:
        if size is not None:
            _validate_file(db, spec, content_type or "", size, errors)
        elif not item.storage_key:
            errors.append("Please choose a file to upload")
    elif size is not None:
        errors.append("No file is needed for this item")
    fields = dict(fields or {})
    # The portal shows the stored SSN masked; sending that back unchanged keeps the SSN on file.
    if fields.get(SSN_KEY) and fields[SSN_KEY] == (item.field_values or {}).get(SSN_KEY):
        from .profile import ssn_of

        fields[SSN_KEY] = ssn_of(db.get(Candidate, item.candidate_id)) or ""
    values = _validate_fields(db, spec, fields, errors, warnings)
    return {"ok": not errors, "errors": errors, "warnings": warnings}, values


def submit_item(
    db: Session, item: DocumentItem, fields: dict | None = None, filename: str | None = None, content_type: str | None = None, data: bytes | None = None
) -> dict:
    """Store a candidate's file and/or typed fields for one checklist item. Nothing is saved if validation fails."""
    req = db.get(DocumentRequest, item.request_id)
    if req.status == "cancelled" or aware(req.expires_at) < now():
        raise DocumentRuleError("This upload link has expired. Please ask your recruiter for a new one.")
    result, values = validate_submission(db, item, fields, content_type, len(data) if data is not None else None)
    if not result["ok"]:
        return result
    if data is not None:
        folder = ensure_folder(db, db.get(Candidate, item.candidate_id))
        key = f"{folder.path}/{item.folder}/{item.doc_type}-{now():%Y%m%d%H%M%S}.{ALLOWED_TYPES[content_type or '']}"
        get_storage().put(key, data)
        item.storage_key = key
        item.filename = (filename or "upload")[:250]
        item.content_type = content_type
        item.size_bytes = len(data)
    if spec_for(item).fields:
        from .profile import mask_ssn, sync_from_document

        item.field_values = {**values, SSN_KEY: mask_ssn(values[SSN_KEY])} if values.get(SSN_KEY) else values
        item.expiry_date = date.fromisoformat(values[EXPIRY_KEY]) if values.get(EXPIRY_KEY) else None
        sync_from_document(db.get(Candidate, item.candidate_id), item.doc_type, values)
    item.status = "uploaded"
    item.uploaded_at = now()
    item.review_note = ""
    item.validation = result
    db.add(Interaction(candidate_id=item.candidate_id, type="document", subject=f"Submitted: {item.label}", meta={"item_id": item.id}))
    audit(db, "document.uploaded", "document", item.id, None, {"candidate_id": item.candidate_id, "doc_type": item.doc_type, "file": data is not None})
    db.flush()
    from .events import emit

    emit(db, "document.uploaded", candidate_id=item.candidate_id, payload={"item_id": item.id, "doc_type": item.doc_type})
    check_complete(db, req)
    return result


def check_complete(db: Session, req: DocumentRequest) -> bool:
    required = [i for i in req.items if i.required]
    if req.status == "open" and required and all(i.status in ("uploaded", "verified") for i in required):
        req.status = "complete"
        req.completed_at = now()
        db.flush()
        from .events import emit

        emit(db, "documents.complete", candidate_id=req.candidate_id, payload={"request_id": req.id})
        return True
    return False


def verify_item(db: Session, item: DocumentItem, user_id: int, approve: bool, note: str = "") -> DocumentItem:
    if item.status not in ("uploaded", "verified", "rejected"):
        raise DocumentRuleError("Nothing uploaded to verify yet")
    item.status = "verified" if approve else "rejected"
    item.verified_by = user_id if approve else None
    item.verified_at = now() if approve else None
    item.review_note = note
    audit(db, "document.verified" if approve else "document.rejected", "document", item.id, user_id, {"note": note})
    req = db.get(DocumentRequest, item.request_id)
    if not approve and req.status == "complete":
        req.status = "open"
    db.flush()
    from .events import emit

    emit(db, "document.verified", candidate_id=item.candidate_id, user_id=user_id, payload={"item_id": item.id, "approved": approve})
    required = [i for i in req.items if i.required]
    if approve and all(i.status == "verified" for i in required):
        req.status = "verified"
        db.flush()
        emit(db, "documents.verified", candidate_id=item.candidate_id, user_id=user_id, payload={"request_id": req.id})
    return item


def reminder_due(db: Session, req: DocumentRequest) -> bool:
    interval = int(get_setting(db, "documents.reminder_interval_hours"))
    last = aware(req.last_reminder_at) or aware(req.created_at)
    return req.status == "open" and now() - last >= timedelta(hours=interval)


def process_reminders(db: Session) -> dict:
    """Every 48h until complete, up to 3 reminders, then escalate to the recruiter."""
    from .notify import notify

    max_rem = int(get_setting(db, "documents.max_reminders"))
    sent = escalated = 0
    for req in db.query(DocumentRequest).filter(DocumentRequest.status == "open").all():
        if not reminder_due(db, req):
            continue
        c = db.get(Candidate, req.candidate_id)
        if req.reminders_sent < max_rem:
            if send_request_email(db, c, req, "doc_reminder"):
                req.reminders_sent += 1
                req.last_reminder_at = now()
                sent += 1
        elif not req.escalated:
            req.escalated = True
            req.last_reminder_at = now()
            missing = [i.label for i in req.items if i.required and i.status in ("missing", "rejected")]
            if c.owner_id:
                notify(
                    db,
                    f"Documents still missing: {c.full_name}",
                    f"{max_rem} reminders sent. Missing: {', '.join(missing)}. A personal call may help.",
                    user_ids=[c.owner_id],
                    link=f"/candidates/{c.id}",
                    kind="escalation",
                    email=True,
                )
            escalated += 1
    db.flush()
    return {"reminders_sent": sent, "escalated": escalated}
