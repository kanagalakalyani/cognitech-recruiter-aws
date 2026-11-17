"""Form I-983 (STEM OPT Training Plan): the candidate fills it in, Onboarding gets it signed and sends it back.

Onboarding emails the candidate a signed link; the initial request carries the blank form as an attachment,
evaluations and the exit evaluation are a plain request (the candidate fills in their own form). On that page the
candidate uploads the filled form as a PDF; Onboarding and the requester are notified. Onboarding downloads
it, has the employer sections signed, uploads the signed PDF and emails it to the candidate. A filled form
can be sent back to the candidate for corrections before it is signed. One form is open at a time; a new
one can be requested once the previous one is completed.
The signed-form email links back to the same page, where the candidate accepts the signed form or asks for
changes (like the offer letter). After a change request Onboarding uploads a revised signed form and sends it.
There are three kinds: the initial training plan, a 6- or 12-month evaluation, and the exit evaluation. Once
an exit evaluation is signed, Onboarding submits it to a Payroll approver (emailed a signed review link, and
given a Payroll ticket), who approves, rejects or holds it; only an approved exit evaluation can be sent.
A revision after the candidate asks for changes goes straight out; admins and Payroll are notified.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..models import Candidate, I983Form, Interaction, Ticket, User
from ..settings_store import get_setting
from ..storage import get_storage
from ..util import now, sign, unsign
from .documents import ensure_folder
from .tickets import create_ticket, resolve

LINK_TTL_DAYS = 30
APPROVAL_LINK_TTL_DAYS = 14
OPEN_STATUSES = ["requested", "submitted", "signed", "pending_approval", "on_hold", "approved", "rejected"]
KINDS = ("initial", "evaluation", "exit")
EVAL_MONTHS = (6, 12)
APPROVER_ROLES = ("payroll",)
APPROVAL_TICKET_KIND = "i983_exit_approval"
# The official blank form, linked on the upload page for older initial requests that have no blank attached.
OFFICIAL_FORM_URL = "https://www.ice.gov/doclib/sevis/pdf/i983.pdf"


# Fixed wording of the candidate emails. The compliance check skips these and scans what Onboarding types.
REQUEST_INTRO = "As part of your onboarding with Cognitech Technologies, please fill in Form I-983 (Training Plan for STEM OPT Students)."
INITIAL_HOWTO = "A blank form is attached to this email. Complete your sections, sign it, and upload it as a PDF using this link:"
EVALUATION_HOWTO = "Complete your part of the evaluation on your Form I-983, sign it, and upload the form as a PDF using this link:"
AFTER_UPLOAD = "Once we receive it, we will complete and sign the employer sections and email the signed form back to you."
CORRECTION_INTRO = "Thank you for sending your Form I-983. A few things need to be corrected before we can sign it:"
CORRECTION_OUTRO = "Please update the form and upload it again using this link:"
SIGNED_SUBJECT = "Your signed Form I-983 from Cognitech Technologies"
SIGNED_INTRO = "Please find attached your Form I-983 (Training Plan for STEM OPT Students), signed by Cognitech Technologies."
SIGNED_OUTRO = "Please keep a copy for your records and submit it to your DSO as required by your school."
SIGNED_REVIEW = "Please review it. To confirm it, or to tell us what should change, use this link:"
REVISED_SUBJECT = "Your revised signed Form I-983 from Cognitech Technologies"
REVISED_INTRO = "As you asked, we've revised your Form I-983. Please find the updated form, signed by Cognitech Technologies, attached."


class I983Error(Exception):
    pass


def kind_of(f: I983Form) -> str:
    return f.kind or "initial"


def label(f: I983Form) -> str:
    """Initial I-983 / 6-month evaluation / 12-month evaluation / Exit evaluation."""
    k = kind_of(f)
    if k == "evaluation":
        return f"{f.eval_months or 12}-month evaluation"
    return "Exit evaluation" if k == "exit" else "Initial I-983"


def _title(f: I983Form) -> str:
    """Added to email subjects for evaluations, e.g. " (12-month evaluation)"."""
    return "" if kind_of(f) == "initial" else f" ({label(f)})"


def _request_intro(f: I983Form) -> str:
    k = kind_of(f)
    if k == "evaluation":
        return f"As part of your STEM OPT reporting with Cognitech Technologies, please complete the {f.eval_months or 12}-month evaluation on your Form I-983."
    if k == "exit":
        return "As your employment with Cognitech Technologies comes to an end, please complete the final (exit) evaluation on your Form I-983."
    return REQUEST_INTRO


def needs_approval(f: I983Form) -> bool:
    """An exit evaluation goes to Payroll once signed; a revision after a change request goes straight out."""
    return kind_of(f) == "exit" and not f.revision_of


def _check_sent(rec) -> None:
    if rec.status == "blocked":
        raise I983Error("The email wasn't sent: your note mentions immigration or legal topics, which can't go in candidate emails. Remove that wording and try again.")
    if rec.status != "sent":
        raise I983Error("The email could not be sent: " + (rec.error or "unknown error"))


def _check_pdf(db: Session, content_type: str, data: bytes, what: str) -> None:
    max_mb = float(get_setting(db, "documents.max_file_mb"))
    if content_type != "application/pdf" or not data.startswith(b"%PDF"):
        raise I983Error(f"Please upload the {what} as a PDF")
    if len(data) > max_mb * 1024 * 1024:
        raise I983Error(f"File is larger than {max_mb:g} MB")
    if len(data) < 200:
        raise I983Error("File looks empty or unreadable")


def _store(db: Session, c: Candidate, kind: str, data: bytes) -> str:
    folder = ensure_folder(db, c)
    key = f"{folder.path}/03_Work_Authorization/i983_{kind}-{now():%Y%m%d%H%M%S%f}.pdf"
    get_storage().put(key, data)
    return key


def _check_can_email(c: Candidate) -> None:
    if c.purged:
        raise I983Error("Candidate record has been purged")
    if not c.email:
        raise I983Error("Add the candidate's email address first")
    if c.email_opt_out:
        raise I983Error("Candidate has unsubscribed from emails; share the I-983 another way")


def current_form(db: Session, candidate_id: int) -> I983Form | None:
    return db.query(I983Form).filter(I983Form.candidate_id == candidate_id).order_by(I983Form.id.desc()).first()


def token(f: I983Form) -> str:
    return sign({"t": "i983", "id": f.id, "c": f.candidate_id}, ttl_seconds=LINK_TTL_DAYS * 86400)


def from_token(db: Session, tok: str) -> I983Form | None:
    body = unsign(tok)
    if not body or body.get("t") != "i983":
        return None
    f = db.get(I983Form, body.get("id"))
    if f is None or f.candidate_id != body.get("c"):
        return None
    return f


def is_latest(db: Session, f: I983Form) -> bool:
    latest = current_form(db, f.candidate_id)
    return latest is not None and latest.id == f.id


def _link(f: I983Form) -> str:
    return f"{get_settings().app_url}/i983/{token(f)}"


def _email_request(db: Session, f: I983Form, c: Candidate, user: User, correction: bool = False):
    from ..mail import send_email

    first = c.full_name.split(" ")[0]
    subject = ("Corrections needed on your Form I-983" if correction else "Please fill in your Form I-983") + _title(f)
    link = _link(f)
    request_intro = _request_intro(f)
    if correction:
        intro = f"{CORRECTION_INTRO}\n\n{f.correction_note}\n\n{CORRECTION_OUTRO}"
    else:
        if kind_of(f) == "initial":
            intro = f"{request_intro} {INITIAL_HOWTO}"
        else:
            intro = f"{request_intro} {EVALUATION_HOWTO}"
    text = (
        f"Hi {first},\n\n"
        f"{intro}\n"
        f"{link}\n\n"
        + (f"{f.message}\n\n" if f.message and not correction else "")
        + f"{AFTER_UPLOAD}\n\n"
        f"This link expires in {LINK_TTL_DAYS} days. You can reply to this email if you have any questions.\n\n"
        f"Best regards,\n{user.name}\nCognitech Technologies"
    )
    # Our own wording names the form; only what Onboarding typed goes through the compliance check.
    fixed = [subject, link, request_intro, INITIAL_HOWTO, EVALUATION_HOWTO, AFTER_UPLOAD, CORRECTION_INTRO, CORRECTION_OUTRO]
    attachments = [{"filename": f.blank_filename or "i983.pdf", "content": get_storage().get(f.blank_key), "content_type": "application/pdf"}] if f.blank_key and not correction else None
    rec = send_email(db, c.email, subject, text, kind="candidate", candidate_id=c.id, user_id=user.id, track=False, trusted_fragments=fixed, attachments=attachments)
    _check_sent(rec)
    return rec


def request(db: Session, c: Candidate, user: User, message: str = "", blank: tuple[str, str, bytes] | None = None, kind: str = "initial", eval_months: int | None = None) -> I983Form:
    """Email the candidate a link to upload their filled I-983. Only the initial request carries a blank form, and it must."""
    if kind not in KINDS:
        raise I983Error("Choose initial, evaluation or exit evaluation")
    if kind == "evaluation" and eval_months not in EVAL_MONTHS:
        raise I983Error("Choose a 6-month or 12-month evaluation")
    if kind == "initial" and not blank:
        raise I983Error("Attach the blank I-983 for the initial request")
    if kind != "initial":
        blank = None  # evaluations and the exit evaluation are a plain request
    _check_can_email(c)
    latest = current_form(db, c.id)
    if latest is not None and latest.status in OPEN_STATUSES:
        raise I983Error(f"An I-983 is already in progress ({latest.status}); finish it before requesting a new one")
    if latest is not None and changes_requested(latest):
        raise I983Error("The candidate asked for changes to the signed form; upload a revised signed form instead")
    f = I983Form(candidate_id=c.id, kind=kind, eval_months=eval_months if kind == "evaluation" else None, message=(message or "").strip(), requested_by=user.id, requested_at=now(), sent_to=c.email)
    if blank:
        filename, content_type, data = blank
        _check_pdf(db, content_type, data, "blank I-983")
        f.blank_key = _store(db, c, "blank", data)
        f.blank_filename = (filename or "i983.pdf")[:250]
    db.add(f)
    db.flush()
    rec = _email_request(db, f, c, user)
    f.request_email_id = rec.id
    c.last_contact_at = now()
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", direction="out", subject=f"{label(f)} requested from {c.email}", body=f.message, meta={"i983_id": f.id, "email_id": rec.id}, occurred_at=now()))
    audit(db, "i983.requested", "candidate", c.id, user.id, {"i983_id": f.id, "kind": kind, "eval_months": f.eval_months, "email_id": rec.id, "to": c.email})
    db.flush()
    return f


def resend(db: Session, f: I983Form, user: User) -> I983Form:
    """Email the candidate a fresh link while we're still waiting for their form."""
    if f.status != "requested":
        raise I983Error("The candidate has already uploaded the form")
    c = db.get(Candidate, f.candidate_id)
    _check_can_email(c)
    rec = _email_request(db, f, c, user, correction=bool(f.correction_note))
    f.sent_to = c.email
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", direction="out", subject=f"I-983 link re-sent to {c.email}", meta={"i983_id": f.id, "email_id": rec.id}, occurred_at=now()))
    audit(db, "i983.resent", "candidate", c.id, user.id, {"i983_id": f.id, "email_id": rec.id})
    db.flush()
    return f


