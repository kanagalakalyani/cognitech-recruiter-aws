"""Offer letters: Onboarding uploads a finished PDF once and submits it to Payroll for approval.

The approver (a Payroll team member) gets an email with a signed link to a review page where they can
approve, reject or put the letter on hold. They can also decide from the candidate's Offer letter tab.
Payroll decides from the details Onboarding provides; the PDF itself is only shown to Onboarding,
TA leads and admins.
Once approved, Onboarding emails the letter to the candidate with the PDF attached. The letter is
uploaded one time; a new version can only be uploaded after Payroll rejects it.
The offer email links to a page where the candidate accepts the letter or asks for changes. After a
change request Onboarding uploads a revised letter and sends it straight to the candidate (no second
Payroll approval); admins and Payroll are notified that a revised letter went out.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..constants import TEAMS
from ..models import Candidate, Interaction, OfferLetter, Ticket, User
from ..settings_store import get_setting
from ..storage import get_storage
from ..util import now, sign, to_local, unsign
from .documents import ensure_folder
from .tickets import create_ticket, resolve

APPROVER_ROLES = ("payroll",)
LINK_TTL_DAYS = 14
CANDIDATE_LINK_TTL_DAYS = 30
OPEN_STATUSES = ["uploaded", "pending_approval", "on_hold", "approved", "sent"]


class OfferError(Exception):
    pass


def approvers(db: Session) -> list[User]:
    return db.query(User).filter(User.role.in_(APPROVER_ROLES), User.is_active.is_(True)).order_by(User.name).all()


def upload(db: Session, c: Candidate, user: User, filename: str, content_type: str, data: bytes, notes: str = "") -> OfferLetter:
    max_mb = float(get_setting(db, "documents.max_file_mb"))
    if content_type != "application/pdf" or not data.startswith(b"%PDF"):
        raise OfferError("Please upload the offer letter as a PDF")
    if len(data) > max_mb * 1024 * 1024:
        raise OfferError(f"File is larger than {max_mb:g} MB")
    if len(data) < 200:
        raise OfferError("File looks empty or unreadable")
    # One-time upload: a corrected version is only accepted after Payroll rejects the letter,
    # or after the candidate asks for changes to the letter they were sent (a revision).
    active = [x for x in db.query(OfferLetter).filter(OfferLetter.candidate_id == c.id, OfferLetter.status.in_(OPEN_STATUSES)).all() if not changes_requested(x)]
    if active:
        raise OfferError(f"An offer letter has already been uploaded ({active[0].status.replace('_', ' ')}); a new one can only be uploaded if Payroll rejects it or the candidate asks for changes")
    latest = latest_letter(db, c.id)
    folder = ensure_folder(db, c)
    key = f"{folder.path}/04_Offer/offer_letter_draft-{now():%Y%m%d%H%M%S}.pdf"
    get_storage().put(key, data)
    o = OfferLetter(
        candidate_id=c.id,
        storage_key=key,
        filename=(filename or "offer_letter.pdf")[:250],
        content_type=content_type,
        size_bytes=len(data),
        notes=(notes or "").strip(),
        uploaded_by=user.id,
        uploaded_at=now(),
        revision_of=latest.id if latest is not None and changes_requested(latest) else None,
    )
    db.add(o)
    db.flush()
    subject = "Revised offer letter uploaded" if o.revision_of else "Offer letter uploaded"
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="offer_letter", subject=subject, body=o.filename, meta={"offer_id": o.id}, occurred_at=now()))
    audit(db, "offer.uploaded", "candidate", c.id, user.id, {"offer_id": o.id, "filename": o.filename})
    db.flush()
    return o


def changes_requested(o: OfferLetter) -> bool:
    return o.status == "sent" and o.candidate_response == "changes_requested"


def latest_letter(db: Session, candidate_id: int) -> OfferLetter | None:
    return db.query(OfferLetter).filter(OfferLetter.candidate_id == candidate_id, OfferLetter.status != "superseded").order_by(OfferLetter.id.desc()).first()


def approval_token(o: OfferLetter) -> str:
    return sign({"t": "offer", "id": o.id, "a": o.approver_id}, ttl_seconds=LINK_TTL_DAYS * 86400)


def from_token(db: Session, token: str) -> OfferLetter | None:
    body = unsign(token)
    if not body or body.get("t") != "offer":
        return None
    o = db.get(OfferLetter, body.get("id"))
    # A token is only valid for the approver it was issued to.
    if o is None or o.approver_id != body.get("a"):
        return None
    return o


def submit(db: Session, o: OfferLetter, user: User, approver_id: int) -> OfferLetter:
    if o.revision_of:
        raise OfferError("A revised offer letter goes straight to the candidate; it doesn't need Payroll approval")
    if o.status != "uploaded":
        raise OfferError(f"This offer letter is already {o.status.replace('_', ' ')}")
    approver = db.get(User, approver_id)
    if approver is None or not approver.is_active or approver.role not in APPROVER_ROLES:
        raise OfferError("Choose a Payroll team member as the approver")
    if approver.id == user.id:
        raise OfferError("You can't approve your own offer letter; choose another approver")
    c = db.get(Candidate, o.candidate_id)
    o.status = "pending_approval"
    o.submitted_by = user.id
    o.submitted_at = now()
    o.approver_id = approver.id
    db.flush()
    _email_approver(db, o, c, user, approver)
    open_approval_ticket(db, o, c, user, approver)  # the ticket notifies the Payroll team
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="offer_letter", subject=f"Offer letter sent to {approver.name} for approval", meta={"offer_id": o.id}, occurred_at=now()))
    audit(db, "offer.submitted", "candidate", c.id, user.id, {"offer_id": o.id, "approver_id": approver.id})
    db.flush()
    return o


APPROVAL_TICKET_KIND = "offer_approval"


def approval_ticket(db: Session, o: OfferLetter) -> Ticket | None:
    """The open Payroll ticket for this offer letter's approval, if any."""
    return (
        db.query(Ticket)
        .filter(Ticket.candidate_id == o.candidate_id, Ticket.team == "payroll", Ticket.kind == APPROVAL_TICKET_KIND, Ticket.status != "resolved")
        .order_by(Ticket.id.desc())
        .first()
    )


