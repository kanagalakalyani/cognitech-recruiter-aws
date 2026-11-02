"""Unauthenticated endpoints: document portal, e-consent, offer letter review, Form I-983 upload, unsubscribe, digest one-click actions, email tracking.

Every endpoint is authorised by an unguessable token (portal / consent) or an HMAC-signed token.
"""
from __future__ import annotations

import base64
import html as html_lib
import json
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import get_db
from ..deps import client_ip
from ..engine import documents, followups
from ..engine.events import emit
from ..models import Candidate, ConsentRecord, DocumentItem, DocumentRequest, EmailEvent, Interaction, Match, OutboundEmail, User
from ..settings_store import get_setting
from ..util import aware, now, to_local, unsign

router = APIRouter(prefix="/api", tags=["public"])

CONSENT_TEXT = (
    "I confirm that Cognitech Technologies has explained its process to me, that my questions about payroll, tax or work "
    "authorization have been routed to the appropriate team, and that I would like to proceed to the documentation step. "
    "I understand this is not a final employment commitment and that I can withdraw at any time by replying to my recruiter."
)
PIXEL = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><html><head><meta name=viewport content='width=device-width,initial-scale=1'><title>{title}</title>"
        "<style>body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f3f4f6;margin:0;padding:24px;color:#111827}"
        ".card{max-width:520px;margin:40px auto;background:#fff;border-radius:12px;padding:28px;box-shadow:0 1px 3px rgba(0,0,0,.08)}"
        "h1{font-size:20px;margin:0 0 12px;color:#0f3d5e}a{color:#0f3d5e}</style></head>"
        f"<body><div class=card><h1>{title}</h1>{body}</div></body></html>"
    )


# ---------------------------------------------------------------------------
# Document portal (the React app renders /portal/:token and calls these)
# ---------------------------------------------------------------------------
def _portal_request(db: Session, token: str) -> DocumentRequest:
    req = db.query(DocumentRequest).filter_by(token=token).one_or_none()
    if req is None or req.status == "cancelled":
        raise HTTPException(404, "This link is not valid")
    if aware(req.expires_at) < now():
        raise HTTPException(410, "This link has expired. Please ask your recruiter for a new one.")
    return req


@router.get("/public/portal/{token}")
def portal(token: str, db: Session = Depends(get_db)):
    req = _portal_request(db, token)
    c = db.get(Candidate, req.candidate_id)
    owner = db.get(User, c.owner_id) if c.owner_id else None
    return {
        "first_name": c.full_name.split(" ")[0],
        "recruiter": owner.name if owner else "Cognitech Talent Acquisition",
        "status": req.status,
        "expires_at": aware(req.expires_at).isoformat(),
        "max_file_mb": get_setting(db, "documents.max_file_mb"),
        "items": [
            {"id": i.id, "label": i.label, "required": i.required, "status": i.status, "handled_by": i.handled_by, "filename": i.filename,
             "values": i.field_values or {}, "validation": i.validation, "review_note": i.review_note if i.status == "rejected" else "",
             **documents.spec_for(i).to_dict()}
            for i in req.items
        ],
    }


@router.post("/public/portal/{token}/items/{item_id}")
async def upload(token: str, item_id: int, request: Request, file: UploadFile | None = File(None), fields: str | None = Form(None), db: Session = Depends(get_db)):
    req = _portal_request(db, token)
    item = db.get(DocumentItem, item_id)
    if item is None or item.request_id != req.id:
        raise HTTPException(404)
    if item.status == "verified":
        raise HTTPException(409, "This document is already verified")
    try:
        values = json.loads(fields) if fields else {}
    except ValueError:
        raise HTTPException(422, "fields must be a JSON object")
    if not isinstance(values, dict):
        raise HTTPException(422, "fields must be a JSON object")
    data = await file.read() if file else None
    try:
        result = documents.submit_item(db, item, values, file.filename if file else None, file.content_type if file else None, data)
    except documents.DocumentRuleError as e:
        raise HTTPException(410, str(e))
    audit(db, "portal.upload", "document", item.id, None, {"ok": result["ok"]}, client_ip(request))
    db.commit()
    return {"item_id": item.id, "status": item.status, **result, "request_status": req.status}