def submit_filled(db: Session, f: I983Form, filename: str, content_type: str, data: bytes, note: str = "", ip: str | None = None) -> I983Form:
    """The candidate uploads the filled form. They can replace it until Onboarding uploads the signed form."""
    from .notify import notify

    if not is_latest(db, f):
        raise I983Error("A newer I-983 request has been sent to you. Please use the link in the most recent email.")
    if f.status not in ("requested", "submitted"):
        raise I983Error("Your form has already been signed, so it can't be changed here. Please reply to the email if something needs to change.")
    _check_pdf(db, content_type, data, "filled I-983")
    c = db.get(Candidate, f.candidate_id)
    replaced = f.status == "submitted"
    f.filled_key = _store(db, c, "filled", data)
    f.filled_filename = (filename or "i983.pdf")[:250]
    f.submitted_at = now()
    f.candidate_note = (note or "").strip()[:4000]
    f.status = "submitted"
    subject = "Candidate uploaded a new copy of the I-983" if replaced else "Candidate uploaded the filled I-983"
    db.add(Interaction(candidate_id=c.id, type="i983", direction="in", subject=subject, body=f.candidate_note, meta={"i983_id": f.id, "ip": ip}, meaningful=True, occurred_at=now()))
    audit(db, "i983.submitted", "candidate", c.id, None, {"i983_id": f.id, "filename": f.filled_filename}, ip)
    ids = [u.id for u in db.query(User).filter(User.role == "onboarding", User.is_active.is_(True)).all()]
    if f.requested_by and f.requested_by not in ids:
        ids.append(f.requested_by)
    body = f"{c.full_name} uploaded the filled Form I-983 ({f.filled_filename}). Download it, get it signed, and upload the signed form on the candidate's I-983 Form tab."
    if f.candidate_note:
        body += f"\n\nNote from {c.full_name.split(' ')[0]}: {f.candidate_note}"
    notify(db, f"I-983 received: {c.full_name}", body, user_ids=ids, link=f"/candidates/{c.id}?tab=i983", kind="success", email=True)
    db.flush()
    return f