def open_approval_ticket(db: Session, o: OfferLetter, c: Candidate, submitter: User | None, approver: User | None, quiet: bool = False) -> Ticket:
    """Put the approval in the Delegation Center as a Payroll ticket assigned to the approver."""
    notes = f"\n\nNotes from {submitter.name}: {o.notes}" if submitter and o.notes else ""
    description = (
        f"{submitter.name if submitter else 'Onboarding'} submitted the offer letter for {c.full_name} for approval"
        f"{f' by {approver.name}' if approver else ''}. Open the candidate's Offer letter tab to approve, reject or put it on hold.{notes}"
    )
    if quiet:  # backfill: no notifications
        sla = TEAMS["payroll"]["sla_hours"]
        t = Ticket(team="payroll", kind=APPROVAL_TICKET_KIND, subject=f"Approve offer letter: {c.full_name}", description=description, candidate_id=c.id,
                   requested_by=o.submitted_by, sla_hours=sla, due_at=(o.submitted_at or now()) + timedelta(hours=sla))
        db.add(t)
    else:
        t = create_ticket(db, "payroll", APPROVAL_TICKET_KIND, f"Approve offer letter: {c.full_name}", description, candidate=c, requested_by=submitter.id if submitter else None)
    t.assignee_id = approver.id if approver else None
    db.flush()
    return t


def ensure_approval_tickets(db: Session) -> None:
    """Offer letters waiting for Payroll from before approvals became tickets get one. Safe to run on every start."""
    for o in db.query(OfferLetter).filter(OfferLetter.status.in_(["pending_approval", "on_hold"])).all():
        if approval_ticket(db, o) is None:
            t = open_approval_ticket(db, o, db.get(Candidate, o.candidate_id), db.get(User, o.submitted_by) if o.submitted_by else None, db.get(User, o.approver_id) if o.approver_id else None, quiet=True)
            if o.status == "on_hold":
                t.status, t.resolution = "in_progress", f"On hold: {o.decision_note}"
    db.commit()


def _email_approver(db: Session, o: OfferLetter, c: Candidate, submitter: User, approver: User) -> None:
    from ..mail import send_email

    s = get_settings()
    review = f"{s.api_url}/api/public/offer-approval/{approval_token(o)}"
    in_app = f"{s.app_url}/candidates/{c.id}?tab=offer"
    notes = f"\nNotes from {submitter.name}:\n{o.notes}\n" if o.notes else ""
    text = (
        f"Hi {approver.name.split(' ')[0]},\n\n"
        f"{submitter.name} has prepared an offer letter for {c.full_name} and needs your approval before it is issued.\n"
        f"{notes}\n"
        f"Approve, reject or put it on hold here:\n{review}\n\n"
        f"Or open the candidate in the app:\n{in_app}\n\n"
        f"This link expires in {LINK_TTL_DAYS} days."
    )
    rec = send_email(db, approver.email, f"Approval needed: offer letter for {c.full_name}", text, kind="notification", user_id=approver.id, track=False)
    if rec.status != "sent":
        raise OfferError("The approval email could not be sent: " + (rec.error or "unknown error"))


