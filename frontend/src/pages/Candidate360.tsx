import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRightLeft,
  BellPlus,
  Briefcase,
  Check,
  CheckCircle2,
  Circle,
  Download,
  ExternalLink,
  Eye,
  FileText,
  Flame,
  Headphones,
  Linkedin,
  Lock,
  Mail,
  PauseCircle,
  MessageSquare,
  Moon,
  Phone,
  Send,
  ShieldCheck,
  Upload,
  Sparkles,
  TicketCheck,
  UserRound,
  XCircle,
} from "lucide-react";
import { DraftCard } from "../components/DraftCard";
import { Avatar, Badge, Button, Card, cx, Empty, ErrorBox, Field, Loading, Modal, ScoreBadge, StageBadge, Tabs, useToast } from "../components/ui";
import { api, errMsg, getToken, patch, post, put } from "../lib/api";
import { isStaff, useAuth } from "../lib/auth";
import { fmtDate, fmtDateTime, formatContactNumber, humanize, OUTCOMES, relTime, STAGE_LABELS, STAGE_ORDER, TEAM_LABELS, WORK_AUTHORIZATIONS } from "../lib/format";
import { useApi } from "../lib/hooks";
import { formatPhone } from "./Home";

// A record may still hold an older value (e.g. Green Card); keep it selectable so editing other fields doesn't clear it.
const workAuthOptions = (current?: string) => (current && !WORK_AUTHORIZATIONS.includes(current) ? [current, ...WORK_AUTHORIZATIONS] : WORK_AUTHORIZATIONS);
// Onboarding, Payroll and admins see the profile view of the candidate record; everyone else the original 18 fields.
// Admins also get the original record below it, so they see all the data.
const PROFILE_VIEW_ROLES = ["onboarding", "payroll", "admin"];
const TYPES = ["W-2", "C2C", "Either"];
const ARRANGEMENTS = ["Remote", "Hybrid", "Onsite", "Flexible"];
const SOURCES = ["LinkedIn", "Job Posting", "Cold Call", "Cold Email", "Recruitment Post", "Referral", "Database", "Other"];

// Offer letter decisions shown next to the candidate's name: approved green, on hold orange, rejected red.
const OFFER_DECISION_BADGE: Record<string, { label: string; tone: string }> = {
  approved: { label: "Approved", tone: "green" },
  on_hold: { label: "Hold", tone: "orange" },
  rejected: { label: "Rejected", tone: "red" },
};

export default function Candidate360() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const toast = useToast();
  const { data, error, loading, reload } = useApi<any>(`/api/candidates/${id}`, [id]);
  const { data: meta } = useApi<any>("/api/candidates/meta");
  const { data: users } = useApi<any[]>("/api/users");
  const [tab, setTab] = useState(params.get("tab") || "overview");
  const [modal, setModal] = useState<null | "call" | "stage" | "delegate" | "followup">(null);
  const staff = isStaff(user);

  // Deep links from the daily digest and Recruiter Home.
  useEffect(() => {
    const action = params.get("action");
    const done = params.get("done");
    if (done === "snooze") toast("success", "Snoozed until tomorrow");
    if (done === "not_fit") toast("success", "Marked not a fit for that requirement");
    if (action === "call") {
      setTab("call");
      setModal("call");
    }
    if (action === "draft" && staff) {
      const kind = params.get("kind") || "cold_email";
      const rq = params.get("requirement");
      setTab("outreach");
      post(`/api/candidates/${id}/drafts`, { kind, requirement_id: rq ? Number(rq) : null })
        .then(() => {
          toast("success", "Draft created — review it below");
          reload();
        })
        .catch((e) => toast("error", errMsg(e)));
    }
    if (action || done) {
      params.delete("action");
      params.delete("done");
      params.delete("kind");
      params.delete("requirement");
      setParams(params, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (loading && !data) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data || !meta) return <Loading />;
  const c = data.candidate;
  // Payroll's decision on the current offer letter (newest that hasn't been replaced) shows in place of the stage.
  const currentOffer = (data.offer_letters || []).find((o: any) => o.status !== "superseded");
  const offerDecision = currentOffer && OFFER_DECISION_BADGE[currentOffer.status];

  async function act(fn: () => Promise<any>, ok: string) {
    try {
      await fn();
      toast("success", ok);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    }
  }

  const draftKinds = [
    ["linkedin_note", "LinkedIn connection note"],
    ["cold_email", "Cold email"],
    ["follow_up", "Follow-up"],
    ["reengagement", "Re-engagement"],
    ["offer_explainer", "Offer / documentation explainer"],
    ["check_in", "Nurture check-in"],
  ];

  return (
    <>
      {/* Header */}
      <div className="card p-4 mb-4">
        <div className="flex flex-wrap items-start gap-4">
          <Avatar name={c.full_name} size={10} />
          <div className="flex-1 min-w-[16rem]">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold">{c.full_name}</h1>
              {offerDecision ? (
                <span title={`Pipeline stage: ${STAGE_LABELS[c.stage] || c.stage}`}>
                  <Badge tone={offerDecision.tone}>{offerDecision.label}</Badge>
                </span>
              ) : (
                <StageBadge stage={c.stage} />
              )}
              {c.hot_reply && (
                <Badge tone="red">
                  <Flame className="h-3 w-3" /> Hot reply
                </Badge>
              )}
              {c.email_opt_out && <Badge tone="gray">Unsubscribed</Badge>}
              {c.vendor_conflict?.conflict && (
                <Badge tone="red" title={(c.vendor_conflict.details || []).join("\n")}>
                  <AlertTriangle className="h-3 w-3" /> Vendor conflict
                </Badge>
              )}
            </div>
            <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">{c.headline || (c.skills || []).join(", ")}</div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2 text-xs text-slate-500">
              {c.email && (
                <span className="inline-flex items-center gap-1">
                  <Mail className="h-3.5 w-3.5" /> {c.email}
                </span>
              )}
              {c.phone && (
                <span className="inline-flex items-center gap-1">
                  <Phone className="h-3.5 w-3.5" /> {formatPhone(c.phone)}
                </span>
              )}
              {c.linkedin_url && (
                <a className="inline-flex items-center gap-1 hover:underline" href={`https://${c.linkedin_url}`} target="_blank" rel="noreferrer">
                  <Linkedin className="h-3.5 w-3.5" /> LinkedIn <ExternalLink className="h-3 w-3" />
                </a>
              )}
              <span>Owner: {data.owner || "Unassigned"}</span>
              <span>Last contact: {relTime(c.last_contact_at)}</span>
              <span>Next follow-up: {c.next_follow_up_at ? fmtDateTime(c.next_follow_up_at) : "—"}</span>
            </div>
          </div>
          <div className="text-right">
            <div className="text-xs text-slate-500">Suggested fit</div>
            <div className="text-2xl font-semibold">{c.fit_score != null ? `${Math.round(c.fit_score)}%` : "—"}</div>
          </div>
        </div>
        {staff && (
          <div className="flex flex-wrap gap-2 mt-4">
            <Button variant="primary" icon={<Phone className="h-4 w-4" />} onClick={() => setModal("call")}>
              Log call
            </Button>
            <DraftMenu kinds={draftKinds} onPick={(k) => act(() => post(`/api/candidates/${id}/drafts`, { kind: k }), "Draft created").then(() => setTab("outreach"))} />
            <Button icon={<Send className="h-4 w-4" />} disabled={!c.email || c.email_opt_out} onClick={() => act(() => post(`/api/candidates/${id}/sequence`, {}), "Sequence drafted — approve it in Outreach").then(() => setTab("outreach"))}>
              Start email sequence
            </Button>
            <Button icon={<TicketCheck className="h-4 w-4" />} onClick={() => setModal("delegate")}>
              Delegate
            </Button>
            <Button icon={<BellPlus className="h-4 w-4" />} onClick={() => setModal("followup")}>
              Follow-up
            </Button>
            <Button icon={<Moon className="h-4 w-4" />} variant="ghost" onClick={() => act(() => post(`/api/candidates/${id}/snooze?days=1`), "Snoozed until tomorrow")}>
              Snooze
            </Button>
            <Button icon={<ArrowRightLeft className="h-4 w-4" />} variant="ghost" onClick={() => setModal("stage")}>
              Move stage
            </Button>
          </div>
        )}
      </div>

      <StageProgress stage={c.stage} gates={data.gates} transitions={data.transitions} />

      <div className="mt-4">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { key: "overview", label: "Overview" },
            { key: "call", label: "Call guide" },
            { key: "qualification", label: "Qualification" },
            { key: "process", label: "Process & consent" },
            { key: "documents", label: "Documents", count: data.documents.items.length || undefined },
            ...(user && OFFER_ROLES.includes(user.role) ? [{ key: "offer", label: "Offer letter", count: data.offer_letters?.filter((o: any) => o.status === "pending_approval").length || undefined }] : []),
            ...(user && I983_ROLES.includes(user.role) ? [{ key: "i983", label: "I983 Form", count: i983Count(data.i983_forms || [], user) || undefined }] : []),
            { key: "outreach", label: "Outreach", count: data.drafts.filter((d: any) => ["pending_approval", "blocked", "manual_send"].includes(d.status)).length || undefined },
            { key: "timeline", label: "Timeline", count: data.timeline.length },
            { key: "tickets", label: "Tickets", count: data.tickets.length || undefined },
          ]}
        />
      </div>
      <div className="mt-4">
        {tab === "overview" &&
          (user && PROFILE_VIEW_ROLES.includes(user.role) ? (
            <div className="space-y-4">
              <ProfileOverview data={data} reload={reload} />
              {user.role === "admin" && <Overview data={data} meta={meta} users={users || []} staff={staff} reload={reload} belowProfile />}
            </div>
          ) : (
            <Overview data={data} meta={meta} users={users || []} staff={staff} reload={reload} />
          ))}
        {tab === "call" && <CallGuide meta={meta} onLog={() => setModal("call")} staff={staff} />}
        {tab === "qualification" && <Qualification data={data} meta={meta} staff={staff} reload={reload} />}
        {tab === "process" && <ProcessConsent data={data} meta={meta} staff={staff} reload={reload} />}
        {tab === "documents" && <Documents data={data} reload={reload} />}
        {tab === "offer" && user && OFFER_ROLES.includes(user.role) && <OfferLetter data={data} reload={reload} />}
        {tab === "i983" && user && I983_ROLES.includes(user.role) && <I983Tab data={data} reload={reload} />}
        {tab === "outreach" && <Outreach data={data} reload={reload} />}
        {tab === "timeline" && <Timeline items={data.timeline} />}
        {tab === "tickets" && <Tickets items={data.tickets} />}
      </div>

      <CallModal open={modal === "call"} onClose={() => setModal(null)} candidate={c} meta={meta} onDone={reload} calllist={params.get("calllist")} />
      <StageModal open={modal === "stage"} onClose={() => setModal(null)} candidate={c} onDone={reload} />
      <DelegateModal open={modal === "delegate"} onClose={() => setModal(null)} candidateId={c.id} onDone={reload} />
      <FollowUpModal open={modal === "followup"} onClose={() => setModal(null)} candidateId={c.id} onDone={reload} />
    </>
  );
}