def request_corrections(db: Session, f: I983Form, user: User, note: str) -> I983Form:
    """Send the filled form back to the candidate with what needs to change."""
    if f.status != "submitted":
        raise I983Error("Only a form the candidate has uploaded, and that isn't signed yet, can be sent back")
    note = (note or "").strip()
    if not note:
        raise I983Error("Tell the candidate what needs to be corrected")
    c = db.get(Candidate, f.candidate_id)
    _check_can_email(c)
    f.correction_note = note
    f.status = "requested"
    rec = _email_request(db, f, c, user, correction=True)
    f.sent_to = c.email
    c.last_contact_at = now()
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", direction="out", subject="I-983 sent back to the candidate for corrections", body=note, meta={"i983_id": f.id, "email_id": rec.id}, occurred_at=now()))
    audit(db, "i983.corrections_requested", "candidate", c.id, user.id, {"i983_id": f.id, "note": note})
    db.flush()
    return f


def upload_signed(db: Session, f: I983Form, user: User, filename: str, content_type: str, data: bytes) -> I983Form:
    """Onboarding uploads the employer-signed form. It can be replaced until it is emailed to the candidate.

    After the candidate asks for changes to the form they were sent, the upload is a revision: a new form that
    keeps the candidate's filled form and is ready to send. Returns the form the file was stored on.
    """
    revising = changes_requested(f)
    if revising and not is_latest(db, f):
        raise I983Error("A revised signed form has already been uploaded")
    if f.status not in ("submitted", "signed", "rejected") and not revising:
        if f.status == "requested":
            raise I983Error("Upload the signed form once the candidate has sent the filled form")
        if f.status in ("pending_approval", "on_hold", "approved"):
            raise I983Error("This exit evaluation is with Payroll; a new signed form can only be uploaded if Payroll rejects it")
        raise I983Error("The signed form has already been sent to the candidate")
    _check_pdf(db, content_type, data, "signed I-983")
    c = db.get(Candidate, f.candidate_id)
    if revising:
        f = I983Form(
            candidate_id=c.id,
            status="signed",
            blank_key=f.blank_key,
            blank_filename=f.blank_filename,
            message=f.message,
            requested_by=f.requested_by,
            requested_at=f.requested_at,
            sent_to=f.sent_to,
            filled_key=f.filled_key,
            filled_filename=f.filled_filename,
            submitted_at=f.submitted_at,
            candidate_note=f.candidate_note,
            kind=f.kind,
            eval_months=f.eval_months,
            revision_of=f.id,
        )
        db.add(f)
        db.flush()
    f.signed_key = _store(db, c, "signed", data)
    f.signed_filename = (filename or "i983_signed.pdf")[:250]
    f.signed_by = user.id
    f.signed_at = now()
    f.status = "signed"
    # A corrected exit evaluation goes back to Payroll; clear the earlier decision.
    f.decided_at, f.decision_note, f.decided_via = None, None, None
    subject = f"Revised signed {label(f)} uploaded" if f.revision_of else f"Signed {label(f)} uploaded"
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", subject=subject, body=f.signed_filename, meta={"i983_id": f.id}, occurred_at=now()))
    audit(db, "i983.signed_uploaded", "candidate", c.id, user.id, {"i983_id": f.id, "filename": f.signed_filename, "revision_of": f.revision_of})
    db.flush()
    return f


