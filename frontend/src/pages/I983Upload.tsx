import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, Download, ExternalLink, Eye, FileText, Info, Loader2, Lock, PencilLine, Upload } from "lucide-react";
import { ApiError, api, errMsg } from "../lib/api";

type I983Data = {
  first_name: string;
  kind: "initial" | "evaluation" | "exit";
  label: string;
  status: "requested" | "submitted" | "signed" | "completed";
  message: string;
  correction_note: string;
  has_blank: boolean;
  blank_filename: string | null;
  official_form_url: string;
  filled_filename: string | null;
  submitted_at: string | null;
  has_signed: boolean;
  signed_filename: string | null;
  completed_at: string | null;
  revised: boolean;
  response: "accepted" | "changes_requested" | null;
  response_note: string;
  responded_at: string | null;
  latest: boolean;
  max_file_mb: number;
};

function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-full bg-[var(--page)]">
      <header className="bg-brand-800 dark:bg-[#0b2233]">
        <div className="mx-auto flex max-w-xl items-center gap-2.5 px-4 py-3">
          <img src="/favicon.svg" className="h-7 w-7" alt="" />
          <div className="leading-tight">
            <div className="text-sm font-semibold text-white">Cognitech Technologies</div>
            <div className="text-[11px] text-brand-200">Talent Acquisition</div>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-xl px-4 py-6 sm:py-10">{children}</main>
    </div>
  );
}

const fmtWhen = (s: string | null) =>
  s ? new Date(s).toLocaleString(undefined, { weekday: "short", month: "long", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }) : "";

const linkBtn = "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-white/10";

function FileRow({ name, sub, href, onView, viewing }: { name: string; sub?: string; href: string; onView?: () => void; viewing?: boolean }) {
  return (
    <div className="card flex flex-wrap items-center gap-2 p-4">
      <FileText className="h-5 w-5 text-[var(--series-1)]" />
      <div className="flex-1 min-w-[10rem]">
        <div className="text-sm font-medium text-slate-900 dark:text-white break-all">{name}</div>
        {sub && <div className="text-xs text-slate-500">{sub}</div>}
      </div>
      {onView && (
        <button type="button" onClick={onView} className={linkBtn}>
          <Eye className="h-4 w-4" /> {viewing ? "Hide" : "View"}
        </button>
      )}
      <a href={`${href}?download=true`} className={linkBtn}>
        <Download className="h-4 w-4" /> Download
      </a>
    </div>
  );
}