# ---------------------------------------------------------------------------
# E-consent
# ---------------------------------------------------------------------------
@router.get("/public/consent/{token}")
def consent_get(token: str, db: Session = Depends(get_db)):
    rec = db.query(ConsentRecord).filter_by(token=token).one_or_none()
    if rec is None:
        raise HTTPException(404)
    return {"first_name": rec.candidate.full_name.split(" ")[0], "text": rec.consent_text or CONSENT_TEXT, "status": rec.status, "recorded_at": aware(rec.recorded_at).isoformat() if rec.recorded_at else None}


@router.post("/public/consent/{token}")
def consent_post(token: str, body: dict, request: Request, db: Session = Depends(get_db)):
    rec = db.query(ConsentRecord).filter_by(token=token).one_or_none()
    if rec is None:
        raise HTTPException(404)
    if rec.status != "pending":
        raise HTTPException(409, f"Already {rec.status}")
    granted = bool(body.get("granted"))
    rec.status = "granted" if granted else "declined"
    rec.recorded_at = now()
    rec.ip = client_ip(request)
    rec.user_agent = (request.headers.get("user-agent") or "")[:300]
    c = rec.candidate
    db.add(Interaction(candidate_id=c.id, type="consent", subject=f"Consent {rec.status} (e-consent)", meta={"consent_id": rec.id, "ip": rec.ip}, meaningful=True))
    audit(db, f"consent.{rec.status}", "candidate", c.id, None, {"consent_id": rec.id}, rec.ip)
    db.flush()
    if granted:
        emit(db, "consent.recorded", candidate_id=c.id, payload={"consent_id": rec.id})
    elif c.owner_id:
        from ..engine.notify import notify

        notify(db, f"{c.full_name} declined to proceed", "Consider a no-pressure check-in.", user_ids=[c.owner_id], link=f"/candidates/{c.id}")
    db.commit()
    return {"status": rec.status}


# ---------------------------------------------------------------------------
# Offer letter approval (link emailed to the internal approver)
# ---------------------------------------------------------------------------
def _offer_or_page(db: Session, token: str):
    from ..engine import offers

    o = offers.from_token(db, token)
    if o is None:
        return None, _page("Link not valid", "<p>This approval link is invalid or has expired. Open the candidate in the app instead.</p>")
    return o, None


@router.get("/public/offer-approval/{token}")
def offer_approval_page(token: str, db: Session = Depends(get_db)):
    # Payroll decides from the details Onboarding provides; the PDF is not shown here.
    o, err = _offer_or_page(db, token)
    if err:
        return err
    esc = html_lib.escape
    c = o.candidate
    submitter = db.get(User, o.submitted_by) if o.submitted_by else None
    info = (
        f"<p><b>Candidate:</b> {esc(c.full_name)}<br><b>Submitted by:</b> {esc(submitter.name if submitter else '-')}</p>"
        + (f"<p><b>Notes from Onboarding:</b><br>{esc(o.notes).replace(chr(10), '<br>')}</p>" if o.notes else "")
    )
    if o.status not in ("pending_approval", "on_hold"):
        when = to_local(aware(o.decided_at)).strftime("%b %d, %Y %I:%M %p") if o.decided_at else ""
        return _page("Offer letter " + o.status.replace("_", " "), info + f"<p>This offer letter has already been <b>{esc(o.status.replace('_', ' '))}</b> {esc(when)}.</p>")
    if o.status == "on_hold":
        info += f"<p style='background:#ffedd5;color:#9a3412;padding:8px 12px;border-radius:8px'>You put this offer letter on hold: {esc(o.decision_note)}</p>"
    btn = "border-radius:8px;padding:10px 16px;font-size:14px;cursor:pointer"
    form = (
        "<form method=post style='margin-top:16px'>"
        "<label style='display:flex;gap:8px;align-items:flex-start;font-size:14px'><input type=checkbox name=confirm value=1 required style='margin-top:3px'>"
        "<span>I confirm my approval for this offer letter to be issued to the candidate.</span></label>"
        "<textarea name=note rows=3 placeholder='Note (required to reject or hold)' style='width:100%;margin-top:12px;box-sizing:border-box;padding:8px;border:1px solid #d1d5db;border-radius:8px'></textarea>"
        "<div style='display:flex;gap:8px;margin-top:12px'>"
        f"<button name=decision value=approve style='background:#059669;color:#fff;border:0;{btn}'>Approve</button>"
        + ("" if o.status == "on_hold" else f"<button name=decision value=hold formnovalidate style='background:#f97316;color:#fff;border:0;{btn}'>Hold</button>")
        + f"<button name=decision value=reject formnovalidate style='background:#dc2626;color:#fff;border:0;{btn}'>Reject</button>"
        "</div></form>"
    )
    return _page("Offer letter approval", info + form)