DECISIONS = {"approve": ("approved", "approved"), "reject": ("rejected", "rejected"), "hold": ("on_hold", "put on hold")}


def decide(db: Session, o: OfferLetter, decision: str, note: str, user: User | None, via: str) -> OfferLetter:
    """Record Payroll's decision: approve, reject or hold. A letter on hold can later be approved or rejected."""
    if decision not in DECISIONS:
        raise OfferError("Choose approve, reject or hold")
    if o.status not in ("pending_approval", "on_hold"):
        raise OfferError(f"This offer letter is already {o.status.replace('_', ' ')}")
    if decision == "hold" and o.status == "on_hold":
        raise OfferError("This offer letter is already on hold")
    if decision != "approve" and not (note or "").strip():
        raise OfferError("Please give a reason for " + ("rejecting the offer letter" if decision == "reject" else "putting the offer letter on hold"))
    approve = decision == "approve"
    approver = db.get(User, o.approver_id)
    actor = user or approver
    o.status, verb = DECISIONS[decision]
    o.decided_at = now()
    o.decision_note = (note or "").strip()
    o.decided_via = via
    c = db.get(Candidate, o.candidate_id)
    db.add(
        Interaction(
            candidate_id=c.id,
            user_id=actor.id if actor else None,
            type="offer_letter",
            subject=f"Offer letter {verb} by {actor.name if actor else 'approver'}",
            body=o.decision_note,
            meta={"offer_id": o.id, "via": via},
            occurred_at=now(),
        )
    )
    audit(db, f"offer.{o.status}", "candidate", c.id, actor.id if actor else None, {"offer_id": o.id, "via": via, "note": o.decision_note})
    t = approval_ticket(db, o)
    if t:
        outcome = f"Offer letter {verb}" + (f": {o.decision_note}" if o.decision_note else "")
        if decision == "hold":
            t.status, t.resolution = "in_progress", outcome  # stays in Payroll's queue
        else:
            resolve(db, t, outcome, actor.id if actor else None, notify_requester=False)  # the submitter is notified below
    if o.submitted_by:
        from .notify import notify

        body = f"{actor.name if actor else 'The approver'} {verb} the offer letter for {c.full_name}."
        if o.decision_note:
            body += f"\n\nNote: {o.decision_note}"
        notify(db, f"Offer letter {verb}: {c.full_name}", body, user_ids=[o.submitted_by], link=f"/candidates/{c.id}?tab=offer", kind="success" if approve else "warning", email=True)
    db.flush()
    return o


def send_to_candidate(db: Session, o: OfferLetter, user: User, message: str = "") -> OfferLetter:
    """Email the approved (or revised) offer letter to the candidate, with the PDF attached and a link to respond."""
    from ..mail import send_email

    revised = bool(o.revision_of) and o.status == "uploaded"
    if o.status != "approved" and not revised:
        raise OfferError("Only an approved offer letter can be sent" if o.status != "sent" else "This offer letter has already been sent")
    c = db.get(Candidate, o.candidate_id)
    if c.purged:
        raise OfferError("Candidate record has been purged")
    if not c.email:
        raise OfferError("Add the candidate's email address before sending the offer letter")
    if c.email_opt_out:
        raise OfferError("Candidate has unsubscribed from emails; share the offer letter another way")
    message = (message or "").strip()
    review = f"{get_settings().app_url}/offer/{candidate_token(o)}"
    intro = (
        "As you asked, we've revised your offer letter. Please find the updated letter from Cognitech Technologies attached."
        if revised
        else "Thank you for your time through our process. Please find your offer letter from Cognitech Technologies attached."
    )
    text = (
        f"Hi {c.full_name.split(' ')[0]},\n\n"
        f"{intro}\n\n"
        + (f"{message}\n\n" if message else "")
        + "Please review it carefully. To accept it, or to tell us what should change, use this link:\n"
        f"{review}\n\n"
        "You can also reply to this email if you have any questions.\n\n"
        f"Best regards,\n{user.name}\nCognitech Technologies"
    )
    pdf = get_storage().get(o.storage_key)
    rec = send_email(
        db,
        c.email,
        "Your revised offer letter from Cognitech Technologies" if revised else "Your offer letter from Cognitech Technologies",
        text,
        kind="candidate",
        candidate_id=c.id,
        user_id=user.id,
        track=False,
        attachments=[{"filename": o.filename, "content": pdf, "content_type": o.content_type}],
    )
    if rec.status != "sent":
        raise OfferError("The offer letter could not be sent: " + (rec.error or "unknown error"))
    o.status = "sent"
    o.sent_by = user.id
    o.sent_at = now()
    o.sent_to = c.email
    o.email_id = rec.id
    c.last_contact_at = now()
    # Employment starts on the day the offer letter goes out, unless Onboarding has already set a start date.
    if not c.employment_start_date:
        c.employment_start_date = to_local(o.sent_at).date()
    label = "Revised offer letter" if revised else "Offer letter"
    db.add(Interaction(candidate_id=c.id, user_id=user.id, type="offer_letter", direction="out", subject=f"{label} emailed to {c.email}", body=message, meta={"offer_id": o.id, "email_id": rec.id}, occurred_at=now()))
    audit(db, "offer.revision_sent" if revised else "offer.sent", "candidate", c.id, user.id, {"offer_id": o.id, "email_id": rec.id, "to": c.email})
    from .notify import notify

    if revised:
        # Payroll approved the original; admins and Payroll are told that a revised version went out.
        ids = [u.id for u in db.query(User).filter(User.role.in_(("admin", "payroll")), User.is_active.is_(True), User.id != user.id).all()]
        notify(db, f"Revised offer letter sent: {c.full_name}", f"{user.name} sent a revised offer letter to {c.full_name} · {to_local(o.sent_at):%b %d, %Y, %I:%M %p}", user_ids=ids, link=f"/candidates/{c.id}?tab=offer")
    if c.owner_id and c.owner_id != user.id:
        notify(db, f"{label} sent: {c.full_name}", f"{user.name} emailed the {'revised' if revised else 'approved'} offer letter to {c.full_name}.", user_ids=[c.owner_id], link=f"/candidates/{c.id}?tab=offer", kind="success")
    db.flush()
    return o