def send_signed(db: Session, f: I983Form, user: User, message: str = "") -> I983Form:
    """Email the signed (or revised) form to the candidate as an attachment, with a link to accept it or ask for changes."""
    from ..mail import send_email

    ready = "approved" if needs_approval(f) else "signed"
    if f.status != ready:
        if f.status == "completed":
            raise I983Error("The signed form has already been sent")
        if needs_approval(f) and f.status in ("signed", "pending_approval", "on_hold", "rejected"):
            raise I983Error("An exit evaluation can only be sent once Payroll approves it")
        raise I983Error("Upload the signed form first")
    c = db.get(Candidate, f.candidate_id)
    _check_can_email(c)
    revised = bool(f.revision_of)
    subject, intro = (REVISED_SUBJECT, REVISED_INTRO) if revised else (SIGNED_SUBJECT, SIGNED_INTRO)
    subject = subject.replace("Form I-983", "Form I-983" + _title(f))
    link = _link(f)
    message = (message or "").strip()
    text = (
        f"Hi {c.full_name.split(' ')[0]},\n\n"
        f"{intro}\n\n"
        + (f"{message}\n\n" if message else "")
        + f"{SIGNED_REVIEW}\n{link}\n\n"
        f"{SIGNED_OUTRO}\n\n"
        "You can reply to this email if you have any questions.\n\n"
        f"Best regards,\n{user.name}\nCognitech Technologies"
    )
    rec = send_email(
        db,
        c.email,
        subject,
        text,
        kind="candidate",
        candidate_id=c.id,
        user_id=user.id,
        track=False,
        trusted_fragments=[subject, intro, SIGNED_REVIEW, link, SIGNED_OUTRO],
        attachments=[{"filename": f.signed_filename or "i983_signed.pdf", "content": get_storage().get(f.signed_key), "content_type": "application/pdf"}],
    )
    _check_sent(rec)
    f.status = "completed"
    f.completed_by = user.id
    f.completed_at = now()
    f.signed_email_id = rec.id
    f.sent_to = c.email
    c.last_contact_at = now()
    what = f"{'Revised signed' if revised else 'Signed'} {label(f)}"
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", direction="out", subject=f"{what} emailed to {c.email}", body=message, meta={"i983_id": f.id, "email_id": rec.id}, occurred_at=now()))
    audit(db, "i983.revision_sent" if revised else "i983.completed", "candidate", c.id, user.id, {"i983_id": f.id, "email_id": rec.id, "to": c.email})
    from .notify import notify

    if revised and kind_of(f) == "exit":
        # Payroll approved the original exit evaluation; admins and Payroll are told that a revision went out.
        ids = [u.id for u in db.query(User).filter(User.role.in_(("admin", "payroll")), User.is_active.is_(True), User.id != user.id).all()]
        notify(db, f"Revised exit evaluation sent: {c.full_name}", f"{user.name} sent a revised exit evaluation (Form I-983) to {c.full_name}.", user_ids=ids, link=f"/candidates/{c.id}?tab=i983")
    if c.owner_id and c.owner_id != user.id:
        notify(db, f"{what} sent: {c.full_name}", f"{user.name} emailed the {what.lower()} (Form I-983) to {c.full_name}.", user_ids=[c.owner_id], link=f"/candidates/{c.id}?tab=i983", kind="success")
    db.flush()
    return f