// ---------------------------------------------------------------------------
function DraftMenu({ kinds, onPick }: { kinds: string[][]; onPick: (k: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <Button icon={<Sparkles className="h-4 w-4" />} onClick={() => setOpen(!open)}>
        Draft message
      </Button>
      {open && (
        <div className="absolute z-20 mt-1 w-64 card shadow-lg py-1" onMouseLeave={() => setOpen(false)}>
          {kinds.map(([k, label]) => (
            <button
              key={k}
              className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-50 dark:hover:bg-white/5"
              onClick={() => {
                setOpen(false);
                onPick(k);
              }}
            >
              {label}
            </button>
          ))}
          <div className="px-3 py-1.5 text-[11px] text-slate-500 border-t border-slate-100 dark:border-white/5">AI drafts in the playbook tone. You approve everything.</div>
        </div>
      )}
    </div>
  );
}

function StageProgress({ stage, gates, transitions }: { stage: string; gates: any; transitions: any[] }) {
  const idx = STAGE_ORDER.indexOf(stage);
  const isOutcome = OUTCOMES.includes(stage);
  const reached = new Set(transitions.map((t) => t.to_stage));
  const steps = [...STAGE_ORDER, "outcome"];
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold">Pipeline progress</h2>
        <div className="flex flex-wrap gap-2 text-xs">
          <Gate ok={gates.comfort_check_complete} label="Comfort check" />
          <Gate ok={gates.consent_granted} label="Consent" />
          <Gate ok={gates.documents_verified} label="Docs verified" />
        </div>
      </div>
      <ol className="flex items-start gap-1 overflow-x-auto scrollbar-thin pb-1">
        {steps.map((s, i) => {
          const done = s === "outcome" ? isOutcome : isOutcome ? reached.has(s) : i < idx;
          const current = s === "outcome" ? isOutcome : i === idx;
          const label = s === "outcome" ? (isOutcome ? STAGE_LABELS[stage] : "Placed / Closed / Hold") : STAGE_LABELS[s];
          const gated = ["docs_requested", "docs_received", "onboarding", "marketing_pipeline"].includes(s);
          return (
            <li key={s} className="flex-1 min-w-[84px]">
              <div className={cx("h-1.5 rounded-full", current ? "bg-brand-700 dark:bg-brand-300" : done ? "bg-brand-400/70" : "bg-slate-200 dark:bg-white/10")} />
              <div className={cx("mt-1.5 text-[11px] leading-tight flex items-center gap-1", current ? "font-semibold text-brand-800 dark:text-brand-100" : done ? "text-slate-600 dark:text-slate-300" : "text-slate-400")}>
                {gated && !gates.consent_granted && <Lock className="h-3 w-3 shrink-0" />}
                <span>
                  {i + 1}. {label}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function Gate({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 ring-1 ring-inset", ok ? "text-[#006300] ring-emerald-200 bg-emerald-50 dark:text-[#0ca30c] dark:bg-emerald-500/10 dark:ring-emerald-400/20" : "text-slate-500 ring-slate-200 dark:ring-white/10")}>
      {ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Circle className="h-3.5 w-3.5" />} {label}
    </span>
  );
}

// ---------------------------------------------------------------------------
const ADDRESS_FIELDS: [string, string, string][] = [
  ["street", "Street", "sm:col-span-4"],
  ["apt", "Apt #", "sm:col-span-2"],
  ["city", "City", "sm:col-span-2"],
  ["state", "State", "sm:col-span-2"],
  ["zip", "ZIP code", "sm:col-span-2"],
];
const EMPLOYMENT_STATUS: Record<string, { label: string; tone: string }> = {
  active: { label: "Active", tone: "green" },
  terminated: { label: "Terminated", tone: "red" },
  not_started: { label: "Not started", tone: "gray" },
};
// Date-only values are read at midday so the local timezone can't shift them to the previous day.
const showDate = (d?: string | null) => (d ? fmtDate(`${d}T12:00:00`, { month: "short", day: "numeric", year: "numeric" }) : null);
const addressText = (a: Record<string, string> = {}) =>
  [[a.street, a.apt && `Apt ${a.apt}`].filter(Boolean).join(", "), [a.city, [a.state, a.zip].filter(Boolean).join(" ")].filter(Boolean).join(", ")].filter(Boolean).join(", ");

function Info({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-sm mt-0.5 break-words">{children}</dd>
    </div>
  );
}
const dash = <span className="text-slate-400">—</span>;
const tileTitle = (icon: ReactNode, label: string) => (
  <span className="inline-flex items-center gap-2">
    <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-200">{icon}</span>
    {label}
  </span>
);
const restricted = (
  <span className="inline-flex items-center gap-1 text-slate-400">
    <Lock className="h-3 w-3" /> Restricted
  </span>
);

/** Onboarding / Payroll candidate record: basic profile, employment details and extras. Only Onboarding and admins edit it. */
function ProfileOverview({ data, reload }: any) {
  const c = data.candidate;
  const p = data.profile;
  const { user } = useAuth();
  const toast = useToast();
  const canEdit = user?.role === "onboarding" || user?.role === "admin";
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<any>({});
  const [busy, setBusy] = useState(false);

  function startEdit() {
    setForm({
      full_name: c.full_name || "",
      phone: c.phone || "",
      email: c.email || "",
      address: { street: "", apt: "", city: "", state: "", zip: "", ...(p.address || {}) },
      work_authorization: c.work_authorization || "",
      ssn: p.ssn || "",
      university: c.university || "",
      passport_expiry_date: p.passport_expiry_date || "",
      date_of_birth: p.date_of_birth || "",
      employment_start_date: c.employment_start_date || "",
      employment_end_date: c.employment_end_date || "",
      dso_contact: { name: "", email: "", phone: "", ...(p.dso_contact || {}) },
      job_role: p.job_role || "",
      current_project_status: c.current_project_status || "",
      linkedin_url: c.linkedin_url || "",
      source: c.source || "",
      skills: (c.skills || []).join(", "),
    });
    setEditing(true);
  }

  async function save() {
    setBusy(true);
    try {
      const dates = ["passport_expiry_date", "date_of_birth", "employment_start_date", "employment_end_date"];
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, dates.includes(k) && !v ? null : v]));
      await patch(`/api/candidates/${c.id}/profile`, body);
      toast("success", "Candidate record saved");
      setEditing(false);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const set = (k: string) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const setIn = (group: string, k: string) => (e: { target: { value: string } }) => setForm({ ...form, [group]: { ...form[group], [k]: e.target.value } });
  const text = (k: string, type = "text", placeholder?: string) => <input className="input" type={type} value={form[k] ?? ""} onChange={set(k)} placeholder={placeholder} />;
  const status = EMPLOYMENT_STATUS[p.employment_status] || EMPLOYMENT_STATUS.not_started;
  const statusBadge = <Badge tone={status.tone}>{status.label}</Badge>;
  const sensitive = (v: ReactNode) => (p.pii_visible ? v || dash : restricted);
  const dso = p.dso_contact || {};

  return (
    <div className="space-y-3">
      {canEdit && (
        <div className="flex justify-end gap-2">
          {editing ? (
            <>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" loading={busy} onClick={save}>
                Save
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={startEdit}>
              Edit
            </Button>
          )}
        </div>
      )}
      <Card title={tileTitle(<UserRound className="h-4 w-4" />, "Basic profile details")}>
        {editing ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Name">{text("full_name")}</Field>
            <Field label="Contact / phone no">{text("phone", "tel")}</Field>
            <Field label="Email">{text("email", "email")}</Field>
            <div className="sm:col-span-2">
              <Field label="Address">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-6">
                  {ADDRESS_FIELDS.map(([k, label, span]) => (
                    <input key={k} className={cx("input", span)} placeholder={label} aria-label={label} value={form.address[k]} onChange={setIn("address", k)} />
                  ))}
                </div>
              </Field>
            </div>
            <Field label="Status" hint="Follows the employment start and end dates">
              {statusBadge}
            </Field>
            <Field label="Work authorization">
              <Select value={form.work_authorization} onChange={(v) => setForm({ ...form, work_authorization: v })} options={workAuthOptions(c.work_authorization)} />
            </Field>
            <Field label="SSN number">{text("ssn", "text", "123-45-6789")}</Field>
            <Field label="University">{text("university")}</Field>
            <Field label="Passport expiry date">{text("passport_expiry_date", "date")}</Field>
            <Field label="Date of birth">{text("date_of_birth", "date")}</Field>
          </div>
        ) : (
          <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
            <Info label="Name">{c.full_name}</Info>
            <Info label="Contact / phone no">{c.phone ? formatPhone(c.phone) : dash}</Info>
            <Info label="Email">{c.email || dash}</Info>
            <Info label="Address" className="sm:col-span-2">
              {sensitive(addressText(p.address))}
            </Info>
            <Info label="Status">{statusBadge}</Info>
            <Info label="Work authorization">{c.work_authorization || dash}</Info>
            <Info label="SSN number">{p.ssn ? <span className="tabular">{p.ssn}</span> : dash}</Info>
            <Info label="University">{c.university || dash}</Info>
            <Info label="Passport expiry date">{sensitive(showDate(p.passport_expiry_date))}</Info>
            <Info label="Date of birth">{sensitive(showDate(p.date_of_birth))}</Info>
          </dl>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2 items-start">
        <Card title={tileTitle(<Briefcase className="h-4 w-4" />, "Employment details")} subtitle="The start date is set when the offer letter is emailed to the candidate.">
          {editing ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Start date" hint="Defaults to the offer letter send date">
                  {text("employment_start_date", "date")}
                </Field>
                <Field label="End date" hint="Only if they were terminated">
                  {text("employment_end_date", "date")}
                </Field>
              </div>
              <Field label="DSO information">
                <div className="space-y-2">
                  <input className="input" placeholder="Name" aria-label="DSO name" value={form.dso_contact.name} onChange={setIn("dso_contact", "name")} />
                  <input className="input" type="email" placeholder="Email" aria-label="DSO email" value={form.dso_contact.email} onChange={setIn("dso_contact", "email")} />
                  <input className="input" type="tel" placeholder="Phone" aria-label="DSO phone" value={form.dso_contact.phone} onChange={setIn("dso_contact", "phone")} />
                </div>
              </Field>
              <Field label="Job role">{text("job_role")}</Field>
            </div>
          ) : (
            <dl className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Info label="Start date">{showDate(c.employment_start_date) || dash}</Info>
                <Info label="End date">{showDate(c.employment_end_date) || dash}</Info>
              </div>
              <Info label="DSO information">
                {dso.name || dso.email || dso.phone ? (
                  <>
                    {dso.name && <div>{dso.name}</div>}
                    {dso.email && <div className="text-slate-600 dark:text-slate-300">{dso.email}</div>}
                    {dso.phone && <div className="text-slate-600 dark:text-slate-300 tabular">{dso.phone}</div>}
                  </>
                ) : (
                  dash
                )}
              </Info>
              <Info label="Job role">{p.job_role || dash}</Info>
            </dl>
          )}
        </Card>

        <Card title={tileTitle(<Sparkles className="h-4 w-4" />, "Extras")}>
          {editing ? (
            <div className="space-y-3">
              <Field label="Project status">{text("current_project_status")}</Field>
              <Field label="LinkedIn URL">{text("linkedin_url")}</Field>
              <Field label="Sourced by">
                <Select value={form.source} onChange={(v) => setForm({ ...form, source: v })} options={SOURCES.includes(c.source) || !c.source ? SOURCES : [c.source, ...SOURCES]} />
              </Field>
              <Field label="Primary skills" hint="Separate with commas">
                {text("skills")}
              </Field>
            </div>
          ) : (
            <dl className="space-y-3">
              <Info label="Project status">{c.current_project_status || dash}</Info>
              <Info label="LinkedIn URL">
                {c.linkedin_url ? (
                  <a href={c.linkedin_url.startsWith("http") ? c.linkedin_url : `https://${c.linkedin_url}`} target="_blank" rel="noreferrer" className="text-brand-700 dark:text-brand-200 hover:underline">
                    {c.linkedin_url}
                  </a>
                ) : (
                  dash
                )}
              </Info>
              <Info label="Sourced by">{c.source || dash}</Info>
              <Info label="Primary skills">
                {(c.skills || []).length ? (
                  <div className="flex flex-wrap gap-1">
                    {c.skills.map((s: string) => (
                      <Badge key={s}>{s}</Badge>
                    ))}
                  </div>
                ) : (
                  dash
                )}
              </Info>
            </dl>
          )}
        </Card>
      </div>
    </div>
  );
}

/** Employment start/end dates. Onboarding sets them; the end date is only for people who were terminated. */
function Employment({ c, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const canEdit = user?.role === "onboarding" || user?.role === "admin";
  const [editing, setEditing] = useState(false);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [busy, setBusy] = useState(false);
  const startDate = c.employment_start_date;
  const endDate = c.employment_end_date;
  // Only people on the employee roster (Onboarding stage onward, or already started) have employment dates.
  if (!startDate && !["onboarding", "marketing_pipeline", "placed"].includes(c.stage)) return null;
  const problem = end && !start ? "Set the start date before an end date." : start && end && end < start ? "End date can't be before the start date." : "";

  async function save() {
    setBusy(true);
    try {
      await patch(`/api/candidates/${c.id}/profile`, { employment_start_date: start || null, employment_end_date: end || null });
      toast("success", "Employment dates saved");
      setEditing(false);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title="Employment"
      actions={
        <div className="flex items-center gap-2">
          {endDate ? <Badge tone="red">Terminated</Badge> : startDate ? <Badge tone="green">Active</Badge> : <Badge>Not started</Badge>}
          {canEdit && !editing && (
            <Button
              size="sm"
              onClick={() => {
                setStart(startDate || "");
                setEnd(endDate || "");
                setEditing(true);
              }}
            >
              Edit
            </Button>
          )}
        </div>
      }
    >
      {editing ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Start date">
              <input type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            </Field>
            <Field label="End date" hint="Only if they were terminated">
              <input type="date" className="input" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} />
            </Field>
          </div>
          {problem && <p className="mt-2 text-sm text-red-700 dark:text-red-300">{problem}</p>}
          <div className="mt-3 flex justify-end gap-2">
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button size="sm" variant="primary" loading={busy} disabled={!!problem} onClick={save}>
              Save
            </Button>
          </div>
        </>
      ) : (
        <dl className="grid grid-cols-2 gap-x-6 gap-y-1">
          <dt className="text-xs text-slate-500">Start date</dt>
          <dt className="text-xs text-slate-500">End date</dt>
          <dd className="text-sm">{showDate(startDate) || "—"}</dd>
          <dd className="text-sm">{showDate(endDate) || "—"}</dd>
        </dl>
      )}
    </Card>
  );
}

// Fields the profile tiles already show; left out of the original record when it sits below them (admin view).
const PROFILE_TILE_FIELDS = ["full_name", "email", "phone", "linkedin_url", "source", "skills", "current_project_status", "work_authorization"];

function Overview({ data, meta, users, staff, reload, belowProfile }: any) {
  const c = data.candidate;
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<any>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm({ ...c, skills: (c.skills || []).join(", ") }), [c.id, c.updated_at]);

  async function save() {
    setBusy(true);
    try {
      const body: any = {};
      for (const [k] of meta.database_fields as [string, string][]) {
        if (["stage", "last_contact_at", "next_follow_up_at"].includes(k)) continue;
        if (form[k] !== c[k]) body[k] = k === "years_experience" ? (form[k] === "" ? null : Number(form[k])) : k === "owner_id" ? (form[k] ? Number(form[k]) : null) : form[k];
      }
      if (body.skills === (c.skills || []).join(", ")) delete body.skills;
      await patch(`/api/candidates/${c.id}`, body);
      toast("success", "Saved — match scores refreshed");
      setEditing(false);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const input = (k: string) => {
    const v = form[k] ?? "";
    const set = (val: any) => setForm({ ...form, [k]: val });
    if (k === "work_authorization") return <Select value={v} onChange={set} options={workAuthOptions(v)} />;
    if (k === "preferred_type") return <Select value={v} onChange={set} options={TYPES} />;
    if (k === "work_arrangement") return <Select value={v} onChange={set} options={ARRANGEMENTS} />;
    if (k === "source") return <Select value={v} onChange={set} options={SOURCES} />;
    if (k === "owner_id")
      return (
        <select className="input" value={v || ""} onChange={(e) => set(e.target.value)}>
          <option value="">Unassigned</option>
          {users.filter((u: any) => u.role === "recruiter").map((u: any) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </select>
      );
    return <input className="input" value={v} onChange={(e) => set(e.target.value)} type={k === "years_experience" ? "number" : "text"} />;
  };

  const display = (k: string) => {
    const v = c[k];
    if (k === "stage") return <StageBadge stage={v} />;
    if (k === "owner_id") return data.owner || "Unassigned";
    if (k === "skills") return (v || []).length ? <div className="flex flex-wrap gap-1">{v.map((s: string) => <Badge key={s}>{s}</Badge>)}</div> : "—";
    if (k.endsWith("_at")) return v ? fmtDateTime(v) : "—";
    if (k === "phone" && v) return formatPhone(v);
    return v === null || v === "" || v === undefined ? <span className="text-slate-400">—</span> : String(v);
  };

  const ps = data.profile_summary;
  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card
        className="xl:col-span-2"
        title={belowProfile ? "Recruiting details" : "Candidate record (18 fields)"}
        subtitle={belowProfile ? "Pipeline, availability, compensation and ownership." : "Kept current automatically from calls, emails, forms and uploads."}
        actions={
          staff &&
          (editing ? (
            <>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" loading={busy} onClick={save}>
                Save
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={() => setEditing(true)}>
              Edit
            </Button>
          ))
        }
      >
        <dl className="grid sm:grid-cols-2 gap-x-6 gap-y-3">
          {(meta.database_fields as [string, string][]).filter(([k]) => !belowProfile || !PROFILE_TILE_FIELDS.includes(k)).map(([k, label]) => (
            <div key={k}>
              <dt className="text-xs text-slate-500">{label}</dt>
              <dd className="text-sm mt-0.5">{editing && !["stage", "last_contact_at", "next_follow_up_at"].includes(k) ? input(k) : display(k)}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <div className="space-y-4">
        {!belowProfile && <Employment c={c} reload={reload} />}
        <Card title="Profile summary" subtitle="Read this before reaching out.">
          <div className="text-sm font-medium">{ps.headline}</div>
          {ps.education && <div className="text-xs text-slate-500 mt-0.5">{ps.education}</div>}
          <div className="flex flex-wrap gap-1 mt-2">
            {ps.highlighted_skills.map((s: any) => (
              <Badge key={s.skill} tone={s.match ? "green" : "gray"}>
                {s.match && <Check className="h-3 w-3" />}
                {s.skill}
              </Badge>
            ))}
          </div>
          {ps.projects.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs text-slate-600 dark:text-slate-300 list-disc pl-4">
              {ps.projects.map((p: string, i: number) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          )}
          <div className="mt-3 rounded-lg bg-brand-50 dark:bg-brand-500/10 px-3 py-2 text-xs">
            <span className="font-medium">Talking point:</span> {ps.talking_point}
          </div>
        </Card>
        <Card title="Matching requirements">
          {data.matches.length === 0 ? (
            <Empty title="No open requirements match yet" />
          ) : (
            <div className="space-y-2">
              {data.matches.map((m: any) => (
                <div key={m.requirement_id} className="flex items-center gap-2">
                  <div className="flex-1 min-w-0">
                    <Link to={`/requirements/${m.requirement_id}`} className="text-sm font-medium hover:underline truncate block">
                      {m.title}
                    </Link>
                    <div className="text-[11px] text-slate-500 truncate">
                      {m.client} · ✓ {(m.breakdown?.skills?.matched || []).join(", ") || "—"}
                      {m.status === "not_fit" && " · marked not a fit"}
                    </div>
                  </div>
                  <ScoreBadge score={m.score} />
                </div>
              ))}
            </div>
          )}
        </Card>
        {data.duplicates.length > 0 && (
          <Card title="Possible duplicates">
            {data.duplicates.map((d: any) => (
              <div key={d.pair_id} className="text-sm flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-500" />
                <Link className="hover:underline" to={`/candidates/${d.other_id}`}>
                  Record #{d.other_id}
                </Link>
                <span className="text-xs text-slate-500">matched on {d.matched_on.join(", ")}</span>
              </div>
            ))}
            <Link to="/candidates?tab=duplicates" className="text-xs text-brand-700 dark:text-brand-200 hover:underline">
              Review in merge queue →
            </Link>
          </Card>
        )}
      </div>
    </div>
  );
}

function Select({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: string[] }) {
  return (
    <select className="input" value={value || ""} onChange={(e) => onChange(e.target.value)}>
      <option value="">—</option>
      {options.map((o) => (
        <option key={o}>{o}</option>
      ))}
    </select>
  );
}

// ---------------------------------------------------------------------------
function CallGuide({ meta, onLog, staff }: any) {
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [mode, setMode] = useState<"cold" | "first">("cold");
  const list: string[] = mode === "cold" ? meta.cold_call_checkpoints : meta.first_conversation_topics;
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card
        className="lg:col-span-2"
        title={mode === "cold" ? "Cold call — 10 checkpoints" : "First conversation — 11 topics"}
        subtitle="This is your conversation. The guide just makes sure nothing gets missed."
        actions={
          <div className="flex gap-1">
            <Button size="sm" variant={mode === "cold" ? "primary" : "secondary"} onClick={() => { setMode("cold"); setChecked(new Set()); }}>
              Cold call
            </Button>
            <Button size="sm" variant={mode === "first" ? "primary" : "secondary"} onClick={() => { setMode("first"); setChecked(new Set()); }}>
              First conversation
            </Button>
          </div>
        }
      >
        <div className="mb-3 flex items-start gap-2 rounded-lg bg-amber-50 dark:bg-amber-500/10 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
          <Headphones className="h-4 w-4 shrink-0" /> Listen more than you talk. Ask one question at a time, and reflect back what you heard before moving on.
        </div>
        <ol className="space-y-1.5">
          {list.map((item, i) => (
            <li key={i}>
              <label className="flex items-start gap-2 rounded-md px-2 py-1.5 hover:bg-slate-50 dark:hover:bg-white/5 cursor-pointer">
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={checked.has(i)}
                  onChange={() => {
                    const n = new Set(checked);
                    n.has(i) ? n.delete(i) : n.add(i);
                    setChecked(n);
                  }}
                />
                <span className={cx("text-sm", checked.has(i) && "line-through text-slate-400")}>
                  <span className="tabular text-slate-400 mr-1">{i + 1}.</span>
                  {item}
                </span>
              </label>
            </li>
          ))}
        </ol>
        {staff && (
          <div className="mt-3">
            <Button variant="primary" icon={<Phone className="h-4 w-4" />} onClick={onLog}>
              Log call outcome ({checked.size}/{list.length} covered)
            </Button>
          </div>
        )}
      </Card>
      <div className="space-y-4">
        <Card title="W-2 vs C2C — approved talking points" subtitle="Use these words. Don't improvise on pay or tax.">
          <ul className="space-y-2 text-sm list-disc pl-4 text-slate-700 dark:text-slate-200">
            {meta.w2_c2c_talking_points.map((t: string, i: number) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
        </Card>
        <Card title="Hard rules">
          <ul className="space-y-1.5 text-sm">
            {[
              "Never promise a pay date or amount.",
              "Payroll questions → Delegate to Payroll.",
              "Visa / I-983 / immigration questions → Delegate to the authorized team.",
              "No pressure. The candidate decides in their own time.",
              "Nothing is final until the process is complete.",
            ].map((r) => (
              <li key={r} className="flex items-start gap-2">
                <ShieldCheck className="h-4 w-4 text-brand-600 shrink-0 mt-0.5" /> {r}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function CallModal({ open, onClose, candidate, meta, onDone, calllist }: any) {
  const toast = useToast();
  const [outcome, setOutcome] = useState("connected");
  const [notes, setNotes] = useState("");
  const [transcript, setTranscript] = useState("");
  const [fields, setFields] = useState<any>({});
  const [followDays, setFollowDays] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [flags, setFlags] = useState<any[]>([]);
  useEffect(() => {
    if (open) {
      setOutcome("connected");
      setNotes("");
      setTranscript("");
      setFields({});
      setFlags([]);
      setFollowDays("");
    }
  }, [open]);

  async function prefill() {
    try {
      const r = await post(`/api/candidates/${candidate.id}/summarize-call`, { transcript });
      const s = r.suggestions;
      const { outcome: o, ...rest } = s;
      if (rest.skills) rest.skills = rest.skills.join(", ");
      setFields({ ...fields, ...rest });
      if (o) setOutcome(o);
      if (!notes) setNotes(transcript.slice(0, 1000));
      toast("info", `Pre-filled ${Object.keys(rest).length} fields — review before saving`);
    } catch (e) {
      toast("error", errMsg(e));
    }
  }

  async function save() {
    setBusy(true);
    try {
      const r = await post(`/api/candidates/${candidate.id}/calls`, {
        outcome,
        notes,
        fields,
        follow_up_days: followDays ? Number(followDays) : null,
        checkpoints: [],
      });
      if (calllist) await post(`/api/call-list/${calllist}?status=called`).catch(() => {});
      if (r.compliance_flags?.length) {
        setFlags(r.compliance_flags);
        toast("warning", "Saved. Some notes mention payroll/immigration topics — make sure those are delegated.");
      } else {
        toast("success", "Call logged");
        onClose();
      }
      onDone();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const editable: [string, string][] = [
    ["current_project_status", "Current project status"],
    ["availability", "Availability"],
    ["preferred_type", "Preferred type"],
    ["work_arrangement", "Work arrangement"],
    ["location", "Location"],
    ["years_experience", "Years of experience"],
    ["skills", "Skills (comma-separated)"],
    ["expected_compensation", "Compensation expectation"],
    ["interview_status", "Interviewing elsewhere"],
    ["career_goals", "Career goals"],
  ];

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Log call — ${candidate.full_name}`}
      wide
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {flags.length ? "Close" : "Cancel"}
          </Button>
          {!flags.length && (
            <Button variant="primary" loading={busy} onClick={save}>
              Save call
            </Button>
          )}
        </>
      }
    >
      {flags.length > 0 && (
        <div className="mb-3">
          <ErrorBox error={`Notes mention: ${flags.map((f) => `"${f.match}" (${f.category})`).join(", ")}. Notes are saved and flagged for review — route these questions to the right team instead of answering them.`} />
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Outcome">
          <select className="input" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
            {["connected", "interested", "call_back", "not_interested", "no_answer", "voicemail", "wrong_number"].map((o) => (
              <option key={o} value={o}>
                {humanize(o)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Schedule follow-up in (days)" hint="Optional — stage cadence applies otherwise">
          <input className="input" type="number" min={0} value={followDays} onChange={(e) => setFollowDays(e.target.value)} />
        </Field>
      </div>
      <div className="mt-3">
        <Field label="Speech-to-text transcript or rough notes (optional)" hint="Paste a transcript and pre-fill the fields below. You review everything before saving.">
          <textarea className="input" rows={3} value={transcript} onChange={(e) => setTranscript(e.target.value)} placeholder="e.g. Based in Austin, TX, prefers W-2, remote, available in 2 weeks, 7 years of Python…" />
        </Field>
        <Button size="sm" className="mt-2" icon={<Sparkles className="h-3.5 w-3.5" />} disabled={!transcript.trim()} onClick={prefill}>
          Pre-fill from transcript
        </Button>
      </div>
      <div className="mt-3">
        <Field label="Call notes">
          <textarea className="input" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {editable.map(([k, label]) => (
          <Field key={k} label={label}>
            {k === "preferred_type" ? (
              <Select value={fields[k] ?? candidate[k] ?? ""} onChange={(v) => setFields({ ...fields, [k]: v })} options={TYPES} />
            ) : k === "work_arrangement" ? (
              <Select value={fields[k] ?? candidate[k] ?? ""} onChange={(v) => setFields({ ...fields, [k]: v })} options={ARRANGEMENTS} />
            ) : (
              <input
                className={cx("input", fields[k] !== undefined && "ring-2 ring-emerald-300/60")}
                value={fields[k] ?? (k === "skills" ? (candidate.skills || []).join(", ") : candidate[k] ?? "")}
                onChange={(e) => setFields({ ...fields, [k]: e.target.value })}
              />
            )}
          </Field>
        ))}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
function Qualification({ data, meta, staff, reload }: any) {
  const c = data.candidate;
  const toast = useToast();
  const [form, setForm] = useState<any>({});
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  useEffect(() => {
    const f: any = {};
    for (const [k] of meta.qualification_fields) f[k] = k === "skills" ? (c.skills || []).join(", ") : c[k] ?? "";
    setForm(f);
  }, [c.id, c.updated_at]);
  const required = new Set(meta.required_for_qualified);
  const missing = data.gates.missing_qualification_fields as string[];

  async function save() {
    setBusy(true);
    try {
      const r = await post(`/api/candidates/${c.id}/qualification`, { fields: form });
      toast(r.vendor_conflict?.conflict ? "warning" : "success", r.vendor_conflict?.conflict ? "Saved — possible vendor conflict found" : "Qualification saved");
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  async function decide(decision: string) {
    try {
      await post(`/api/candidates/${c.id}/decision`, { decision, reason: reason || (decision === "qualified" ? "Recruiter decision after qualification" : "Not a fit at this time") });
      toast("success", decision === "qualified" ? "Marked qualified" : "Closed as not qualified");
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2" title="12 qualification fields" subtitle="Known values are pre-filled. Required for Qualified are marked *.">
        <div className="grid gap-3 sm:grid-cols-2">
          {(meta.qualification_fields as [string, string][]).map(([k, label]) => (
            <Field key={k} label={`${label}${required.has(k) ? " *" : ""}`}>
              {k === "work_authorization" ? (
                <Select value={form[k]} onChange={(v) => setForm({ ...form, [k]: v })} options={workAuthOptions(form[k])} />
              ) : k === "preferred_type" ? (
                <Select value={form[k]} onChange={(v) => setForm({ ...form, [k]: v })} options={TYPES} />
              ) : k === "work_arrangement" ? (
                <Select value={form[k]} onChange={(v) => setForm({ ...form, [k]: v })} options={ARRANGEMENTS} />
              ) : k === "past_projects" || k === "career_goals" ? (
                <textarea className="input" rows={2} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
              ) : (
                <input className={cx("input", missing.includes(k) && "border-amber-400")} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} type={k === "years_experience" ? "number" : "text"} />
              )}
            </Field>
          ))}
        </div>
        {staff && (
          <Button className="mt-4" variant="primary" loading={busy} onClick={save}>
            Save qualification
          </Button>
        )}
      </Card>
      <div className="space-y-4">
        <Card title="Is this candidate qualified?" subtitle="Your call — the score is only a suggestion.">
          <div className="flex items-baseline gap-2">
            <span className="text-3xl font-semibold">{c.fit_score != null ? `${Math.round(c.fit_score)}%` : "—"}</span>
            <span className="text-xs text-slate-500">suggested fit (best open requirement)</span>
          </div>
          {c.vendor_conflict?.conflict && (
            <div className="mt-2 rounded-md bg-red-50 dark:bg-red-500/10 px-2 py-1.5 text-xs text-red-800 dark:text-red-200">
              {(c.vendor_conflict.details || []).map((d: string, i: number) => (
                <div key={i}>⚠ {d}</div>
              ))}
            </div>
          )}
          {missing.length > 0 && <div className="mt-2 text-xs text-amber-700 dark:text-amber-300">Missing: {missing.map(humanize).join(", ")}</div>}
          {c.qualification_decision && <div className="mt-2 text-xs text-slate-500">Current decision: {humanize(c.qualification_decision)}</div>}
          {staff && (
            <>
              <textarea className="input mt-3" rows={2} placeholder="Reason (kept in the audit log)" value={reason} onChange={(e) => setReason(e.target.value)} />
              <div className="flex gap-2 mt-2">
                <Button variant="success" icon={<Check className="h-4 w-4" />} disabled={missing.length > 0} onClick={() => decide("qualified")}>
                  Qualified
                </Button>
                <Button variant="secondary" icon={<XCircle className="h-4 w-4" />} onClick={() => decide("not_qualified")}>
                  Not qualified
                </Button>
              </div>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
function ProcessConsent({ data, meta, staff, reload }: any) {
  const c = data.candidate;
  const toast = useToast();
  const [items, setItems] = useState<Set<number>>(new Set());
  const [w2, setW2] = useState(!!c.w2_c2c_explained);
  const [notes, setNotes] = useState("");
  const prevAnswers = c.comfort_check?.answers || [];
  const [answers, setAnswers] = useState<{ answer: string; note: string }[]>(() => meta.comfort_check_questions.map((_: string, i: number) => ({ answer: prevAnswers[i]?.answer || "", note: prevAnswers[i]?.note || "" })));
  const canExplain = ["qualified", "process_explained"].includes(c.stage);
  const consent = data.consent[0];

  async function act(fn: () => Promise<any>, ok: string) {
    try {
      const r = await fn();
      toast("success", ok);
      reload();
      return r;
    } catch (e) {
      toast("error", errMsg(e));
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card title="1 · Explain the process" subtitle="Say it in your own words. The written summary is emailed automatically afterwards.">
        <ol className="space-y-1">
          {meta.company_process.map((p: string, i: number) => (
            <li key={i}>
              <label className="flex items-start gap-2 text-sm py-0.5 cursor-pointer">
                <input type="checkbox" checked={items.has(i)} onChange={() => { const n = new Set(items); n.has(i) ? n.delete(i) : n.add(i); setItems(n); }} className="mt-0.5" />
                {p}
              </label>
            </li>
          ))}
        </ol>
        <label className="flex items-center gap-2 text-sm mt-3">
          <input type="checkbox" checked={w2} onChange={(e) => setW2(e.target.checked)} /> Explained W-2 vs C2C using approved talking points
        </label>
        <textarea className="input mt-2" rows={2} placeholder="Notes (optional)" value={notes} onChange={(e) => setNotes(e.target.value)} />
        {c.process_explained_at && <div className="text-xs text-[#006300] dark:text-[#0ca30c] mt-2">✓ Explained {fmtDateTime(c.process_explained_at)}</div>}
        {staff && (
          <Button className="mt-3" variant="primary" disabled={!canExplain || items.size < meta.company_process.length || !w2} onClick={() => act(() => post(`/api/candidates/${c.id}/process-explained`, { w2_c2c_explained: w2, items_covered: [...items], notes }), "Process explained — summary email sent")}>
            Mark process explained
          </Button>
        )}
        {!canExplain && !c.process_explained_at && <div className="text-xs text-slate-500 mt-2">Available once the candidate is Qualified.</div>}
      </Card>

      <Card title="2 · Comfort check (5 questions)" subtitle="Required before any documents are requested. No pressure — 'no' is a fine answer.">
        <div className="space-y-3">
          {meta.comfort_check_questions.map((q: string, i: number) => (
            <div key={i}>
              <div className="text-sm">{q}</div>
              <div className="flex gap-2 mt-1">
                {["yes", "no"].map((a) => (
                  <button
                    key={a}
                    onClick={() => setAnswers(answers.map((x, j) => (j === i ? { ...x, answer: a } : x)))}
                    className={cx("rounded-md px-3 py-1 text-xs font-medium ring-1 ring-inset", answers[i].answer === a ? (a === "yes" ? "bg-emerald-600 text-white ring-emerald-600" : "bg-amber-500 text-white ring-amber-500") : "ring-slate-300 dark:ring-white/15")}
                  >
                    {a === "yes" ? "Yes" : "No"}
                  </button>
                ))}
                {answers[i].answer === "no" && <input className="input py-1 text-xs" placeholder="What's the concern?" value={answers[i].note} onChange={(e) => setAnswers(answers.map((x, j) => (j === i ? { ...x, note: e.target.value } : x)))} />}
              </div>
            </div>
          ))}
        </div>
        {c.comfort_check?.completed_at && <div className="text-xs text-[#006300] dark:text-[#0ca30c] mt-3">✓ Completed {fmtDateTime(c.comfort_check.completed_at)}</div>}
        {c.comfort_check?.recorded_at && !c.comfort_check?.completed_at && <div className="text-xs text-amber-700 dark:text-amber-300 mt-3">Concerns raised — a follow-up was scheduled.</div>}
        {staff && (
          <Button className="mt-3" variant="primary" disabled={answers.some((a) => !a.answer)} onClick={() => act(() => post(`/api/candidates/${c.id}/comfort-check`, { answers }), "Comfort check saved")}>
            Save comfort check
          </Button>
        )}
      </Card>

      <Card title="3 · Consent to proceed" subtitle="E-consent link, timestamped and stored. Sent automatically when the comfort check is complete.">
        {consent ? (
          <div className="space-y-1 text-sm">
            <div className="flex items-center gap-2">
              Status:{" "}
              <Badge tone={consent.status === "granted" ? "green" : consent.status === "pending" ? "amber" : "red"}>{humanize(consent.status)}</Badge>
            </div>
            <div className="text-xs text-slate-500">Requested {fmtDateTime(consent.requested_at)}</div>
            {consent.recorded_at && (
              <div className="text-xs text-slate-500">
                Recorded {fmtDateTime(consent.recorded_at)} · {consent.method} · IP {consent.ip || "—"}
              </div>
            )}
          </div>
        ) : (
          <Empty icon={<ShieldCheck className="h-8 w-8" />} title="No consent requested yet" />
        )}
        {staff && !consent && (
          <Button className="mt-3" disabled={!data.gates.comfort_check_complete} onClick={() => act(() => post(`/api/candidates/${c.id}/consent/request`), "Consent link sent")}>
            Send consent link
          </Button>
        )}
        <div className="mt-4 rounded-lg bg-slate-50 dark:bg-white/5 px-3 py-2 text-xs text-slate-600 dark:text-slate-300">
          <Lock className="inline h-3 w-3 mr-1" />
          Docs Requested and later stages stay locked until both the comfort check and consent are complete — manual overrides included.
        </div>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Onboarding and TA leads (and admins) get the full tab; Payroll only records its decision and never sees the PDF.
const OFFER_ROLES = ["onboarding", "ta_lead", "payroll", "admin"];
const OFFER_TONE: Record<string, string> = { uploaded: "blue", pending_approval: "blue", on_hold: "orange", approved: "green", rejected: "red", superseded: "gray", sent: "green" };
const ROLE_LABEL: Record<string, string> = { payroll: "Payroll" };
const OFFER_LABEL: Record<string, string> = { uploaded: "Ready to submit", pending_approval: "Waiting for approval", on_hold: "On hold", approved: "Approved", rejected: "Rejected", superseded: "Replaced", sent: "Sent to candidate" };

// The badge for a letter: Payroll's decision, then the candidate's answer once it has been sent.
function offerBadge(o: any): { label: string; tone: string } {
  if (o.status === "sent" && o.candidate_response === "accepted") return { label: "Accepted by candidate", tone: "green" };
  if (o.status === "sent" && o.candidate_response === "changes_requested") return { label: "Changes requested", tone: "orange" };
  if (o.status === "uploaded" && o.revision_of) return { label: "Ready to send", tone: "blue" };
  if (o.status === "approved" && o.approver_name) return { label: `Approved by ${o.approver_name}`, tone: "green" };
  return { label: OFFER_LABEL[o.status], tone: OFFER_TONE[o.status] };
}

// Payroll's decision at the top of the Offer letter tab: approved green, on hold orange, rejected red.
const DECISION_STYLE: Record<string, { label: string; cls: string; icon: ReactNode }> = {
  approved: { label: "Approved", cls: "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-400/30 dark:bg-emerald-500/10 dark:text-emerald-100", icon: <CheckCircle2 className="h-5 w-5 text-emerald-600 dark:text-emerald-300" /> },
  on_hold: { label: "On hold", cls: "border-orange-200 bg-orange-50 text-orange-900 dark:border-orange-400/30 dark:bg-orange-500/10 dark:text-orange-100", icon: <PauseCircle className="h-5 w-5 text-orange-600 dark:text-orange-300" /> },
  rejected: { label: "Rejected", cls: "border-red-200 bg-red-50 text-red-900 dark:border-red-400/30 dark:bg-red-500/10 dark:text-red-100", icon: <XCircle className="h-5 w-5 text-red-600 dark:text-red-300" /> },
};

function OfferDecisionBanner({ o }: { o: any }) {
  // A sent letter was approved first, so it shows as approved.
  const style = DECISION_STYLE[o?.status === "sent" ? "approved" : o?.status];
  if (!style) return null;
  return (
    <div className={cx("flex items-start gap-3 rounded-xl border px-4 py-3", style.cls)}>
      {style.icon}
      <div className="min-w-0">
        <div className="text-sm font-semibold">
          Offer letter {style.label.toLowerCase()}
          {o.approver_name && ` by ${o.approver_name}`}
          {o.decided_at && <span className="font-normal opacity-80"> · {relTime(o.decided_at)}</span>}
        </div>
        {o.decision_note && <div className="mt-0.5 text-sm whitespace-pre-wrap">{o.decision_note}</div>}
        {o.status === "sent" && o.sent_at && <div className="mt-0.5 text-xs opacity-80">Emailed to {o.sent_to} {relTime(o.sent_at)}</div>}
      </div>
    </div>
  );
}

function OfferLetter({ data, reload }: any) {
  const { user } = useAuth();
  if (user?.role === "payroll") return <PayrollOfferDecision data={data} reload={reload} />;
  return <OfferLetterFull data={data} reload={reload} />;
}

function PayrollOfferDecision({ data, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const c = data.candidate;
  const o = (data.offer_letters || []).find((x: any) => x.approver_id === user?.id && x.status !== "superseded");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"" | "reject" | "hold">("");
  const [reason, setReason] = useState("");
  const open = !!o && ["pending_approval", "on_hold"].includes(o.status);

  async function decide(decision: "approve" | "reject" | "hold") {
    setBusy(true);
    try {
      await post(`/api/candidates/${c.id}/offer-letters/${o.id}/decision`, { decision, note: decision === "approve" ? "" : reason });
      toast("success", decision === "approve" ? "Offer letter approved" : decision === "hold" ? "Offer letter put on hold" : "Offer letter rejected");
      setMode("");
      setReason("");
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Offer letter approval" subtitle="Onboarding has prepared an offer letter for this candidate. Approve it, reject it, or put it on hold.">
      {!o ? (
        <div className="text-sm text-slate-500">No offer letter is waiting for your decision.</div>
      ) : (
        <div className="space-y-3">
          <OfferDecisionBanner o={o} />
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex-1 min-w-[12rem] text-sm">
              <div className="font-medium">{c.full_name}</div>
              <div className="text-[11px] text-slate-500">
                Sent by {o.submitted_by_name || "—"} {o.submitted_at && relTime(o.submitted_at)}
                {o.decided_at && ` · ${OFFER_LABEL[o.status].toLowerCase()} ${relTime(o.decided_at)}`}
              </div>
            </div>
            <Badge tone={OFFER_TONE[o.status]}>{OFFER_LABEL[o.status]}</Badge>
          </div>
          {o.notes && <div className="text-xs text-slate-600 dark:text-slate-300 whitespace-pre-wrap">Notes from Onboarding: {o.notes}</div>}
          {o.decision_note && <div className="text-xs text-slate-600 dark:text-slate-300 whitespace-pre-wrap">Your note: {o.decision_note}</div>}
          {open && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 dark:border-white/10 dark:bg-white/5 p-3">
              <div className="text-sm font-medium mb-2">{o.status === "on_hold" ? "This offer letter is on hold — approve or reject it when ready" : "Your approval is needed"}</div>
              {!mode ? (
                <div className="flex flex-wrap gap-2">
                  <Button variant="success" icon={<Check className="h-4 w-4" />} loading={busy} onClick={() => decide("approve")}>
                    Approve
                  </Button>
                  {o.status !== "on_hold" && (
                    <Button variant="warning" icon={<PauseCircle className="h-4 w-4" />} onClick={() => setMode("hold")}>
                      Hold…
                    </Button>
                  )}
                  <Button variant="danger" icon={<XCircle className="h-4 w-4" />} onClick={() => setMode("reject")}>
                    Reject…
                  </Button>
                </div>
              ) : (
                <div className="space-y-2">
                  <textarea className="input" rows={2} placeholder={mode === "hold" ? "Why is it on hold? What are you waiting for?" : "What needs to change?"} value={reason} onChange={(e) => setReason(e.target.value)} />
                  <div className="flex gap-2">
                    <Button variant={mode === "reject" ? "danger" : "warning"} disabled={!reason.trim()} loading={busy} onClick={() => decide(mode)}>
                      {mode === "hold" ? "Put on hold" : "Reject offer letter"}
                    </Button>
                    <Button variant="ghost" onClick={() => setMode("")}>
                      Cancel
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function OfferLetterFull({ data, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const c = data.candidate;
  const letters: any[] = data.offer_letters || [];
  const approvers: any[] = (data.offer_approvers || []).filter((a: any) => a.id !== user?.id);
  const current = letters.find((o) => o.status !== "superseded");
  // History lists every version, newest first; the current one is marked Latest.
  const history = [...letters].sort((a, b) => String(b.uploaded_at || "").localeCompare(String(a.uploaded_at || "")));
  const canEdit = !!user && ["onboarding", "admin"].includes(user.role);
  const canOpen = !!user && ["onboarding", "ta_lead", "admin"].includes(user.role);
  // The candidate asked for changes to the letter they were sent; Onboarding sends a revision without Payroll.
  const changesAsked = current?.status === "sent" && current.candidate_response === "changes_requested";
  const revisedPending = !!current?.revision_of && current.status === "uploaded";

  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // remount the file input to clear it after upload
  const [notes, setNotes] = useState("");
  const [approverId, setApproverId] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function run(fn: () => Promise<any>, ok: string) {
    setBusy(true);
    try {
      await fn();
      toast("success", ok);
      reload();
      return true;
    } catch (e) {
      toast("error", errMsg(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function upload() {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("notes", notes);
    const ok = changesAsked ? "Revised offer letter uploaded — now send it to the candidate" : "Offer letter uploaded — now send it to Payroll for approval";
    if (await run(() => api(`/api/candidates/${c.id}/offer-letters`, { method: "POST", form }), ok)) {
      setFile(null);
      setFileKey((k: number) => k + 1);
      setNotes("");
    }
  }
  const [viewing, setViewing] = useState<{ o: any; url: string } | null>(null);
  async function fetchFile(o: any, asView: boolean): Promise<Blob> {
    const res = await fetch(`/api/candidates/${c.id}/offer-letters/${o.id}/download${asView ? "?view=true" : ""}`, { headers: { Authorization: `Bearer ${getToken()}` } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    return res.blob();
  }
  async function view(o: any) {
    try {
      setViewing({ o, url: URL.createObjectURL(await fetchFile(o, true)) });
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  function closeViewer() {
    if (viewing) URL.revokeObjectURL(viewing.url);
    setViewing(null);
  }
  async function download(o: any) {
    try {
      const url = URL.createObjectURL(await fetchFile(o, false));
      const a = document.createElement("a");
      a.href = url;
      a.download = o.filename || "offer_letter.pdf";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  const submit = () => run(() => post(`/api/candidates/${c.id}/offer-letters/${current.id}/submit`, { approver_id: Number(approverId) }), "Sent to Payroll for approval — the approver has been emailed");
  const send = () =>
    run(() => post(`/api/candidates/${c.id}/offer-letters/${current.id}/send`, { message }), `${revisedPending ? "Revised offer letter" : "Offer letter"} emailed to ${c.email}`).then((ok) => {
      if (ok) setMessage("");
    });

  const step = !current ? 1 : revisedPending ? 4 : current.status === "uploaded" ? 2 : ["pending_approval", "on_hold"].includes(current.status) ? 3 : current.status === "approved" ? 4 : current.status === "sent" ? 5 : 1;
  const steps = ["Upload offer letter", "Send to Payroll", "Payroll approves", "Send to candidate"];

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-4">
        <Card title="Offer letter" subtitle="Onboarding uploads the finished offer letter once and sends it to Payroll for approval, then emails the approved letter to the candidate.">
          <ol className="flex flex-wrap gap-x-6 gap-y-2 text-xs mb-4">
            {steps.map((label, i) => (
              <li key={label} className={cx("flex items-center gap-1.5", i + 1 < step ? "text-emerald-700 dark:text-emerald-300" : i + 1 === step ? "font-semibold text-brand-800 dark:text-brand-200" : "text-slate-400")}>
                {i + 1 < step ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
                {label}
              </li>
            ))}
          </ol>

          {current && (
            <div className="rounded-lg border border-slate-200 dark:border-white/10 p-3 mb-4">
              <div className="flex flex-wrap items-center gap-2">
                <FileText className="h-4 w-4 text-[var(--series-1)]" />
                <div className="flex-1 min-w-[12rem]">
                  <div className="text-sm font-medium">{current.filename}</div>
                  <div className="text-[11px] text-slate-500">
                    Uploaded {fmtDateTime(current.uploaded_at)} by {current.uploaded_by_name || "—"}
                  </div>
                </div>
                {current.revision_of ? <Badge tone="blue">Revised</Badge> : current.status === "sent" && current.approver_name && <Badge tone="green">Approved by {current.approver_name}</Badge>}
                <Badge tone={offerBadge(current).tone}>{offerBadge(current).label}</Badge>
                {canOpen && (
                  <>
                    <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(current)}>
                      View
                    </Button>
                    <Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />} onClick={() => download(current)}>
                      Download
                    </Button>
                  </>
                )}
              </div>
              {current.notes && <div className="text-xs text-slate-600 dark:text-slate-300 mt-2 whitespace-pre-wrap">Notes: {current.notes}</div>}
              {current.decision_note && (
                <div className={cx("text-xs mt-2 whitespace-pre-wrap", current.status === "rejected" ? "text-red-700 dark:text-red-300" : current.status === "on_hold" ? "text-amber-700 dark:text-amber-300" : "text-slate-600 dark:text-slate-300")}>
                  {current.status === "rejected" ? "Reason: " : current.status === "on_hold" ? "On hold: " : "Payroll note: "}
                  {current.decision_note}
                </div>
              )}
              {changesAsked && (
                <div className="mt-3 rounded-lg border border-orange-200 bg-orange-50 px-3 py-2 text-xs text-orange-900 dark:border-orange-400/30 dark:bg-orange-500/10 dark:text-orange-100">
                  <div className="font-semibold">
                    {c.full_name.split(" ")[0]} asked for changes · {fmtDateTime(current.responded_at)}
                  </div>
                  <div className="mt-0.5 whitespace-pre-wrap">“{current.candidate_note}”</div>
                </div>
              )}
            </div>
          )}

          {canEdit && current?.status === "uploaded" && !current.revision_of && (
            <div className="flex flex-wrap items-end gap-2 mb-4">
              <div className="flex-1 min-w-[14rem]">
                <Field label="Payroll approver">
                  <select className="input" value={approverId} onChange={(e) => setApproverId(e.target.value)}>
                    <option value="">Choose a Payroll team member…</option>
                    {approvers.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} ({ROLE_LABEL[a.role] || humanize(a.role)})
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
              <Button variant="primary" icon={<Send className="h-4 w-4" />} disabled={!approverId} loading={busy} onClick={submit}>
                Send for approval
              </Button>
            </div>
          )}

          {canEdit && current?.status === "approved" && (
            <div className="rounded-lg bg-emerald-50 dark:bg-emerald-500/10 p-3 mb-4 space-y-2">
              <div className="text-sm font-medium">Approved — ready to send to the candidate</div>
              {c.email_opt_out ? (
                <div className="text-xs text-red-700 dark:text-red-300">{c.full_name} has unsubscribed from emails. Share the offer letter another way.</div>
              ) : !c.email ? (
                <div className="text-xs text-red-700 dark:text-red-300">Add the candidate's email address to send the offer letter.</div>
              ) : (
                <>
                  <div className="text-xs text-slate-600 dark:text-slate-300">
                    The PDF will be emailed to <b>{c.email}</b> as an attachment.
                  </div>
                  <textarea className="input" rows={2} placeholder="Add a personal note to the email (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
                  <Button variant="primary" icon={<Send className="h-4 w-4" />} loading={busy} onClick={send}>
                    Send offer letter to candidate
                  </Button>
                </>
              )}
            </div>
          )}

          {canEdit && revisedPending && (
            <div className="rounded-lg bg-sky-50 dark:bg-sky-500/10 p-3 mb-4 space-y-2">
              <div className="text-sm font-medium">Revised letter — ready to send to the candidate</div>
              {c.email_opt_out ? (
                <div className="text-xs text-red-700 dark:text-red-300">{c.full_name} has unsubscribed from emails. Share the offer letter another way.</div>
              ) : !c.email ? (
                <div className="text-xs text-red-700 dark:text-red-300">Add the candidate's email address to send the offer letter.</div>
              ) : (
                <>
                  <div className="text-xs text-slate-600 dark:text-slate-300">
                    It goes straight to <b>{c.email}</b>. No Payroll approval is needed; admins and Payroll are notified once it's sent.
                  </div>
                  <textarea className="input" rows={2} placeholder="Add a personal note to the email (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
                  <Button variant="primary" icon={<Send className="h-4 w-4" />} loading={busy} onClick={send}>
                    Send revised letter to candidate
                  </Button>
                </>
              )}
            </div>
          )}

          {canEdit && (!current || current.status === "rejected" || changesAsked) && (
            <div className="space-y-2">
              <div className="text-sm font-medium">{changesAsked ? "Upload the revised offer letter" : current ? "Upload a corrected offer letter" : "Upload the offer letter"}</div>
              <input key={fileKey} type="file" accept="application/pdf,.pdf" className="block text-sm text-slate-600 dark:text-slate-300 file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-solid file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-50 dark:file:border-white/15 dark:file:bg-white/5 dark:file:text-slate-200" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <textarea className="input" rows={2} placeholder={changesAsked ? "Notes (optional): what changed in this version" : "Notes for Payroll (optional): rate, start date, client…"} value={notes} onChange={(e) => setNotes(e.target.value)} />
              <Button icon={<Upload className="h-4 w-4" />} disabled={!file} loading={busy} onClick={upload}>
                Upload PDF
              </Button>
              {!current && <div className="text-[11px] text-slate-500">The offer letter is uploaded once. A new version can only be uploaded if Payroll rejects it.</div>}
            </div>
          )}
          {!canEdit && !current && <div className="text-sm text-slate-500">No offer letter yet. Onboarding uploads it here.</div>}
        </Card>
      </div>

      <Card title="History">
        {history.length === 0 ? (
          <div className="text-sm text-slate-500">No offer letters yet.</div>
        ) : (
          <ul className="space-y-2">
            {history.map((o) => (
              <li key={o.id} className="text-xs">
                <div className="flex items-center gap-2">
                  <span className="flex-1 truncate">{o.filename}</span>
                  {o === current && <Badge tone="brand">Latest</Badge>}
                  <Badge tone={offerBadge(o).tone}>{offerBadge(o).label}</Badge>
                </div>
                <div className="flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="text-slate-500">{fmtDateTime(o.uploaded_at)}</div>
                    {(o.candidate_note || o.decision_note) && <div className="text-slate-500">“{o.candidate_note || o.decision_note}”</div>}
                  </div>
                  {canOpen && (
                    <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(o)}>
                      View
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {viewing && (
        <Modal
          open
          wide
          onClose={closeViewer}
          title={`Offer letter · ${viewing.o.filename}`}
          footer={
            <>
              <Button variant="ghost" onClick={closeViewer}>
                Close
              </Button>
              <Button icon={<Download className="h-4 w-4" />} onClick={() => download(viewing.o)}>
                Download
              </Button>
            </>
          }
        >
          <iframe title={viewing.o.filename} src={viewing.url} className="h-[70vh] w-full rounded-lg border border-slate-200 dark:border-white/10" />
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Form I-983: Onboarding (or Immigration) requests it, the candidate uploads it filled from the emailed link,
// Onboarding downloads it, uploads the signed form and emails it back. TA leads and admins can view.
// Three kinds: initial, 6- or 12-month evaluation, exit. A signed exit evaluation is approved by Payroll before it is
// sent; Payroll only records that decision here and never sees the PDF (like the offer letter).
const I983_ROLES = ["onboarding", "immigration", "ta_lead", "payroll", "admin"];
const I983_TONE: Record<string, string> = {
  requested: "blue",
  submitted: "orange",
  signed: "blue",
  pending_approval: "blue",
  on_hold: "orange",
  approved: "green",
  rejected: "red",
  completed: "green",
};
const I983_LABEL: Record<string, string> = {
  requested: "Waiting for candidate",
  submitted: "Filled form received",
  signed: "Signed, ready to send",
  pending_approval: "Waiting for Payroll",
  on_hold: "On hold",
  approved: "Approved, ready to send",
  rejected: "Rejected by Payroll",
  completed: "Signed form sent",
};
const I983_FILE_LABEL: Record<string, string> = { blank: "Blank form", filled: "Filled by candidate", signed: "Signed form" };
const I983_KINDS = [
  { key: "initial", label: "Initial I-983" },
  { key: "evaluation", label: "6 or 12 month evaluation" },
  { key: "exit", label: "Exit evaluation (needs Payroll approval)" },
];

// The badge for a form: where it is, then the candidate's answer once the signed form has been sent.
function i983Badge(f: any): { label: string; tone: string } {
  if (f.status === "completed" && f.candidate_response === "accepted") return { label: "Accepted by candidate", tone: "green" };
  if (f.status === "completed" && f.candidate_response === "changes_requested") return { label: "Changes requested", tone: "orange" };
  if (f.status === "signed" && f.revision_of) return { label: "Revised, ready to send", tone: "blue" };
  if (f.status === "signed" && f.needs_approval) return { label: "Signed, send to Payroll", tone: "blue" };
  if (f.status === "approved" && f.approver_name) return { label: `Approved by ${f.approver_name}`, tone: "green" };
  return { label: I983_LABEL[f.status], tone: I983_TONE[f.status] };
}

// What needs someone's attention: for Payroll, exit evaluations waiting on them; for Onboarding, the current form.
function i983Count(forms: any[], user: any): number {
  if (user?.role === "payroll") return forms.filter((f) => f.approver_id === user.id && ["pending_approval", "on_hold"].includes(f.status)).length;
  const f = forms[0];
  return f && (["submitted", "approved", "rejected"].includes(f.status) || (f.status === "completed" && f.candidate_response === "changes_requested")) ? 1 : 0;
}

function I983Tab({ data, reload }: any) {
  const { user } = useAuth();
  if (user?.role === "payroll") return <PayrollI983Decision data={data} reload={reload} />;
  return <I983Full data={data} reload={reload} />;
}

// Payroll's view: approve, reject or hold the exit evaluations assigned to them.
function PayrollI983Decision({ data, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const c = data.candidate;
  const f = (data.i983_forms || []).find((x: any) => x.approver_id === user?.id);
  const [mode, setMode] = useState<"hold" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  async function decide(decision: "approve" | "reject" | "hold") {
    setBusy(true);
    try {
      await post(`/api/candidates/${c.id}/i983/${f.id}/decision`, { decision, note: decision === "approve" ? "" : reason });
      toast("success", decision === "approve" ? "Exit evaluation approved" : decision === "hold" ? "Exit evaluation put on hold" : "Exit evaluation rejected");
      setMode(null);
      setReason("");
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  const open = f && ["pending_approval", "on_hold"].includes(f.status);
  return (
    <Card title="Exit evaluation approval" subtitle="Onboarding has signed the exit evaluation (Form I-983) for this candidate. Approve it before it is sent, reject it, or put it on hold.">
      {!f ? (
        <div className="text-sm text-slate-500">No exit evaluation is waiting for your decision.</div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex-1 min-w-[12rem] text-sm">
              Submitted by {f.approval_submitted_by_name || "Onboarding"} {f.approval_submitted_at && relTime(f.approval_submitted_at)}
            </div>
            <Badge tone={i983Badge(f).tone}>{i983Badge(f).label}</Badge>
          </div>
          {f.approval_notes && <div className="text-sm whitespace-pre-wrap rounded-lg bg-slate-50 dark:bg-white/5 p-3">{f.approval_notes}</div>}
          {f.decision_note && <div className="text-xs text-slate-600 dark:text-slate-300 whitespace-pre-wrap">Your note: {f.decision_note}</div>}
          {open && (
            <div className="rounded-lg border border-slate-200 dark:border-white/10 p-3 space-y-2">
              <div className="flex flex-wrap gap-2">
                <Button variant="success" icon={<CheckCircle2 className="h-4 w-4" />} loading={busy && !mode} onClick={() => decide("approve")}>
                  Approve
                </Button>
                {f.status !== "on_hold" && (
                  <Button variant="warning" icon={<PauseCircle className="h-4 w-4" />} onClick={() => setMode("hold")}>
                    Hold
                  </Button>
                )}
                <Button variant="danger" icon={<XCircle className="h-4 w-4" />} onClick={() => setMode("reject")}>
                  Reject
                </Button>
              </div>
              {mode && (
                <div className="space-y-2">
                  <textarea className="input" rows={2} placeholder={mode === "hold" ? "Why is it on hold?" : "Why is it rejected?"} value={reason} onChange={(e) => setReason(e.target.value)} />
                  <div className="flex justify-end gap-2">
                    <Button variant="ghost" onClick={() => setMode(null)}>
                      Cancel
                    </Button>
                    <Button variant={mode === "hold" ? "warning" : "danger"} disabled={!reason.trim()} loading={busy} onClick={() => decide(mode)}>
                      {mode === "hold" ? "Put on hold" : "Reject exit evaluation"}
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
const fileInputCls =
  "block text-sm text-slate-600 dark:text-slate-300 file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-solid file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-50 dark:file:border-white/15 dark:file:bg-white/5 dark:file:text-slate-200";

function I983Full({ data, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const c = data.candidate;
  const forms: any[] = data.i983_forms || [];
  const approvers: any[] = (data.offer_approvers || []).filter((a: any) => a.id !== user?.id);
  const current = forms[0];
  const history = forms; // every form, newest first; the current one is marked Latest
  const canEdit = !!user && ["onboarding", "immigration", "admin"].includes(user.role);
  // The candidate asked for changes to the signed form they were sent; Onboarding uploads a revised signed form.
  const changesAsked = current?.status === "completed" && current.candidate_response === "changes_requested";
  const canRequest = !current || (current.status === "completed" && !changesAsked);

  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // remount the file input to clear it after upload
  const [message, setMessage] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const [correction, setCorrection] = useState("");
  const [kind, setKind] = useState("initial");
  const [months, setMonths] = useState("");
  const [approverId, setApproverId] = useState("");
  const [approvalNotes, setApprovalNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [viewing, setViewing] = useState<{ f: any; kind: string; url: string } | null>(null);

  function clearFile() {
    setFile(null);
    setFileKey((k: number) => k + 1);
  }
  async function run(fn: () => Promise<any>, ok: string) {
    setBusy(true);
    try {
      await fn();
      toast("success", ok);
      reload();
      return true;
    } catch (e) {
      toast("error", errMsg(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function request() {
    const form = new FormData();
    if (file && kind === "initial") form.append("file", file);
    form.append("message", message);
    form.append("kind", kind);
    if (kind === "evaluation") form.append("eval_months", months);
    if (await run(() => api(`/api/candidates/${c.id}/i983`, { method: "POST", form }), `I-983 request emailed to ${c.email}`)) {
      clearFile();
      setMessage("");
      setKind("initial");
      setMonths("");
    }
  }
  async function uploadSigned() {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const ok = changesAsked
      ? "Revised signed form uploaded — now send it to the candidate"
      : current.needs_approval
        ? "Signed form uploaded — now send it to Payroll for approval"
        : "Signed form uploaded — now send it to the candidate";
    if (await run(() => api(`/api/candidates/${c.id}/i983/${current.id}/signed`, { method: "POST", form }), ok)) clearFile();
  }
  const resend = () => run(() => post(`/api/candidates/${c.id}/i983/${current.id}/resend`), `Link re-sent to ${c.email}`);
  const submitForApproval = () =>
    run(() => post(`/api/candidates/${c.id}/i983/${current.id}/submit`, { approver_id: Number(approverId), notes: approvalNotes }), "Sent to Payroll for approval — the approver has been emailed").then((ok) => {
      if (ok) setApprovalNotes("");
    });
  const sendBack = () =>
    run(() => post(`/api/candidates/${c.id}/i983/${current.id}/corrections`, { note: correction }), "Sent back to the candidate for corrections").then((ok) => {
      if (ok) {
        setCorrecting(false);
        setCorrection("");
      }
    });
  const sendSigned = () =>
    run(() => post(`/api/candidates/${c.id}/i983/${current.id}/send`, { message }), `${current.revision_of ? "Revised signed I-983" : "Signed I-983"} emailed to ${c.email}`).then((ok) => {
      if (ok) setMessage("");
    });
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(current.candidate_url);
      toast("success", "Candidate link copied");
    } catch {
      toast("error", "Couldn't copy the link");
    }
  }

  async function fetchFile(f: any, kind: string, asView: boolean): Promise<Blob> {
    const res = await fetch(`/api/candidates/${c.id}/i983/${f.id}/${kind}${asView ? "?view=true" : ""}`, { headers: { Authorization: `Bearer ${getToken()}` } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    return res.blob();
  }
  const fileName = (f: any, kind: string) => f[`${kind}_filename`] || `i983_${kind}.pdf`;
  async function view(f: any, kind: string) {
    try {
      setViewing({ f, kind, url: URL.createObjectURL(await fetchFile(f, kind, true)) });
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  function closeViewer() {
    if (viewing) URL.revokeObjectURL(viewing.url);
    setViewing(null);
  }
  async function download(f: any, kind: string) {
    try {
      const url = URL.createObjectURL(await fetchFile(f, kind, false));
      const a = document.createElement("a");
      a.href = url;
      a.download = fileName(f, kind);
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      toast("error", errMsg(e));
    }
  }

  const fileRow = (f: any, kind: string, sub: string) => (
    <div key={kind} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 dark:border-white/10 p-3">
      <FileText className="h-4 w-4 text-[var(--series-1)]" />
      <div className="flex-1 min-w-[12rem]">
        <div className="text-sm font-medium break-all">{fileName(f, kind)}</div>
        <div className="text-[11px] text-slate-500">
          {I983_FILE_LABEL[kind]} · {sub}
        </div>
      </div>
      <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(f, kind)}>
        View
      </Button>
      <Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />} onClick={() => download(f, kind)}>
        Download
      </Button>
    </div>
  );

  const emailBlocked = c.email_opt_out ? `${c.full_name} has unsubscribed from emails. Share the I-983 another way.` : !c.email ? "Add the candidate's email address to send the I-983." : null;
  // An exit evaluation has a Payroll approval step between signing and sending.
  const withApproval = !!current?.needs_approval;
  const stepOf: Record<string, number> = withApproval
    ? { requested: 2, submitted: 3, rejected: 3, signed: 4, pending_approval: 4, on_hold: 4, approved: 5, completed: 6 }
    : { requested: 2, submitted: 3, signed: 4, completed: 5 };
  const step = !current ? 1 : changesAsked ? 3 : stepOf[current.status] || 1;
  const steps = withApproval
    ? ["Request from candidate", "Candidate uploads filled form", "Upload signed form", "Payroll approves", "Send signed form"]
    : ["Request from candidate", "Candidate uploads filled form", "Upload signed form", "Send signed form"];
  const readyToSend = current && (withApproval ? current.status === "approved" : current.status === "signed");

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="lg:col-span-2 space-y-4">
        <Card title="I983 Form" subtitle="Email the candidate a link to upload their filled Form I-983. Download it, get it signed, then upload the signed form and email it back.">
          <ol className="flex flex-wrap gap-x-6 gap-y-2 text-xs mb-4">
            {steps.map((label, i) => (
              <li key={label} className={cx("flex items-center gap-1.5", i + 1 < step ? "text-emerald-700 dark:text-emerald-300" : i + 1 === step ? "font-semibold text-brand-800 dark:text-brand-200" : "text-slate-400")}>
                {i + 1 < step ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}
                {label}
              </li>
            ))}
          </ol>

          {current && (
            <div className="rounded-lg border border-slate-200 dark:border-white/10 p-3 mb-4 space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[var(--series-1)]" />
                <div className="flex-1 min-w-[12rem]">
                  <div className="text-sm font-medium">Form I-983 · {current.label}</div>
                  <div className="text-[11px] text-slate-500">
                    Requested {fmtDateTime(current.requested_at)} by {current.requested_by_name || "—"}
                    {current.sent_to && ` · ${current.sent_to}`}
                  </div>
                </div>
                {current.revision_of && <Badge tone="blue">Revised</Badge>}
                <Badge tone={i983Badge(current).tone}>{i983Badge(current).label}</Badge>
              </div>
              {current.correction_note && current.status === "requested" && (
                <div className="rounded-lg border border-orange-200 bg-orange-50 px-3 py-2 text-xs text-orange-900 dark:border-orange-400/30 dark:bg-orange-500/10 dark:text-orange-100">
                  <div className="font-semibold">Sent back for corrections</div>
                  <div className="mt-0.5 whitespace-pre-wrap">{current.correction_note}</div>
                </div>
              )}
              {current.has_blank && fileRow(current, "blank", "attached to the request")}
              {current.has_filled && fileRow(current, "filled", `uploaded ${fmtDateTime(current.submitted_at)}`)}
              {current.candidate_note && current.has_filled && (
                <div className="text-xs text-slate-600 dark:text-slate-300 whitespace-pre-wrap">
                  Note from {c.full_name.split(" ")[0]}: “{current.candidate_note}”
                </div>
              )}
              {current.has_signed && fileRow(current, "signed", `uploaded ${fmtDateTime(current.signed_at)} by ${current.signed_by_name || "—"}`)}
              {withApproval && current.approver_name && ["pending_approval", "on_hold", "approved", "rejected", "completed"].includes(current.status) && (
                <div
                  className={cx(
                    "text-xs whitespace-pre-wrap",
                    current.status === "rejected" ? "text-red-700 dark:text-red-300" : current.status === "on_hold" ? "text-amber-700 dark:text-amber-300" : "text-slate-600 dark:text-slate-300",
                  )}
                >
                  {current.status === "pending_approval"
                    ? `Sent to ${current.approver_name} (Payroll) for approval ${relTime(current.approval_submitted_at)}`
                    : `${current.status === "rejected" ? "Rejected" : current.status === "on_hold" ? "Put on hold" : "Approved"} by ${current.approver_name} ${relTime(current.decided_at)}`}
                  {current.decision_note && ` — ${current.decision_note}`}
                </div>
              )}
              {current.status === "completed" && (
                <div className="text-xs text-emerald-700 dark:text-emerald-300">
                  Signed form emailed to {current.sent_to} {relTime(current.completed_at)} by {current.completed_by_name || "—"}
                  {current.candidate_response === "accepted" && current.responded_at && ` · accepted ${relTime(current.responded_at)}`}
                </div>
              )}
              {changesAsked && (
                <div className="rounded-lg border border-orange-200 bg-orange-50 px-3 py-2 text-xs text-orange-900 dark:border-orange-400/30 dark:bg-orange-500/10 dark:text-orange-100">
                  <div className="font-semibold">
                    {c.full_name.split(" ")[0]} asked for changes · {fmtDateTime(current.responded_at)}
                  </div>
                  <div className="mt-0.5 whitespace-pre-wrap">“{current.response_note}”</div>
                </div>
              )}
            </div>
          )}

          {canEdit && current?.status === "requested" && (
            <div className="flex flex-wrap items-center gap-2 mb-4">
              <div className="text-sm text-slate-600 dark:text-slate-300 flex-1 min-w-[12rem]">Waiting for {c.full_name.split(" ")[0]} to upload the filled form.</div>
              {current.candidate_url && (
                <Button size="sm" icon={<ExternalLink className="h-3.5 w-3.5" />} onClick={copyLink}>
                  Copy link
                </Button>
              )}
              <Button size="sm" icon={<Mail className="h-3.5 w-3.5" />} loading={busy} disabled={!!emailBlocked} onClick={resend}>
                Resend email
              </Button>
            </div>
          )}

          {canEdit && current?.status === "submitted" && (
            <div className="space-y-3 mb-4">
              <div className="rounded-lg bg-sky-50 dark:bg-sky-500/10 p-3 space-y-2">
                <div className="text-sm font-medium">Download the filled form, get it signed, and upload the signed PDF</div>
                <input key={fileKey} type="file" accept="application/pdf,.pdf" className={fileInputCls} onChange={(e) => setFile(e.target.files?.[0] || null)} />
                <Button icon={<Upload className="h-4 w-4" />} disabled={!file} loading={busy} onClick={uploadSigned}>
                  Upload signed form
                </Button>
              </div>
              {!correcting ? (
                <Button size="sm" variant="ghost" icon={<XCircle className="h-3.5 w-3.5" />} disabled={!!emailBlocked} onClick={() => setCorrecting(true)}>
                  Send back for corrections
                </Button>
              ) : (
                <div className="rounded-lg border border-orange-200 bg-orange-50/50 p-3 space-y-2 dark:border-orange-400/30 dark:bg-orange-500/5">
                  <div className="text-sm font-medium">What needs to be corrected?</div>
                  <textarea className="input" rows={3} value={correction} onChange={(e) => setCorrection(e.target.value)} placeholder="For example: section 5 is missing your training end date" />
                  <div className="text-[11px] text-slate-500">The candidate gets an email with this note and a link to upload the corrected form.</div>
                  <div className="flex justify-end gap-2">
                    <Button variant="ghost" onClick={() => setCorrecting(false)}>
                      Cancel
                    </Button>
                    <Button variant="warning" icon={<Send className="h-4 w-4" />} disabled={!correction.trim()} loading={busy} onClick={sendBack}>
                      Send back
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}

          {canEdit && changesAsked && (
            <div className="rounded-lg bg-sky-50 dark:bg-sky-500/10 p-3 mb-4 space-y-2">
              <div className="text-sm font-medium">Upload the revised signed form</div>
              <div className="text-xs text-slate-600 dark:text-slate-300">It keeps the candidate's filled form. You can then send it straight to the candidate.</div>
              <input key={fileKey} type="file" accept="application/pdf,.pdf" className={fileInputCls} onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <Button icon={<Upload className="h-4 w-4" />} disabled={!file} loading={busy} onClick={uploadSigned}>
                Upload revised signed form
              </Button>
            </div>
          )}

          {canEdit && withApproval && current?.status === "signed" && (
            <div className="rounded-lg bg-sky-50 dark:bg-sky-500/10 p-3 mb-4 space-y-2">
              <div className="text-sm font-medium">Send the signed exit evaluation to Payroll for approval</div>
              <div className="text-xs text-slate-600 dark:text-slate-300">The approver is emailed a review link. Payroll decides from your notes and doesn't see the PDF.</div>
              <select className="input" value={approverId} onChange={(e) => setApproverId(e.target.value)}>
                <option value="">Choose a Payroll team member…</option>
                {approvers.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
              <textarea className="input" rows={2} placeholder="Notes for Payroll (optional): last working day, final pay…" value={approvalNotes} onChange={(e) => setApprovalNotes(e.target.value)} />
              <Button variant="primary" icon={<Send className="h-4 w-4" />} disabled={!approverId} loading={busy} onClick={submitForApproval}>
                Send for approval
              </Button>
            </div>
          )}

          {canEdit && withApproval && ["pending_approval", "on_hold"].includes(current?.status) && (
            <div className="text-sm text-slate-600 dark:text-slate-300 mb-4">
              {current.status === "on_hold" ? "Payroll has put this exit evaluation on hold." : `Waiting for ${current.approver_name || "Payroll"} to approve it.`} You can send it to the candidate once it's approved.
            </div>
          )}

          {canEdit && current?.status === "rejected" && (
            <div className="rounded-lg bg-red-50 dark:bg-red-500/10 p-3 mb-4 space-y-2">
              <div className="text-sm font-medium">Payroll rejected it — upload a corrected signed form</div>
              <input key={fileKey} type="file" accept="application/pdf,.pdf" className={fileInputCls} onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <Button icon={<Upload className="h-4 w-4" />} disabled={!file} loading={busy} onClick={uploadSigned}>
                Upload corrected signed form
              </Button>
            </div>
          )}

          {canEdit && readyToSend && (
            <div className="space-y-3 mb-4">
              <div className="rounded-lg bg-emerald-50 dark:bg-emerald-500/10 p-3 space-y-2">
                <div className="text-sm font-medium">{current.revision_of ? "Revised form — ready to send to the candidate" : "Signed — ready to send to the candidate"}</div>
                {emailBlocked ? (
                  <div className="text-xs text-red-700 dark:text-red-300">{emailBlocked}</div>
                ) : (
                  <>
                    <div className="text-xs text-slate-600 dark:text-slate-300">
                      The signed PDF will be emailed to <b>{c.email}</b> as an attachment.
                    </div>
                    <textarea className="input" rows={2} placeholder="Add a personal note to the email (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
                    <Button variant="primary" icon={<Send className="h-4 w-4" />} loading={busy} onClick={sendSigned}>
                      {current.revision_of ? "Send revised form to candidate" : "Send signed form to candidate"}
                    </Button>
                  </>
                )}
              </div>
            </div>
          )}

          {/* Until it goes to Payroll or the candidate, the signed form can be swapped. */}
          {canEdit && current?.status === "signed" && (
            <div className="space-y-2 mb-4">
              <div className="text-xs text-slate-500">Uploaded the wrong file? Replace the signed form:</div>
              <input key={fileKey} type="file" accept="application/pdf,.pdf" className={fileInputCls} onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <Button size="sm" icon={<Upload className="h-3.5 w-3.5" />} disabled={!file} loading={busy} onClick={uploadSigned}>
                Replace signed form
              </Button>
            </div>
          )}

          {canEdit && canRequest && (
            <div className="space-y-2">
              <div className="text-sm font-medium">{current ? "Request a new I-983" : "Request the I-983 from the candidate"}</div>
              {emailBlocked ? (
                <div className="text-xs text-red-700 dark:text-red-300">{emailBlocked}</div>
              ) : (
                <>
                  <div className="text-xs text-slate-600 dark:text-slate-300">
                    {c.full_name.split(" ")[0]} gets an email at <b>{c.email}</b> with a secure link to upload the filled form.
                    {kind === "initial" ? " Attach the blank I-983; it goes with the email." : " No blank form is sent; the candidate fills in their part on their own I-983."}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <div className="flex-1 min-w-[14rem]">
                      <Field label="Type">
                        <select className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
                          {I983_KINDS.map((k) => (
                            <option key={k.key} value={k.key}>
                              {k.label}
                            </option>
                          ))}
                        </select>
                      </Field>
                    </div>
                    {kind === "evaluation" && (
                      <div className="w-44">
                        <Field label="Evaluation">
                          <select className="input" value={months} onChange={(e) => setMonths(e.target.value)}>
                            <option value="">Choose…</option>
                            <option value="6">6 months</option>
                            <option value="12">12 months</option>
                          </select>
                        </Field>
                      </div>
                    )}
                  </div>
                  {kind === "exit" && <div className="text-[11px] text-slate-500">Once signed, an exit evaluation goes to Payroll for approval before it can be sent to the candidate.</div>}
                  {kind === "initial" && (
                    <Field label="Blank I-983 (PDF)">
                      <input key={fileKey} type="file" accept="application/pdf,.pdf" className={fileInputCls} onChange={(e) => setFile(e.target.files?.[0] || null)} />
                    </Field>
                  )}
                  <textarea className="input" rows={2} placeholder="Add a note to the email (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
                  <Button variant="primary" icon={<Send className="h-4 w-4" />} loading={busy} disabled={(kind === "evaluation" && !months) || (kind === "initial" && !file)} onClick={request}>
                    Email I-983 request
                  </Button>
                </>
              )}
            </div>
          )}
          {!canEdit && !current && <div className="text-sm text-slate-500">No I-983 yet. Onboarding requests it here.</div>}
        </Card>
      </div>

      <Card title="History">
        {history.length === 0 ? (
          <div className="text-sm text-slate-500">No I-983 forms yet.</div>
        ) : (
          <ul className="space-y-2">
            {history.map((f) => (
              <li key={f.id} className="text-xs">
                <div className="flex items-center gap-2">
                  <span className="flex-1 truncate">
                    {f.label} · {f.revision_of ? "revision" : "requested"} {fmtDate(f.revision_of ? f.signed_at : f.requested_at)}
                  </span>
                  {f === current && <Badge tone="brand">Latest</Badge>}
                  <Badge tone={i983Badge(f).tone}>{i983Badge(f).label}</Badge>
                </div>
                {f.response_note && <div className="text-slate-500">“{f.response_note}”</div>}
                <div className="flex flex-wrap justify-end gap-1">
                  {f.has_filled && (
                    <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(f, "filled")}>
                      Filled
                    </Button>
                  )}
                  {f.has_signed && (
                    <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(f, "signed")}>
                      Signed
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {viewing && (
        <Modal
          open
          wide
          onClose={closeViewer}
          title={`I-983 · ${I983_FILE_LABEL[viewing.kind]} · ${fileName(viewing.f, viewing.kind)}`}
          footer={
            <>
              <Button variant="ghost" onClick={closeViewer}>
                Close
              </Button>
              <Button icon={<Download className="h-4 w-4" />} onClick={() => download(viewing.f, viewing.kind)}>
                Download
              </Button>
            </>
          }
        >
          <iframe title={fileName(viewing.f, viewing.kind)} src={viewing.url} className="h-[70vh] w-full rounded-lg border border-slate-200 dark:border-white/10" />
        </Modal>
      )}
    </div>
  );
}

/** A checklist item's typed answers (DSO contact, address, passport dates, job duties, …). */
function FieldValues({ fields, values }: { fields: { key: string; label: string; kind: string; format?: string }[]; values: Record<string, string> }) {
  const shown = fields.filter((f) => values[f.key]);
  if (!shown.length) return null;
  return (
    <dl className="mt-1.5 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
      {shown.map((f) => (
        <Fragment key={f.key}>
          <dt className="text-slate-500">{f.label}</dt>
          <dd className="text-slate-800 dark:text-slate-100 break-words">
            {f.kind === "textarea" ? (
              <ol className="list-decimal pl-4 space-y-0.5">
                {values[f.key]
                  .split("\n")
                  .map((l) => l.replace(/^\s*(?:[-*•]|\d+[.)])\s*/, "").trim())
                  .filter(Boolean)
                  .map((l, n) => (
                    <li key={n}>{l}</li>
                  ))}
              </ol>
            ) : f.kind === "date" ? (
              fmtDate(`${values[f.key]}T12:00:00`, { month: "short", day: "numeric", year: "numeric" })
            ) : f.format === "us_phone" ? (
              formatContactNumber(values[f.key])
            ) : (
              values[f.key]
            )}
          </dd>
        </Fragment>
      ))}
    </dl>
  );
}

const CHECKLIST_ONLY_ROLES = ["recruiter", "payroll"];
const SSN_REVEAL_ROLES = ["onboarding", "admin"];

// The checklist shows the SSN masked; Onboarding can fetch the full number (each reveal is audit-logged).
function RevealSsn({ cid }: { cid: number }) {
  const [ssn, setSsn] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  async function reveal() {
    setBusy(true);
    try {
      setSsn((await api<{ ssn: string }>(`/api/candidates/${cid}/ssn`)).ssn);
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt-1 flex items-center gap-2 text-xs">
      {ssn ? (
        <>
          <span className="text-slate-500">Full SSN</span>
          <span className="font-mono text-slate-800 dark:text-slate-100">{ssn}</span>
          <button className="text-brand-700 hover:underline dark:text-brand-300" onClick={() => setSsn(null)}>
            Hide
          </button>
        </>
      ) : (
        <button className="text-brand-700 hover:underline disabled:opacity-50 dark:text-brand-300" disabled={busy} onClick={reveal}>
          {busy ? "Revealing…" : "Reveal SSN"}
        </button>
      )}
    </div>
  );
}

function Documents({ data, reload }: any) {
  const { user } = useAuth();
  const toast = useToast();
  const c = data.candidate;
  const d = data.documents;
  const { data: preview } = useApi<any>(!d.request ? `/api/candidates/${c.id}/documents/checklist-preview` : null, [c.id]);
  // Onboarding, TA leads and admins view, download and verify documents; recruiters only see the checklist.
  const canVerify = !!user && ["onboarding", "ta_lead", "admin"].includes(user.role);
  const canOpen = canVerify;
  const canRevealSsn = !!user && SSN_REVEAL_ROLES.includes(user.role);
  const [viewing, setViewing] = useState<{ item: any; url: string; type: string } | null>(null);
  const [rejecting, setRejecting] = useState<any>(null);
  const [rejectNote, setRejectNote] = useState("");
  const [missingOpen, setMissingOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => setRejectNote(""), [rejecting]);

  async function fetchFile(item: any, asView: boolean): Promise<Blob> {
    const res = await fetch(`/api/candidates/${c.id}/documents/${item.id}/download${asView ? "?view=true" : ""}`, { headers: { Authorization: `Bearer ${getToken()}` } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    return res.blob();
  }
  async function view(item: any) {
    try {
      const blob = await fetchFile(item, true);
      setViewing({ item, url: URL.createObjectURL(blob), type: blob.type || item.content_type || "" });
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  function closeViewer() {
    if (viewing) URL.revokeObjectURL(viewing.url);
    setViewing(null);
  }
  async function download(item: any) {
    try {
      const url = URL.createObjectURL(await fetchFile(item, false));
      const a = document.createElement("a");
      a.href = url;
      a.download = item.filename || "document";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  async function verify(item: any) {
    try {
      await post(`/api/candidates/${c.id}/documents/${item.id}/verify`, { approve: true, note: "" });
      toast("success", "Verified");
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  async function reject() {
    setBusy(true);
    try {
      await post(`/api/candidates/${c.id}/documents/${rejecting.id}/verify`, { approve: false, note: rejectNote.trim() });
      toast("success", "Rejected — the candidate will see the note in the portal");
      setRejecting(null);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  async function emailMissing() {
    setBusy(true);
    try {
      const r = await post<{ sent_to: string; items: string[] }>(`/api/candidates/${c.id}/documents/email-missing`);
      toast("success", `Emailed ${r.sent_to} about ${r.items.length} missing item${r.items.length === 1 ? "" : "s"}`);
      setMissingOpen(false);
      reload();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const statusIcon = (s: string) =>
    s === "verified" ? <CheckCircle2 className="h-4 w-4 text-[#0ca30c]" /> : s === "uploaded" ? <FileText className="h-4 w-4 text-[var(--series-1)]" /> : s === "rejected" ? <XCircle className="h-4 w-4 text-[#d03b3b]" /> : <Circle className="h-4 w-4 text-slate-300" />;

  if (!d.request)
    return (
      <Card title="Documents" subtitle="Requested automatically once the process is explained, the comfort check is done and consent is recorded.">
        {preview?.items?.length ? (
          <>
            <div className="text-sm mb-2">Every candidate gets this checklist:</div>
            <ul className="text-sm list-disc pl-5 space-y-0.5">
              {preview.items.map((i: any) => (
                <li key={i.doc_type}>{i.label}</li>
              ))}
            </ul>
          </>
        ) : (
          <div className="text-sm text-slate-500">{preview?.error || "No checklist yet."}</div>
        )}
        <div className="mt-3 flex items-center gap-2">
          <Button
            disabled={!data.gates.consent_granted || !data.gates.comfort_check_complete}
            onClick={() =>
              post(`/api/candidates/${c.id}/documents/request`)
                .then(() => {
                  toast("success", "Checklist and secure portal link sent");
                  reload();
                })
                .catch((e) => toast("error", errMsg(e)))
            }
          >
            Request documents now
          </Button>
          <span className="text-xs text-slate-500">Rule-based only — no free-form requests.</span>
        </div>
      </Card>
    );

  const req = d.request;
  // Recruiters and Payroll only see the checklist (no secure portal or candidate folder).
  const isRecruiter = !!user && CHECKLIST_ONLY_ROLES.includes(user.role);
  const missing = d.items.filter((i: any) => i.required && ["missing", "rejected"].includes(i.status));
  return (
    <div className={cx("grid gap-4", !isRecruiter && "lg:grid-cols-3")}>
      <Card
        className={isRecruiter ? undefined : "lg:col-span-2"}
        title="Document checklist"
        subtitle={`Requested ${fmtDate(req.created_at)} · ${req.reminders_sent} reminder(s) sent${req.escalated ? " · escalated" : ""}`}
        actions={
          <div className="flex items-center gap-2">
            {canVerify && missing.length > 0 && (
              <Button size="sm" icon={<Mail className="h-3.5 w-3.5" />} onClick={() => setMissingOpen(true)}>
                Email missing documents ({missing.length})
              </Button>
            )}
            <Badge tone={req.status === "verified" ? "green" : req.status === "complete" ? "blue" : "amber"}>{humanize(req.status)}</Badge>
          </div>
        }
      >
        <div className="divide-y divide-slate-100 dark:divide-white/5">
          {d.items.map((i: any) => (
            <div key={i.id} className="flex flex-wrap items-center gap-2 py-2.5">
              {statusIcon(i.status)}
              <div className="flex-1 min-w-[12rem]">
                <div className="text-sm">{i.label}</div>
                <div className="text-[11px] text-slate-500">
                  {i.status === "uploaded" && !i.file_types?.length ? "Submitted" : humanize(i.status)}
                  {i.file_types?.length > 0 && ` · ${i.file_types.join(" or ")}`}
                  {i.filename && ` · ${i.filename}`}
                  {i.expiry_date && ` · expires ${fmtDate(`${i.expiry_date}T12:00:00`, { month: "short", day: "numeric", year: "numeric" })}`}
                  {i.handled_by === "immigration" && " · coordinated by authorized team"}
                </div>
                {i.validation?.warnings?.length > 0 && <div className="text-[11px] text-amber-700 dark:text-amber-300">{i.validation.warnings.join("; ")}</div>}
                {i.validation?.errors?.length > 0 && i.status === "rejected" && <div className="text-[11px] text-red-700 dark:text-red-300">{i.validation.errors.join("; ")}</div>}
                {i.review_note && <div className="text-[11px] text-red-700 dark:text-red-300">Review note: {i.review_note}</div>}
                {i.field_values && <FieldValues fields={i.fields || []} values={i.field_values} />}
                {i.doc_type === "ssn" && i.field_values?.ssn && canRevealSsn && <RevealSsn cid={data.candidate.id} />}
              </div>
              {i.filename && canOpen && (
                <>
                  <Button size="sm" variant="ghost" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => view(i)}>
                    View
                  </Button>
                  <Button size="sm" variant="ghost" icon={<Download className="h-3.5 w-3.5" />} onClick={() => download(i)}>
                    Download
                  </Button>
                </>
              )}
              {canVerify && ["uploaded", "rejected", "verified"].includes(i.status) && i.uploaded_at && (
                <>
                  {i.status !== "verified" && (
                    <Button size="sm" variant="success" onClick={() => verify(i)}>
                      Verify
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => setRejecting(i)}>
                    Reject
                  </Button>
                </>
              )}
            </div>
          ))}
        </div>
      </Card>
      {!isRecruiter && (
        <div className="space-y-4">
          {d.portal_url && (
            <Card title="Secure portal">
              <div className="text-xs text-slate-500 mb-1">Personal link sent to the candidate (expires {fmtDate(req.expires_at)}):</div>
              <a href={d.portal_url} target="_blank" rel="noreferrer" className="text-xs break-all text-brand-700 dark:text-brand-200 hover:underline">
                {d.portal_url}
              </a>
              <div className="mt-3 text-xs text-slate-500">Uploads are checked automatically (type, size, expiry). Content is verified by Onboarding / HR.</div>
            </Card>
          )}
          {d.folder && (
            <Card title="Candidate folder">
              <div className="text-xs font-mono break-all">{d.folder.path}/</div>
              <ul className="mt-2 text-xs font-mono text-slate-600 dark:text-slate-300 space-y-0.5">
                {d.folder.subfolders.map((s: string) => (
                  <li key={s}>└ {s}</li>
                ))}
              </ul>
              <div className="mt-2 text-[11px] text-slate-500">Access: {d.folder.acl.join(", ")}</div>
            </Card>
          )}
        </div>
      )}

      {viewing && (
        <Modal
          open
          wide
          onClose={closeViewer}
          title={`${viewing.item.label} · ${viewing.item.filename}`}
          footer={
            <>
              <Button variant="ghost" onClick={closeViewer}>
                Close
              </Button>
              <Button icon={<Download className="h-4 w-4" />} onClick={() => download(viewing.item)}>
                Download
              </Button>
              {canVerify && viewing.item.status !== "verified" && (
                <Button
                  variant="success"
                  onClick={() => {
                    verify(viewing.item);
                    closeViewer();
                  }}
                >
                  Verify
                </Button>
              )}
            </>
          }
        >
          {viewing.type === "application/pdf" ? (
            <iframe title={viewing.item.label} src={viewing.url} className="h-[70vh] w-full rounded-lg border border-slate-200 dark:border-white/10" />
          ) : viewing.type.startsWith("image/") ? (
            <img src={viewing.url} alt={viewing.item.label} className="mx-auto max-h-[70vh] rounded-lg" />
          ) : (
            <div className="text-sm text-slate-500">This file type can't be previewed here. Use Download to open it.</div>
          )}
        </Modal>
      )}

      <Modal
        open={!!rejecting}
        onClose={() => setRejecting(null)}
        title={`Reject · ${rejecting?.label || ""}`}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRejecting(null)}>
              Cancel
            </Button>
            <Button variant="primary" loading={busy} disabled={!rejectNote.trim()} onClick={reject}>
              Reject
            </Button>
          </>
        }
      >
        <Field label="Reason" hint="Shown to the candidate in the portal">
          <textarea className="input" rows={3} value={rejectNote} onChange={(e) => setRejectNote(e.target.value)} placeholder="e.g. The back of the card is missing" />
        </Field>
      </Modal>

      <Modal
        open={missingOpen}
        onClose={() => setMissingOpen(false)}
        title="Email missing documents"
        footer={
          <>
            <Button variant="ghost" onClick={() => setMissingOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" loading={busy} icon={<Send className="h-4 w-4" />} disabled={!c.email} onClick={emailMissing}>
              Send email
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-sm">
          <p>
            {c.email ? (
              <>
                {c.full_name} will get an email at <span className="font-medium">{c.email}</span> listing these items, with their secure link to upload them:
              </>
            ) : (
              "This candidate has no email address."
            )}
          </p>
          <ul className="list-disc pl-5 space-y-0.5">
            {missing.map((i: any) => (
              <li key={i.id}>
                {i.label}
                {i.status === "rejected" && <span className="text-xs text-red-700 dark:text-red-300"> · needs another upload</span>}
              </li>
            ))}
          </ul>
          <p className="text-xs text-slate-500">If the link has expired (or expires within 2 days), a fresh expiry is set before sending.</p>
        </div>
      </Modal>
    </div>
  );
}

// ---------------------------------------------------------------------------
function Outreach({ data, reload }: any) {
  const active = data.drafts.filter((d: any) => ["pending_approval", "blocked", "manual_send"].includes(d.status) && (!d.sequence_id || d.step === 1));
  const history = data.drafts.filter((d: any) => !active.includes(d));
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2" title="Drafts awaiting approval">
        {active.length === 0 ? <Empty icon={<MessageSquare className="h-8 w-8" />} title="No drafts waiting">Use "Draft message" above.</Empty> : <div className="space-y-3">{active.map((d: any) => <DraftCard key={d.id} draft={d} onChange={reload} showCandidate={false} candidateId={data.candidate.id} />)}</div>}
      </Card>
      <div className="space-y-4">
        <Card title="Email sequences" subtitle="Sends on schedule, stops on reply, capped, unsubscribe included.">
          {data.sequences.length === 0 ? (
            <Empty title="No sequences" />
          ) : (
            data.sequences.map((s: any) => (
              <div key={s.id} className="flex items-center gap-2 py-1.5 text-sm">
                <Badge tone={s.status === "active" ? "green" : s.status === "stopped" ? "gray" : "blue"}>{humanize(s.status)}</Badge>
                <span>Step {s.current_step}/3</span>
                {s.next_send_at && <span className="text-xs text-slate-500">next {relTime(s.next_send_at)}</span>}
                {s.stop_reason && <span className="text-xs text-slate-500">({humanize(s.stop_reason)})</span>}
              </div>
            ))
          )}
        </Card>
        <Card title="History">
          {history.length === 0 ? (
            <Empty title="Nothing yet" />
          ) : (
            <div className="space-y-1.5">
              {history.map((d: any) => (
                <div key={d.id} className="flex items-center gap-2 text-xs">
                  <Badge tone={d.status === "sent" ? "green" : "gray"}>{humanize(d.status)}</Badge>
                  <span className="truncate">{d.subject || humanize(d.kind)}</span>
                  <span className="ml-auto text-slate-400 shrink-0">{relTime(d.sent_at || d.created_at)}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function Timeline({ items }: { items: any[] }) {
  const icon: Record<string, JSX.Element> = {
    call: <Phone className="h-3.5 w-3.5" />,
    email_out: <Send className="h-3.5 w-3.5" />,
    email_in: <Mail className="h-3.5 w-3.5" />,
    linkedin_connection: <Linkedin className="h-3.5 w-3.5" />,
    linkedin_message: <Linkedin className="h-3.5 w-3.5" />,
    stage_change: <ArrowRightLeft className="h-3.5 w-3.5" />,
    document: <FileText className="h-3.5 w-3.5" />,
    consent: <ShieldCheck className="h-3.5 w-3.5" />,
    ticket: <TicketCheck className="h-3.5 w-3.5" />,
    note: <MessageSquare className="h-3.5 w-3.5" />,
  };
  const [filter, setFilter] = useState("all");
  const shown = useMemo(() => (filter === "all" ? items : items.filter((i) => (filter === "meaningful" ? i.meaningful : i.type.startsWith(filter)))), [items, filter]);
  return (
    <Card
      title="Timeline"
      subtitle="Every meaningful interaction is logged automatically."
      actions={
        <select className="input w-40 py-1 text-xs" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">All activity</option>
          <option value="meaningful">Meaningful only</option>
          <option value="call">Calls</option>
          <option value="email">Emails</option>
          <option value="linkedin">LinkedIn</option>
          <option value="stage">Stage changes</option>
          <option value="note">Notes</option>
        </select>
      }
    >
      {shown.length === 0 ? (
        <Empty title="No activity" />
      ) : (
        <ol className="relative border-l border-slate-200 dark:border-white/10 ml-2">
          {shown.map((i) => (
            <li key={i.id} className="ml-4 pb-4">
              <span className="absolute -left-[11px] flex h-5 w-5 items-center justify-center rounded-full bg-white dark:bg-[#1a1a19] ring-1 ring-slate-200 dark:ring-white/15 text-slate-500">{icon[i.type] || <Circle className="h-3 w-3" />}</span>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{i.subject || humanize(i.type)}</span>
                {i.outcome && <Badge>{humanize(i.outcome)}</Badge>}
                {i.meaningful && <Badge tone="green">Meaningful</Badge>}
                {i.meta?.auto && <Badge tone="gray">Automated</Badge>}
              </div>
              {i.body && <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5 whitespace-pre-wrap line-clamp-4">{i.body}</p>}
              <div className="text-[11px] text-slate-400 mt-0.5">
                {fmtDateTime(i.occurred_at)}
                {i.user_name && ` · ${i.user_name}`}
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function Tickets({ items }: { items: any[] }) {
  return (
    <Card title="Delegated tickets">
      {items.length === 0 ? (
        <Empty icon={<TicketCheck className="h-8 w-8" />} title="No tickets" />
      ) : (
        <div className="divide-y divide-slate-100 dark:divide-white/5">
          {items.map((t) => (
            <div key={t.id} className="py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="brand">{TEAM_LABELS[t.team]}</Badge>
                <span className="text-sm font-medium">{t.subject}</span>
                <Badge tone={t.status === "resolved" ? "green" : t.breached ? "red" : "amber"}>{t.breached && t.status !== "resolved" ? "SLA breached" : humanize(t.status)}</Badge>
                {t.candidate_acknowledged && <Badge tone="gray">Candidate acknowledged</Badge>}
              </div>
              {t.description && <p className="text-xs text-slate-600 dark:text-slate-300 mt-1">{t.description}</p>}
              {t.resolution && <p className="text-xs text-[#006300] dark:text-[#0ca30c] mt-1">Resolution: {t.resolution}</p>}
              <div className="text-[11px] text-slate-400 mt-0.5">Created {fmtDateTime(t.created_at)} · due {fmtDateTime(t.due_at)}</div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------------------
function StageModal({ open, onClose, candidate, onDone }: any) {
  const toast = useToast();
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setTo("");
    setReason("");
    setErr(null);
  }, [open]);
  async function save() {
    setBusy(true);
    setErr(null);
    try {
      await post(`/api/candidates/${candidate.id}/stage`, { to, reason });
      toast("success", `Moved to ${STAGE_LABELS[to]}`);
      onDone();
      onClose();
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Move stage (manual override)"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} disabled={!to || reason.trim().length < 3} onClick={save}>
            Move
          </Button>
        </>
      }
    >
      <ErrorBox error={err} />
      <div className="space-y-3 mt-2">
        <Field label="New stage">
          <select className="input" value={to} onChange={(e) => setTo(e.target.value)}>
            <option value="">Choose…</option>
            {[...STAGE_ORDER, ...OUTCOMES].filter((s) => s !== candidate.stage).map((s) => (
              <option key={s} value={s}>
                {STAGE_LABELS[s]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Reason (required, audit-logged)">
          <textarea className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <p className="text-xs text-slate-500">
          <Lock className="inline h-3 w-3" /> Docs Requested and later need the comfort check + consent, and Onboarding needs every document verified. Those gates can't be overridden.
        </p>
      </div>
    </Modal>
  );
}

function DelegateModal({ open, onClose, candidateId, onDone }: any) {
  const toast = useToast();
  const [team, setTeam] = useState("payroll");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [ack, setAck] = useState(true);
  const [busy, setBusy] = useState(false);
  async function save() {
    if (busy) return;
    setBusy(true); // creating the ticket can take a few seconds (it may email the candidate); one click, one ticket
    try {
      await post(`/api/candidates/${candidateId}/delegate`, { team, subject, description, acknowledge_candidate: ack });
      toast("success", `Delegated to ${TEAM_LABELS[team]}`);
      setSubject("");
      setDescription("");
      onDone();
      onClose();
    } catch (e) {
      toast("error", errMsg(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Delegate to a specialist team"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!subject || busy} loading={busy} onClick={save}>
            Create ticket
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="Team">
          <select className="input" value={team} onChange={(e) => setTeam(e.target.value)}>
            {Object.entries(TEAM_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Subject">
          <input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="e.g. Question about payroll schedule" />
        </Field>
        <Field label="Details (the candidate's question, in their words)">
          <textarea className="input" rows={4} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> Send the candidate an acknowledgment (no answers, just who will respond and when)
        </label>
      </div>
    </Modal>
  );
}

function FollowUpModal({ open, onClose, candidateId, onDone }: any) {
  const toast = useToast();
  const [days, setDays] = useState("2");
  const [reason, setReason] = useState("Follow up");
  async function save() {
    try {
      await post(`/api/candidates/${candidateId}/follow-ups`, { days: Number(days), reason });
      toast("success", "Follow-up scheduled");
      onDone();
      onClose();
    } catch (e) {
      toast("error", errMsg(e));
    }
  }
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Schedule a follow-up"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={save}>
            Schedule
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-3 gap-3">
        <Field label="In (days)">
          <input className="input" type="number" min={0} value={days} onChange={(e) => setDays(e.target.value)} />
        </Field>
        <div className="col-span-2">
          <Field label="Reason">
            <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
      </div>
      <p className="text-xs text-slate-500 mt-2">Weekends roll to Monday 9:00 AM.</p>
    </Modal>
  );
}