export default function I983Upload() {
  const { token = "" } = useParams();
  const base = `/api/public/i983/${encodeURIComponent(token)}`;
  const [data, setData] = useState<I983Data | null>(null);
  const [loadErr, setLoadErr] = useState<{ status: number; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewing, setViewing] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);
  const [note, setNote] = useState("");
  const [replacing, setReplacing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [changes, setChanges] = useState("");
  const [responding, setResponding] = useState<"accept" | "changes" | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<I983Data>(base, { auth: false }));
      setLoadErr(null);
    } catch (e) {
      setLoadErr({ status: e instanceof ApiError ? e.status : 0, message: errMsg(e) });
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => {
    document.title = "Your Form I-983 · Cognitech";
    load();
  }, [load]);

  async function upload() {
    if (!file || !data) return;
    setErr(null);
    if (file.size > data.max_file_mb * 1024 * 1024) {
      setErr(`The file is larger than ${data.max_file_mb} MB.`);
      return;
    }
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("note", note);
      await api(base, { method: "POST", form, auth: false });
      setFile(null);
      setFileKey((k) => k + 1);
      setNote("");
      setReplacing(false);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await load();
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  async function respond(action: "accept" | "changes") {
    setResponding(action);
    setErr(null);
    try {
      await api(`${base}/respond`, { method: "POST", body: { action, note: action === "changes" ? changes : "" }, auth: false });
      setAsking(false);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await load();
      else setErr(errMsg(e));
    } finally {
      setResponding(null);
    }
  }

  const toggle = (kind: string) => setViewing((v) => (v === kind ? null : kind));

  if (loading) {
    return (
      <Shell>
        <div className="flex items-center justify-center gap-2 py-24 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin" /> Loading…
        </div>
      </Shell>
    );
  }

  if (loadErr || !data) {
    const nf = loadErr?.status === 404;
    return (
      <Shell>
        <div className="card p-6 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 dark:bg-white/10 text-slate-500">
            <Lock className="h-6 w-6" />
          </div>
          <h1 className="text-lg font-semibold text-slate-900 dark:text-white">{nf ? "This link isn't valid" : "We couldn't load this page"}</h1>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
            {nf ? "It may have expired. Please reply to the email and we'll send you a new link." : `${loadErr?.message || "Something went wrong."} Please try again shortly.`}
          </p>
        </div>
      </Shell>
    );
  }

  const canUpload = data.latest && (data.status === "requested" || (data.status === "submitted" && replacing));

  const uploadForm = (
    <div className="card mt-5 space-y-3 p-4">
      <div className="text-sm font-semibold text-slate-900 dark:text-white">{data.status === "submitted" ? "Upload a new copy" : "Upload your filled form"}</div>
      <input
        key={fileKey}
        type="file"
        accept="application/pdf,.pdf"
        className="block w-full text-sm text-slate-600 dark:text-slate-300 file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-solid file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-50 dark:file:border-white/15 dark:file:bg-white/5 dark:file:text-slate-200"
        onChange={(e) => setFile(e.target.files?.[0] || null)}
      />
      <div className="text-xs text-slate-500">PDF only, up to {data.max_file_mb} MB.</div>
      <textarea className="input" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Anything we should know? (optional)" />
      <div className="flex justify-end gap-2">
        {replacing && (
          <button type="button" onClick={() => setReplacing(false)} className="rounded-lg px-4 py-2 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10">
            Cancel
          </button>
        )}
        <button
          type="button"
          disabled={!file || busy}
          onClick={upload}
          className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-600 disabled:opacity-60"
        >
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
          Upload form
        </button>
      </div>
    </div>
  );

  return (
    <Shell>
      <h1 className="text-xl sm:text-2xl font-semibold text-slate-900 dark:text-white">
        Hi {data.first_name}, your {data.revised ? "revised " : ""}Form I-983
      </h1>
      {data.kind !== "initial" && <div className="mt-1 text-sm font-medium text-brand-700 dark:text-brand-200">{data.label}</div>}
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
        {data.status === "completed"
          ? "Your signed Form I-983 is ready, and it was also emailed to you. Please review it. If everything looks right, accept it. If something needs to change, tell us what and we'll send you a revised form."
          : data.kind === "evaluation"
            ? `Complete your part of the ${data.label} on Form I-983, sign it, and upload it here as a PDF. We'll complete and sign the employer part and send the signed form back to you.`
            : data.kind === "exit"
              ? "Complete your part of the final (exit) evaluation on Form I-983, sign it, and upload it here as a PDF. We'll complete and sign the employer part and send the signed form back to you."
              : "Fill in the student sections of Form I-983 (Training Plan for STEM OPT Students), sign it, and upload it here as a PDF. We'll complete and sign the employer sections and send the signed form back to you."}
      </p>

      {data.message && data.status === "requested" && !data.correction_note && (
        <p className="mt-4 rounded-lg bg-slate-50 dark:bg-white/5 px-3 py-3 text-sm text-slate-700 dark:text-slate-200 whitespace-pre-wrap">{data.message}</p>
      )}
      {data.correction_note && (
        <div className="mt-4 flex items-start gap-3 rounded-xl border border-orange-200 bg-orange-50 px-4 py-3 dark:border-orange-400/20 dark:bg-orange-500/10">
          <PencilLine className="h-5 w-5 shrink-0 text-orange-600 dark:text-orange-300" />
          <div>
            <div className="text-sm font-semibold text-slate-900 dark:text-white">Please correct the form and upload it again</div>
            <p className="mt-1 text-sm text-slate-700 dark:text-slate-200 whitespace-pre-wrap">{data.correction_note}</p>
          </div>
        </div>
      )}

      {err && <p className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-400/30 dark:bg-red-500/10 dark:text-red-200">{err}</p>}

      {!data.latest ? (
        <p className="mt-5 flex items-start gap-2 rounded-lg bg-slate-50 dark:bg-white/5 px-3 py-3 text-sm text-slate-700 dark:text-slate-200">
          <Info className="h-4 w-4 mt-0.5 shrink-0 text-slate-400" /> A newer Form I-983 request has been sent to you. Please use the link in the most recent email.
        </p>
      ) : data.status === "completed" ? (
        <div className="mt-5 space-y-3">
          <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-4 dark:border-emerald-400/20 dark:bg-emerald-500/10">
            <CheckCircle2 className="h-6 w-6 shrink-0 text-emerald-600 dark:text-emerald-300" />
            <div>
              <div className="font-semibold text-slate-900 dark:text-white">Signed by Cognitech Technologies</div>
              {data.completed_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Sent {fmtWhen(data.completed_at)}</div>}
              <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">Keep a copy for your records and submit it to your DSO as your school requires.</p>
            </div>
          </div>
          <FileRow name={data.signed_filename || "i983_signed.pdf"} href={`${base}/file/signed`} onView={() => toggle("signed")} viewing={viewing === "signed"} />
          {!data.response ? (
            <div className="space-y-3 pt-2">
              <div className="flex flex-col gap-3 sm:flex-row">
                <button
                  type="button"
                  disabled={!!responding}
                  onClick={() => respond("accept")}
                  className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-700 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-600 disabled:opacity-60"
                >
                  {responding === "accept" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
                  Accept form
                </button>
                <button
                  type="button"
                  disabled={!!responding}
                  onClick={() => setAsking(true)}
                  className="inline-flex items-center justify-center gap-2 rounded-lg border border-orange-200 bg-orange-50 px-5 py-3 text-sm font-semibold text-orange-700 hover:bg-orange-100 dark:border-orange-400/30 dark:bg-orange-500/10 dark:text-orange-200 disabled:opacity-60"
                >
                  <PencilLine className="h-4 w-4" /> Request changes
                </button>
              </div>
              {asking && (
                <div className="rounded-xl border border-orange-200 bg-orange-50/50 p-4 space-y-2 dark:border-orange-400/30 dark:bg-orange-500/5">
                  <label htmlFor="changes" className="text-sm font-semibold text-slate-900 dark:text-white">
                    What would you like changed?
                  </label>
                  <textarea id="changes" className="input" rows={3} value={changes} onChange={(e) => setChanges(e.target.value)} placeholder="For example: my job title or training dates" />
                  <div className="flex justify-end gap-2">
                    <button type="button" onClick={() => setAsking(false)} className="rounded-lg px-4 py-2 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10">
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={!changes.trim() || !!responding}
                      onClick={() => respond("changes")}
                      className="inline-flex items-center gap-2 rounded-lg bg-orange-600 px-4 py-2 text-sm font-semibold text-white hover:bg-orange-500 disabled:opacity-60"
                    >
                      {responding === "changes" && <Loader2 className="h-4 w-4 animate-spin" />}
                      Send request
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : data.response === "accepted" ? (
            <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-4 dark:border-emerald-400/20 dark:bg-emerald-500/10">
              <CheckCircle2 className="h-6 w-6 shrink-0 text-emerald-600 dark:text-emerald-300" />
              <div>
                <div className="font-semibold text-slate-900 dark:text-white">Thank you, you've accepted the signed form</div>
                {data.responded_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Recorded {fmtWhen(data.responded_at)}</div>}
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-3 rounded-xl border border-orange-200 bg-orange-50 px-4 py-4 dark:border-orange-400/20 dark:bg-orange-500/10">
              <PencilLine className="h-6 w-6 shrink-0 text-orange-600 dark:text-orange-300" />
              <div>
                <div className="font-semibold text-slate-900 dark:text-white">We've received your request for changes</div>
                {data.responded_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Recorded {fmtWhen(data.responded_at)}</div>}
                {data.response_note && <p className="text-sm text-slate-700 dark:text-slate-200 mt-2 whitespace-pre-wrap">“{data.response_note}”</p>}
                <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">Our Onboarding team will email you a revised form.</p>
              </div>
            </div>
          )}
        </div>
      ) : (
        <>
          {data.status === "requested" && data.kind === "initial" && (
            <div className="mt-5 space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">1 · Get the blank form</div>
              {data.has_blank ? (
                <FileRow name={data.blank_filename || "i983.pdf"} sub="Blank form from Cognitech" href={`${base}/file/blank`} onView={() => toggle("blank")} viewing={viewing === "blank"} />
              ) : (
                <a href={data.official_form_url} target="_blank" rel="noreferrer" className="card flex items-center gap-2 p-4 text-sm font-medium text-brand-700 hover:underline dark:text-brand-200">
                  <ExternalLink className="h-4 w-4" /> Download the official Form I-983 (ice.gov)
                </a>
              )}
              <div className="pt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">2 · Fill it in, sign it, and upload it</div>
            </div>
          )}

          {data.status !== "requested" && (
            <div className="mt-5 space-y-3">
              <div className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-4 dark:border-emerald-400/20 dark:bg-emerald-500/10">
                <CheckCircle2 className="h-6 w-6 shrink-0 text-emerald-600 dark:text-emerald-300" />
                <div>
                  <div className="font-semibold text-slate-900 dark:text-white">We've received your form</div>
                  {data.submitted_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Uploaded {fmtWhen(data.submitted_at)}</div>}
                  <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">
                    {data.status === "signed" ? "We're sending you the signed form shortly." : "We'll sign the employer sections and email the signed form to you."}
                  </p>
                </div>
              </div>
              <FileRow name={data.filled_filename || "i983.pdf"} sub="Your upload" href={`${base}/file/filled`} onView={() => toggle("filled")} viewing={viewing === "filled"} />
              {data.status === "submitted" && !replacing && (
                <button type="button" onClick={() => setReplacing(true)} className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-200">
                  Uploaded the wrong file? Upload a new copy
                </button>
              )}
            </div>
          )}

          {canUpload && uploadForm}
        </>
      )}

      {viewing && <iframe title="Form I-983" src={`${base}/file/${viewing}`} className="mt-3 h-[70vh] w-full rounded-lg border border-slate-200 dark:border-white/10" />}

      <footer className="mt-8 border-t border-slate-200 dark:border-white/10 pt-4 text-center text-xs text-slate-500 dark:text-slate-400">
        Your upload is stored securely and only shared with Cognitech's Onboarding team.
      </footer>
    </Shell>
  );
}