# ---------------------------------------------------------------------------
# The candidate's answer to the signed form (link in that email)
# ---------------------------------------------------------------------------
def changes_requested(f: I983Form) -> bool:
    return f.status == "completed" and f.candidate_response == "changes_requested"


def respond(db: Session, f: I983Form, action: str, note: str, ip: str | None = None) -> I983Form:
    """The candidate accepts the signed form or asks for changes. Onboarding is notified either way."""
    from .notify import notify

    if action not in ("accept", "changes"):
        raise I983Error("Choose accept or request changes")
    if not is_latest(db, f):
        raise I983Error("A newer Form I-983 has been sent to you. Please use the link in the most recent email.")
    if f.status != "completed":
        raise I983Error("Your signed form hasn't been sent to you yet")
    if f.candidate_response:
        raise I983Error("Your response to this form is already recorded")
    note = (note or "").strip()
    if action == "changes" and not note:
        raise I983Error("Please tell us what you'd like changed")
    c = db.get(Candidate, f.candidate_id)
    f.candidate_response = "accepted" if action == "accept" else "changes_requested"
    f.response_note = note[:4000]
    f.responded_at = now()
    subject = "Candidate accepted the signed I-983" if action == "accept" else "Candidate asked for changes to the signed I-983"
    db.add(Interaction(candidate_id=c.id, type="i983", direction="in", subject=subject, body=f.response_note, meta={"i983_id": f.id, "ip": ip}, meaningful=True, occurred_at=now()))
    audit(db, f"i983.candidate_{f.candidate_response}", "candidate", c.id, None, {"i983_id": f.id}, ip)
    ids = [u.id for u in db.query(User).filter(User.role == "onboarding", User.is_active.is_(True)).all()]
    for uid in (f.completed_by, f.requested_by):
        if uid and uid not in ids:
            ids.append(uid)
    link = f"/candidates/{c.id}?tab=i983"
    if action == "accept":
        notify(db, f"{c.full_name} accepted the signed I-983", f"{c.full_name} accepted the signed Form I-983 ({f.signed_filename}).", user_ids=ids, link=link, kind="success", email=True)
    else:
        notify(db, f"{c.full_name} asked for changes to the I-983", f"{note}\n\nUpload a revised signed form on the candidate's I-983 Form tab.", user_ids=ids, link=link, kind="warning", email=True)
    db.flush()
    return f