@router.post("/public/offer-approval/{token}")
def offer_approval_submit(token: str, decision: str = Form(...), note: str = Form(""), confirm: str = Form(""), db: Session = Depends(get_db)):
    from ..engine import offers

    o, err = _offer_or_page(db, token)
    if err:
        return err
    if decision == "approve" and not confirm:
        return _page("Please confirm", "<p>Tick the confirmation box to approve. <a href=''>Go back</a></p>")
    try:
        offers.decide(db, o, decision, note, None, via="email")
    except offers.OfferError as e:
        return _page("Not recorded", f"<p>{html_lib.escape(str(e))}. <a href=''>Go back</a></p>")
    db.commit()
    if decision == "approve":
        return _page("Offer letter approved", f"<p>Thanks. The offer letter for {html_lib.escape(o.candidate.full_name)} is approved, and Onboarding has been notified.</p>")
    if decision == "hold":
        return _page("Offer letter on hold", "<p>Onboarding has been notified with your note. You can approve or reject it later from this link or in the app.</p>")
    return _page("Offer letter rejected", "<p>Onboarding has been notified with your note so they can upload a corrected version.</p>")


# ---------------------------------------------------------------------------
# Offer letter review (link emailed to the candidate): accept it or ask for changes
# ---------------------------------------------------------------------------
def _candidate_offer(db: Session, token: str):
    from ..engine import offers

    o = offers.from_candidate_token(db, token)
    if o is None:
        raise HTTPException(404, "This link is invalid or has expired")
    return o


@router.get("/public/offer/{token}")
def candidate_offer(token: str, db: Session = Depends(get_db)):
    from ..engine import offers

    o = _candidate_offer(db, token)
    c = db.get(Candidate, o.candidate_id)
    return {
        "first_name": c.full_name.split(" ")[0],
        "filename": o.filename,
        "revised": bool(o.revision_of),
        "sent_at": aware(o.sent_at).isoformat() if o.sent_at else None,
        "response": o.candidate_response,
        "note": o.candidate_note or "",
        "responded_at": aware(o.responded_at).isoformat() if o.responded_at else None,
        "latest": offers.is_latest(db, o),
    }


@router.get("/public/offer/{token}/file")
def candidate_offer_file(token: str, request: Request, download: bool = False, db: Session = Depends(get_db)):
    from ..storage import get_storage

    o = _candidate_offer(db, token)
    audit(db, "offer.candidate_viewed", "candidate", o.candidate_id, None, {"offer_id": o.id}, client_ip(request))
    db.commit()
    disposition = "attachment" if download else "inline"
    return Response(get_storage().get(o.storage_key), media_type=o.content_type, headers={"Content-Disposition": f'{disposition}; filename="{o.filename}"'})


@router.post("/public/offer/{token}")
def candidate_offer_respond(token: str, body: dict, request: Request, db: Session = Depends(get_db)):
    from ..engine import offers

    o = _candidate_offer(db, token)
    try:
        offers.respond(db, o, str(body.get("action") or ""), str(body.get("note") or ""), client_ip(request))
    except offers.OfferError as e:
        raise HTTPException(409 if o.candidate_response or not offers.is_latest(db, o) else 422, str(e))
    db.commit()
    return {"response": o.candidate_response}