# ---------------------------------------------------------------------------
# The candidate's answer (link in the offer email)
# ---------------------------------------------------------------------------
def candidate_token(o: OfferLetter) -> str:
    return sign({"t": "offer_c", "id": o.id, "c": o.candidate_id}, ttl_seconds=CANDIDATE_LINK_TTL_DAYS * 86400)


def from_candidate_token(db: Session, token: str) -> OfferLetter | None:
    body = unsign(token)
    if not body or body.get("t") != "offer_c":
        return None
    o = db.get(OfferLetter, body.get("id"))
    if o is None or o.candidate_id != body.get("c") or o.status != "sent":
        return None
    return o


def is_latest(db: Session, o: OfferLetter) -> bool:
    latest = latest_letter(db, o.candidate_id)
    return latest is not None and latest.id == o.id


def respond(db: Session, o: OfferLetter, action: str, note: str, ip: str | None = None) -> OfferLetter:
    """The candidate accepts the offer letter or asks for changes. Onboarding is notified either way."""
    from .notify import notify

    if action not in ("accept", "changes"):
        raise OfferError("Choose accept or request changes")
    if not is_latest(db, o):
        raise OfferError("A newer offer letter has been sent to you. Please use the link in the most recent email.")
    if o.candidate_response:
        raise OfferError("Your response to this offer letter is already recorded")
    note = (note or "").strip()
    if action == "changes" and not note:
        raise OfferError("Please tell us what you'd like changed")
    c = db.get(Candidate, o.candidate_id)
    o.candidate_response = "accepted" if action == "accept" else "changes_requested"
    o.candidate_note = note[:4000]
    o.responded_at = now()
    subject = "Candidate accepted the offer letter" if action == "accept" else "Candidate asked for changes to the offer letter"
    db.add(Interaction(candidate_id=c.id, type="offer_letter", direction="in", subject=subject, body=o.candidate_note, meta={"offer_id": o.id, "ip": ip}, meaningful=True, occurred_at=now()))
    audit(db, f"offer.candidate_{o.candidate_response}", "candidate", c.id, None, {"offer_id": o.id}, ip)
    ids = [u.id for u in db.query(User).filter(User.role == "onboarding", User.is_active.is_(True)).all()]
    if o.sent_by:
        ids.append(o.sent_by)
    link = f"/candidates/{c.id}?tab=offer"
    if action == "accept":
        notify(db, f"{c.full_name} accepted the offer letter", f"{c.full_name} accepted the offer letter ({o.filename}).", user_ids=ids, link=link, kind="success", email=True)
    else:
        notify(db, f"{c.full_name} asked for changes to the offer letter", f"{note}\n\nUpload a revised offer letter on the candidate's Offer letter tab.", user_ids=ids, link=link, kind="warning", email=True)
    db.flush()
    return o