FILE_KINDS = {"blank": ("blank_key", "blank_filename"), "filled": ("filled_key", "filled_filename"), "signed": ("signed_key", "signed_filename")}


def file_of(f: I983Form, kind: str) -> tuple[bytes, str] | None:
    """The stored PDF for blank / filled / signed, with its filename."""
    if kind not in FILE_KINDS:
        return None
    key_attr, name_attr = FILE_KINDS[kind]
    key = getattr(f, key_attr)
    if not key:
        return None
    return get_storage().get(key), getattr(f, name_attr) or f"i983_{kind}.pdf"


# ---------------------------------------------------------------------------
# Exit evaluations: Payroll approves the signed form before it goes to the candidate
# ---------------------------------------------------------------------------
def approvers(db: Session) -> list[User]:
    return db.query(User).filter(User.role.in_(APPROVER_ROLES), User.is_active.is_(True)).order_by(User.name).all()


def approval_token(f: I983Form) -> str:
    return sign({"t": "i983_approval", "id": f.id, "a": f.approver_id}, ttl_seconds=APPROVAL_LINK_TTL_DAYS * 86400)


def from_approval_token(db: Session, tok: str) -> I983Form | None:
    body = unsign(tok)
    if not body or body.get("t") != "i983_approval":
        return None
    f = db.get(I983Form, body.get("id"))
    # A token is only valid for the approver it was issued to.
    if f is None or f.approver_id != body.get("a"):
        return None
    return f


def approval_ticket(db: Session, f: I983Form) -> Ticket | None:
    """The open Payroll ticket for this exit evaluation's approval, if any."""
    return (
        db.query(Ticket)
        .filter(Ticket.candidate_id == f.candidate_id, Ticket.team == "payroll", Ticket.kind == APPROVAL_TICKET_KIND, Ticket.status != "resolved")
        .order_by(Ticket.id.desc())
        .first()
    )