# ---------------------------------------------------------------------------
# Form I-983 (link emailed to the candidate): download the blank form, upload the filled one
# ---------------------------------------------------------------------------
def _candidate_i983(db: Session, token: str):
    from ..engine import i983

    f = i983.from_token(db, token)
    if f is None:
        raise HTTPException(404, "This link is invalid or has expired")
    return f


@router.get("/public/i983/{token}")
def candidate_i983(token: str, db: Session = Depends(get_db)):
    from ..engine import i983

    f = _candidate_i983(db, token)
    c = db.get(Candidate, f.candidate_id)
    return {
        "first_name": c.full_name.split(" ")[0],
        "kind": i983.kind_of(f),
        "label": i983.label(f),
        # The candidate only sees that we're finishing up while Payroll reviews an exit evaluation.
        "status": "signed" if f.status in ("pending_approval", "on_hold", "approved", "rejected") else f.status,
        "message": f.message,
        "correction_note": f.correction_note if f.status == "requested" else "",
        "has_blank": bool(f.blank_key),
        "blank_filename": f.blank_filename,
        "official_form_url": i983.OFFICIAL_FORM_URL,
        "filled_filename": f.filled_filename,
        "submitted_at": aware(f.submitted_at).isoformat() if f.submitted_at else None,
        "has_signed": f.status == "completed",
        "signed_filename": f.signed_filename if f.status == "completed" else None,
        "completed_at": aware(f.completed_at).isoformat() if f.completed_at else None,
        "revised": bool(f.revision_of),
        "response": f.candidate_response,
        "response_note": f.response_note or "",
        "responded_at": aware(f.responded_at).isoformat() if f.responded_at else None,
        "latest": i983.is_latest(db, f),
        "max_file_mb": float(get_setting(db, "documents.max_file_mb")),
    }


@router.get("/public/i983/{token}/file/{kind}")
def candidate_i983_file(token: str, kind: str, request: Request, download: bool = False, db: Session = Depends(get_db)):
    from ..engine import i983

    f = _candidate_i983(db, token)
    # The candidate gets the blank form, their own upload, and the signed form once it has been sent to them.
    if kind not in ("blank", "filled", "signed") or (kind == "signed" and f.status != "completed"):
        raise HTTPException(404, "File not found")
    found = i983.file_of(f, kind)
    if found is None:
        raise HTTPException(404, "File not found")
    data, filename = found
    audit(db, "i983.candidate_viewed", "candidate", f.candidate_id, None, {"i983_id": f.id, "kind": kind}, client_ip(request))
    db.commit()
    disposition = "attachment" if download else "inline"
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'{disposition}; filename="{filename}"'})


@router.post("/public/i983/{token}")
async def candidate_i983_upload(token: str, request: Request, file: UploadFile = File(...), note: str = Form(""), db: Session = Depends(get_db)):
    from ..engine import i983

    f = _candidate_i983(db, token)
    try:
        i983.submit_filled(db, f, file.filename or "i983.pdf", file.content_type or "", await file.read(), note, client_ip(request))
    except i983.I983Error as e:
        db.rollback()
        raise HTTPException(409 if not i983.is_latest(db, f) or f.status not in ("requested", "submitted") else 422, str(e))
    db.commit()
    return {"status": f.status}


def _i983_approval_or_page(db: Session, token: str):
    from ..engine import i983

    f = i983.from_approval_token(db, token)
    if f is None:
        return None, _page("Link not valid", "<p>This approval link is invalid or has expired. Open the candidate in the app instead.</p>")
    return f, None


