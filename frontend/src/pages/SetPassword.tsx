import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Check, Circle } from "lucide-react";
import { api, errMsg, post } from "../lib/api";
import { useAuth, type User } from "../lib/auth";
import { Button, ErrorBox, Field, Loading, cx } from "../components/ui";
import { AuthShell } from "./Login";

/** The password rules, mirrored from backend/app/passwords.py so people see them as they type. */
export function passwordChecks(pw: string, email = "") {
  return [
    { label: "At least 8 characters", ok: pw.length >= 8 && pw.length <= 128 },
    { label: "A letter and a number", ok: /[A-Za-z]/.test(pw) && /\d/.test(pw) },
    { label: "Not your email, not too simple", ok: !!pw && pw.toLowerCase() !== email.toLowerCase() && new Set(pw).size >= 4 },
  ];
}

export function PasswordRules({ password, email }: { password: string; email?: string }) {
  return (
    <ul className="space-y-0.5 text-xs">
      {passwordChecks(password, email).map((c) => (
        <li key={c.label} className={cx("flex items-center gap-1.5", c.ok ? "text-emerald-700 dark:text-emerald-300" : "text-slate-500")}>
          {c.ok ? <Check className="h-3.5 w-3.5" /> : <Circle className="h-3 w-3" />} {c.label}
        </li>
      ))}
    </ul>
  );
}

export default function SetPassword() {
  const { token = "" } = useParams();
  const { startSession } = useAuth();
  const nav = useNavigate();
  const [info, setInfo] = useState<{ name: string; email: string; purpose: "invite" | "reset" } | null>(null);
  const [linkErr, setLinkErr] = useState<string | null>(null);
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<any>(`/api/auth/set-password/${encodeURIComponent(token)}`, { auth: false }).then(setInfo).catch((e) => setLinkErr(errMsg(e)));
  }, [token]);

  const valid = info && passwordChecks(pw, info.email).every((c) => c.ok) && pw === pw2;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const r = await post<{ token: string; user: User }>("/api/auth/set-password", { token, password: pw });
      startSession(r.token, r.user);
      nav("/", { replace: true });
    } catch (ex) {
      setErr(errMsg(ex));
    } finally {
      setBusy(false);
    }
  }

  if (linkErr)
    return (
      <AuthShell>
        <ErrorBox error={linkErr} />
        <Link to="/login" className="mt-4 block text-center text-sm text-brand-700 hover:underline dark:text-brand-300">
          Go to sign in
        </Link>
      </AuthShell>
    );
  if (!info) return <Loading />;

  return (
    <AuthShell>
      <form onSubmit={submit} className="space-y-3">
        <div>
          <h2 className="text-sm font-semibold">{info.purpose === "invite" ? `Welcome, ${info.name.split(" ")[0]}` : "Choose a new password"}</h2>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {info.purpose === "invite" ? "Choose a password to finish setting up your account " : "Set a new password for "}
            <strong>{info.email}</strong>.
          </p>
        </div>
        {/* Lets password managers save the new password against the right account. */}
        <input type="email" autoComplete="username" value={info.email} readOnly hidden />
        <Field label="New password">
          <input className="input" type="password" autoComplete="new-password" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} />
        </Field>
        <PasswordRules password={pw} email={info.email} />
        <Field label="Confirm new password">
          <input className="input" type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
        </Field>
        {pw2 && pw !== pw2 && <p className="text-xs text-red-600 dark:text-red-300">The passwords don't match</p>}
        <ErrorBox error={err} />
        <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!valid}>
          {info.purpose === "invite" ? "Set password and sign in" : "Reset password and sign in"}
        </Button>
      </form>
    </AuthShell>
  );
}