def submit_for_approval(db: Session, f: I983Form, user: User, approver_id: int, notes: str = "") -> I983Form:
    """Send a signed exit evaluation to a Payroll team member for approval."""
    from ..mail import send_email

    if not needs_approval(f):
        raise I983Error("Only an exit evaluation needs Payroll approval")
    if f.status != "signed":
        raise I983Error("Upload the signed exit evaluation first" if f.status in ("requested", "submitted", "rejected") else f"This exit evaluation is already {f.status.replace('_', ' ')}")
    approver = db.get(User, approver_id)
    if approver is None or not approver.is_active or approver.role not in APPROVER_ROLES:
        raise I983Error("Choose a Payroll team member as the approver")
    if approver.id == user.id:
        raise I983Error("You can't approve your own exit evaluation; choose another approver")
    c = db.get(Candidate, f.candidate_id)
    f.status = "pending_approval"
    f.approver_id = approver.id
    f.approval_submitted_by = user.id
    f.approval_submitted_at = now()
    f.approval_notes = (notes or "").strip()
    db.flush()
    s = get_settings()
    review = f"{s.api_url}/api/public/i983-approval/{approval_token(f)}"
    in_app = f"{s.app_url}/candidates/{c.id}?tab=i983"
    extra = f"\nNotes from {user.name}:\n{f.approval_notes}\n" if f.approval_notes else ""
    text = (
        f"Hi {approver.name.split(' ')[0]},\n\n"
        f"{user.name} has prepared the exit evaluation (Form I-983) for {c.full_name} and needs your approval before it is sent.\n"
        f"{extra}\n"
        f"Approve, reject or put it on hold here:\n{review}\n\n"
        f"Or open the candidate in the app:\n{in_app}\n\n"
        f"This link expires in {APPROVAL_LINK_TTL_DAYS} days."
    )
    rec = send_email(db, approver.email, f"Approval needed: exit evaluation for {c.full_name}", text, kind="notification", user_id=approver.id, track=False)
    if rec.status != "sent":
        raise I983Error("The approval email could not be sent: " + (rec.error or "unknown error"))
    description = (
        f"{user.name} submitted the exit evaluation (Form I-983) for {c.full_name} for approval by {approver.name}. "
        "Open the candidate's I983 Form tab to approve, reject or put it on hold."
        + (f"\n\nNotes from {user.name}: {f.approval_notes}" if f.approval_notes else "")
    )
    t = create_ticket(db, "payroll", APPROVAL_TICKET_KIND, f"Approve exit evaluation: {c.full_name}", description, candidate=c, requested_by=user.id)
    t.assignee_id = approver.id
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="i983", subject=f"Exit evaluation sent to {approver.name} for approval", body=f.approval_notes, meta={"i983_id": f.id}, occurred_at=now()))
    audit(db, "i983.submitted_for_approval", "candidate", c.id, user.id, {"i983_id": f.id, "approver_id": approver.id})
    db.flush()
    return f


DECISIONS = {"approve": ("approved", "approved"), "reject": ("rejected", "rejected"), "hold": ("on_hold", "put on hold")}


def decide(db: Session, f: I983Form, decision: str, note: str, user: User | None, via: str) -> I983Form:
    """Record Payroll's decision on an exit evaluation: approve, reject or hold. One on hold can later be approved or rejected."""
    from .notify import notify

    if decision not in DECISIONS:
        raise I983Error("Choose approve, reject or hold")
    if f.status not in ("pending_approval", "on_hold"):
        raise I983Error(f"This exit evaluation is already {f.status.replace('_', ' ')}")
    if decision == "hold" and f.status == "on_hold":
        raise I983Error("This exit evaluation is already on hold")
    note = (note or "").strip()
    if decision != "approve" and not note:
        raise I983Error("Please give a reason for " + ("rejecting the exit evaluation" if decision == "reject" else "putting the exit evaluation on hold"))
    actor = user or db.get(User, f.approver_id)
    f.status, verb = DECISIONS[decision]
    f.decided_at = now()
    f.decision_note = note
    f.decided_via = via
    c = db.get(Candidate, f.candidate_id)
    db.add(Interaction(candidate_id=c.id, user_id=actor.id if actor else None, type="i983", subject=f"Exit evaluation {verb} by {actor.name if actor else 'approver'}", body=note, meta={"i983_id": f.id, "via": via}, occurred_at=now()))
    audit(db, f"i983.{f.status}", "candidate", c.id, actor.id if actor else None, {"i983_id": f.id, "via": via, "note": note})
    t = approval_ticket(db, f)
    if t:
        outcome = f"Exit evaluation {verb}" + (f": {note}" if note else "")
        if decision == "hold":
            t.status, t.resolution = "in_progress", outcome  # stays in Payroll's queue
        else:
            resolve(db, t, outcome, actor.id if actor else None, notify_requester=False)  # the submitter is notified below
    if f.approval_submitted_by:
        body = f"{actor.name if actor else 'The approver'} {verb} the exit evaluation for {c.full_name}." + (f"\n\nNote: {note}" if note else "")
        notify(db, f"Exit evaluation {verb}: {c.full_name}", body, user_ids=[f.approval_submitted_by], link=f"/candidates/{c.id}?tab=i983", kind="success" if decision == "approve" else "warning", email=True)
    db.flush()
    return f