@router.get("/public/i983-approval/{token}")
def i983_approval_page(token: str, db: Session = Depends(get_db)):
    # Like the offer letter, Payroll decides from the details Onboarding provides; the PDF is not shown here.
    f, err = _i983_approval_or_page(db, token)
    if err:
        return err
    esc = html_lib.escape
    c = f.candidate
    submitter = db.get(User, f.approval_submitted_by) if f.approval_submitted_by else None
    info = (
        f"<p><b>Exit evaluation (Form I-983)</b><br><b>Candidate:</b> {esc(c.full_name)}<br><b>Submitted by:</b> {esc(submitter.name if submitter else '-')}</p>"
        + (f"<p><b>Notes from Onboarding:</b><br>{esc(f.approval_notes).replace(chr(10), '<br>')}</p>" if f.approval_notes else "")
    )
    if f.status not in ("pending_approval", "on_hold"):
        when = to_local(aware(f.decided_at)).strftime("%b %d, %Y %I:%M %p") if f.decided_at else ""
        state = "sent to the candidate" if f.status == "completed" else f.status.replace("_", " ")
        return _page("Exit evaluation " + state, info + f"<p>This exit evaluation has already been <b>{esc(state)}</b> {esc(when)}.</p>")
    if f.status == "on_hold":
        info += f"<p style='background:#ffedd5;color:#9a3412;padding:8px 12px;border-radius:8px'>You put this exit evaluation on hold: {esc(f.decision_note or '')}</p>"
    btn = "border-radius:8px;padding:10px 16px;font-size:14px;cursor:pointer"
    form = (
        "<form method=post style='margin-top:16px'>"
        "<label style='display:flex;gap:8px;align-items:flex-start;font-size:14px'><input type=checkbox name=confirm value=1 required style='margin-top:3px'>"
        "<span>I confirm my approval for this exit evaluation to be sent to the candidate.</span></label>"
        "<textarea name=note rows=3 placeholder='Note (required to reject or hold)' style='width:100%;margin-top:12px;box-sizing:border-box;padding:8px;border:1px solid #d1d5db;border-radius:8px'></textarea>"
        "<div style='display:flex;gap:8px;margin-top:12px'>"
        f"<button name=decision value=approve style='background:#059669;color:#fff;border:0;{btn}'>Approve</button>"
        + ("" if f.status == "on_hold" else f"<button name=decision value=hold formnovalidate style='background:#f97316;color:#fff;border:0;{btn}'>Hold</button>")
        + f"<button name=decision value=reject formnovalidate style='background:#dc2626;color:#fff;border:0;{btn}'>Reject</button>"
        "</div></form>"
    )
    return _page("Exit evaluation approval", info + form)


@router.post("/public/i983-approval/{token}")
def i983_approval_submit(token: str, decision: str = Form(...), note: str = Form(""), confirm: str = Form(""), db: Session = Depends(get_db)):
    from ..engine import i983

    f, err = _i983_approval_or_page(db, token)
    if err:
        return err
    if decision == "approve" and not confirm:
        return _page("Please confirm", "<p>Tick the confirmation box to approve. <a href=''>Go back</a></p>")
    try:
        i983.decide(db, f, decision, note, None, via="email")
    except i983.I983Error as e:
        return _page("Not recorded", f"<p>{html_lib.escape(str(e))}. <a href=''>Go back</a></p>")
    db.commit()
    name = html_lib.escape(f.candidate.full_name)
    if decision == "approve":
        return _page("Exit evaluation approved", f"<p>Thanks. The exit evaluation for {name} is approved, and Onboarding has been notified.</p>")
    if decision == "hold":
        return _page("Exit evaluation on hold", "<p>Onboarding has been notified with your note. You can approve or reject it later from this link or in the app.</p>")
    return _page("Exit evaluation rejected", "<p>Onboarding has been notified with your note so they can upload a corrected version.</p>")


@router.post("/public/i983/{token}/respond")
def candidate_i983_respond(token: str, body: dict, request: Request, db: Session = Depends(get_db)):
    from ..engine import i983

    f = _candidate_i983(db, token)
    try:
        i983.respond(db, f, str(body.get("action") or ""), str(body.get("note") or ""), client_ip(request))
    except i983.I983Error as e:
        raise HTTPException(409 if f.candidate_response or not i983.is_latest(db, f) else 422, str(e))
    db.commit()
    return {"response": f.candidate_response}


