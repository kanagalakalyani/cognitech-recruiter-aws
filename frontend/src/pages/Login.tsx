import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { CheckCircle2 } from "lucide-react";
import { errMsg, get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, ErrorBox, Field } from "../components/ui";

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-full flex items-center justify-center p-4 bg-gradient-to-br from-brand-800 to-brand-900">
      <div className="card w-full max-w-md p-6">
        <div className="flex items-center gap-3 mb-5">
          <img src="/favicon.svg" className="h-10 w-10" alt="" />
          <div>
            <h1 className="text-lg font-semibold">Cognitech Recruiter Workflow</h1>
            <p className="text-xs text-slate-500">Talent Acquisition · Cognitech Technologies</p>
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}

export default function Login() {
  const { login, user } = useAuth();
  const nav = useNavigate();
  const loc = useLocation();
  const [cfg, setCfg] = useState<any>(null);
  const [mode, setMode] = useState<"login" | "forgot" | "sent">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user) nav("/");
  }, [user]);
  useEffect(() => {
    get("/api/auth/config").then(setCfg).catch(() => {});
  }, []);

  async function signIn(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await login(email.trim(), password);
      nav((loc.state as any)?.from || "/");
    } catch (ex) {
      setErr(errMsg(ex));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  async function sendReset(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await post("/api/auth/forgot-password", { email: email.trim() });
      setMode("sent");
    } catch (ex) {
      setErr(errMsg(ex));
    } finally {
      setBusy(false);
    }
  }

  if (cfg?.mode === "oidc") {
    return (
      <AuthShell>
        <Button
          variant="primary"
          className="w-full"
          onClick={() =>
            (location.href = `${cfg.issuer}/authorize?client_id=${cfg.client_id}&response_type=id_token&scope=openid%20email&redirect_uri=${encodeURIComponent(location.origin + "/login")}&nonce=${Date.now()}`)
          }
        >
          Sign in with SSO
        </Button>
      </AuthShell>
    );
  }

  const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());

  if (mode === "sent") {
    return (
      <AuthShell>
        <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-400/30 dark:bg-emerald-500/10 dark:text-emerald-200">
          <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
          <span>
            If <strong>{email.trim()}</strong> has an account, we've emailed it a link to reset the password. The link expires in 1 hour.
          </span>
        </div>
        <Button variant="ghost" className="w-full mt-4" onClick={() => setMode("login")}>
          Back to sign in
        </Button>
      </AuthShell>
    );
  }

  if (mode === "forgot") {
    return (
      <AuthShell>
        <form onSubmit={sendReset} className="space-y-3">
          <h2 className="text-sm font-semibold">Reset your password</h2>
          <p className="text-sm text-slate-600 dark:text-slate-300">Enter your work email and we'll send you a link to choose a new password.</p>
          <Field label="Work email">
            <input className="input" type="email" autoComplete="email" autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <ErrorBox error={err} />
          <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!emailOk}>
            Send reset link
          </Button>
          <Button type="button" variant="ghost" className="w-full" onClick={() => { setErr(null); setMode("login"); }}>
            Back to sign in
          </Button>
        </form>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <form onSubmit={signIn} className="space-y-3">
        <Field label="Work email">
          <input className="input" type="email" autoComplete="username" autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password">
          <input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorBox error={err} />
        <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!emailOk || !password}>
          Sign in
        </Button>
        <div className="text-center">
          <button type="button" className="text-sm text-brand-700 hover:underline dark:text-brand-300" onClick={() => { setErr(null); setMode("forgot"); }}>
            Forgot password?
          </button>
        </div>
      </form>
    </AuthShell>
  );
}
