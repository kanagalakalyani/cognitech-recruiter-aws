import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, Download, Eye, FileText, Info, Loader2, Lock, PencilLine } from "lucide-react";
import { ApiError, api, errMsg } from "../lib/api";

type OfferData = {
  first_name: string;
  filename: string;
  revised: boolean;
  sent_at: string | null;
  response: "accepted" | "changes_requested" | null;
  note: string;
  responded_at: string | null;
  latest: boolean;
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

export default function OfferReview() {
  const { token = "" } = useParams();
  const base = `/api/public/offer/${encodeURIComponent(token)}`;
  const [data, setData] = useState<OfferData | null>(null);
  const [loadErr, setLoadErr] = useState<{ status: number; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewing, setViewing] = useState(false);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"accept" | "changes" | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<OfferData>(base, { auth: false }));
      setLoadErr(null);
    } catch (e) {
      setLoadErr({ status: e instanceof ApiError ? e.status : 0, message: errMsg(e) });
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => {
    document.title = "Your offer letter · Cognitech";
    load();
  }, [load]);

  async function respond(action: "accept" | "changes") {
    setBusy(action);
    setErr(null);
    try {
      await api(base, { method: "POST", body: { action, note: action === "changes" ? note : "" }, auth: false });
      setAsking(false);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await load();
      else setErr(errMsg(e));
    } finally {
      setBusy(null);
    }
  }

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
            {nf ? "It may have expired. Please reply to the offer email and we'll send you a new link." : `${loadErr?.message || "Something went wrong."} Please try again shortly.`}
          </p>
        </div>
      </Shell>
    );
  }

  const open = !data.response && data.latest;

  return (
    <Shell>
      <h1 className="text-xl sm:text-2xl font-semibold text-slate-900 dark:text-white">
        Hi {data.first_name}, here's your {data.revised ? "revised " : ""}offer letter
      </h1>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
        Please review it. If everything looks right, accept it. If something needs to change, tell us what and we'll send you a revised letter.
      </p>

      <div className="card mt-5 flex flex-wrap items-center gap-2 p-4">
        <FileText className="h-5 w-5 text-[var(--series-1)]" />
        <div className="flex-1 min-w-[10rem]">
          <div className="text-sm font-medium text-slate-900 dark:text-white">{data.filename}</div>
          {data.sent_at && <div className="text-xs text-slate-500">Sent {fmtWhen(data.sent_at)}</div>}
        </div>
        <button type="button" onClick={() => setViewing((v) => !v)} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-white/10">
          <Eye className="h-4 w-4" /> {viewing ? "Hide" : "View"}
        </button>
        <a href={`${base}/file?download=true`} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-white/10">
          <Download className="h-4 w-4" /> Download
        </a>
      </div>
      {viewing && <iframe title={data.filename} src={`${base}/file`} className="mt-3 h-[70vh] w-full rounded-lg border border-slate-200 dark:border-white/10" />}

      {err && <p className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-400/30 dark:bg-red-500/10 dark:text-red-200">{err}</p>}

      {!data.latest ? (
        <p className="mt-5 flex items-start gap-2 rounded-lg bg-slate-50 dark:bg-white/5 px-3 py-3 text-sm text-slate-700 dark:text-slate-200">
          <Info className="h-4 w-4 mt-0.5 shrink-0 text-slate-400" /> A newer version of your offer letter has been sent to you. Please use the link in the most recent email.
        </p>
      ) : open ? (
        <div className="mt-5 space-y-3">
          <div className="flex flex-col gap-3 sm:flex-row">
            <button
              type="button"
              disabled={!!busy}
              onClick={() => respond("accept")}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-700 px-5 py-3 text-sm font-semibold text-white hover:bg-emerald-600 disabled:opacity-60"
            >
              {busy === "accept" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
              Accept offer
            </button>
            <button
              type="button"
              disabled={!!busy}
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
              <textarea id="changes" className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="For example: the start date, or a spelling in my name" />
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setAsking(false)} className="rounded-lg px-4 py-2 text-sm text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10">
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!note.trim() || !!busy}
                  onClick={() => respond("changes")}
                  className="inline-flex items-center gap-2 rounded-lg bg-orange-600 px-4 py-2 text-sm font-semibold text-white hover:bg-orange-500 disabled:opacity-60"
                >
                  {busy === "changes" && <Loader2 className="h-4 w-4 animate-spin" />}
                  Send request
                </button>
              </div>
            </div>
          )}
        </div>
      ) : data.response === "accepted" ? (
        <div className="mt-5 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-4 dark:border-emerald-400/20 dark:bg-emerald-500/10">
          <CheckCircle2 className="h-6 w-6 shrink-0 text-emerald-600 dark:text-emerald-300" />
          <div>
            <div className="font-semibold text-slate-900 dark:text-white">Thank you, you've accepted the offer letter</div>
            {data.responded_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Recorded {fmtWhen(data.responded_at)}</div>}
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">Our Onboarding team will be in touch about next steps.</p>
          </div>
        </div>
      ) : (
        <div className="mt-5 flex items-start gap-3 rounded-xl border border-orange-200 bg-orange-50 px-4 py-4 dark:border-orange-400/20 dark:bg-orange-500/10">
          <PencilLine className="h-6 w-6 shrink-0 text-orange-600 dark:text-orange-300" />
          <div>
            <div className="font-semibold text-slate-900 dark:text-white">We've received your request for changes</div>
            {data.responded_at && <div className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">Recorded {fmtWhen(data.responded_at)}</div>}
            {data.note && <p className="text-sm text-slate-700 dark:text-slate-200 mt-2 whitespace-pre-wrap">“{data.note}”</p>}
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">Our Onboarding team will email you a revised offer letter.</p>
          </div>
        </div>
      )}

      <footer className="mt-8 border-t border-slate-200 dark:border-white/10 pt-4 text-center text-xs text-slate-500 dark:text-slate-400">
        Your response is recorded securely with the date and time.
      </footer>
    </Shell>
  );
}