# ---------------------------------------------------------------------------
# Unsubscribe (candidates: outreach emails; staff: daily digest)
# ---------------------------------------------------------------------------
@router.get("/public/unsubscribe/{token}")
def unsubscribe(token: str, db: Session = Depends(get_db)):
    body = unsign(token)
    if not body:
        return _page("Link not valid", "<p>This unsubscribe link is invalid.</p>")
    if body["k"] == "candidate":
        c = db.get(Candidate, body["id"])
        if c:
            c.email_opt_out = True
            from ..engine.outreach import stop_sequences

            stop_sequences(db, c.id, "unsubscribed")
            audit(db, "candidate.unsubscribed", "candidate", c.id, None, {"via": "link"})
            db.commit()
        return _page("You're unsubscribed", "<p>You won't receive further outreach emails from Cognitech Technologies. If this was a mistake, just reply to your recruiter.</p>")
    if body["k"] == "digest":
        u = db.get(User, body["id"])
        if u:
            u.digest_enabled = False
            audit(db, "digest.unsubscribed", "user", u.id, u.id, {})
            db.commit()
        return _page("Daily digest turned off", f"<p>You can turn it back on any time in <a href='{get_settings().app_url}/settings?tab=digest'>Settings → Digest</a>.</p>")
    return _page("Link not valid", "")


# ---------------------------------------------------------------------------
# Digest one-click actions (snooze / not a fit)
# ---------------------------------------------------------------------------
@router.get("/public/digest-action/{token}")
def digest_action(token: str, db: Session = Depends(get_db)):
    body = unsign(token)
    app = get_settings().app_url
    if not body:
        return _page("Link expired", f"<p>This action link has expired. <a href='{app}'>Open Recruiter Home</a>.</p>")
    c = db.get(Candidate, body["c"])
    u = db.get(User, body["u"])
    if c is None or u is None:
        raise HTTPException(404)
    if body["a"] == "snooze":
        followups.snooze(db, c, 1)
        audit(db, "digest.snooze", "candidate", c.id, u.id, {})
        msg = "snoozed"
    elif body["a"] == "not_fit":
        if body.get("r"):
            m = db.query(Match).filter_by(candidate_id=c.id, requirement_id=body["r"]).one_or_none()
            if m:
                m.status = "not_fit"
        c.hot_reply = False
        db.add(Interaction(candidate_id=c.id, user_id=u.id, type="note", subject="Marked not a fit from daily digest", meta={"requirement_id": body.get("r")}))
        audit(db, "digest.not_fit", "candidate", c.id, u.id, {"requirement_id": body.get("r")})
        msg = "not_fit"
    else:
        raise HTTPException(422)
    db.commit()
    return RedirectResponse(f"{app}/candidates/{c.id}?done={msg}", status_code=303)


# ---------------------------------------------------------------------------
# Email tracking
# ---------------------------------------------------------------------------
@router.get("/t/o/{email_id}.gif")
def track_open(email_id: str, db: Session = Depends(get_db)):
    e = db.get(OutboundEmail, email_id)
    if e:
        e.open_count = (e.open_count or 0) + 1
        e.opened_at = e.opened_at or now()
        db.add(EmailEvent(email_id=email_id, type="open"))
        db.commit()
    return Response(PIXEL, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.get("/t/c/{email_id}")
def track_click(email_id: str, u: str, db: Session = Depends(get_db)):
    url = unquote(u)
    s = get_settings()
    allowed_hosts = {urlparse(s.app_url).netloc, urlparse(s.api_url).netloc}
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.netloc not in allowed_hosts:
        e = db.get(OutboundEmail, email_id)
        if e is None or url not in (e.html or ""):
            raise HTTPException(400, "Unknown link")  # prevents open redirects
    e = db.get(OutboundEmail, email_id)
    if e:
        e.click_count = (e.click_count or 0) + 1
        e.opened_at = e.opened_at or now()
        db.add(EmailEvent(email_id=email_id, type="click", url=url[:2000]))
        db.commit()
    return RedirectResponse(url, status_code=302)
