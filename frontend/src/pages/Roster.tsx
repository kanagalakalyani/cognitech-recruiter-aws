import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Users } from "lucide-react";
import { Badge, Button, Card, Empty, ErrorBox, Field, Loading, PageHeader } from "../components/ui";
import { fmtDate, WORK_AUTHORIZATIONS } from "../lib/format";
import { useApi } from "../lib/hooks";

type Person = {
  id: number;
  full_name: string;
  email: string | null;
  phone: string | null;
  work_authorization: string;
  employment_start_date: string | null;
  employment_end_date: string | null;
  stage: string;
};

const EMPTY_FILTERS = { name: "", email: "", phone: "", auth: "", startFrom: "", endBy: "", status: "" };
const digits = (s: string | null) => (s || "").replace(/\D/g, "");
// Date-only values are read at midday so the local timezone can't shift them to the previous day.
const showDate = (d: string | null) => (d ? fmtDate(`${d}T12:00:00`, { month: "short", day: "numeric", year: "numeric" }) : "—");

const STATUS = {
  active: { label: "Active", tone: "green" },
  terminated: { label: "Terminated", tone: "red" },
  not_started: { label: "Not started", tone: "gray" },
} as const;
type Status = keyof typeof STATUS;
const statusOf = (p: Person): Status => (p.employment_end_date ? "terminated" : p.employment_start_date ? "active" : "not_started");

/** Employee list for Payroll, Onboarding, Immigration and Marketing: everyone from Onboarding onward, A–Z. */
export default function Roster() {
  const { data, error, loading } = useApi<Person[]>("/api/candidates/roster");
  const [f, setF] = useState(EMPTY_FILTERS);
  const set = (k: keyof typeof EMPTY_FILTERS) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const authOptions = useMemo(
    () => [...new Set([...WORK_AUTHORIZATIONS, ...(data || []).map((p) => p.work_authorization).filter(Boolean)])].sort((a, b) => a.localeCompare(b)),
    [data],
  );

  const rows = useMemo(() => {
    const has = (v: string | null, q: string) => (v || "").toLowerCase().includes(q.trim().toLowerCase());
    return (data || [])
      .filter(
        (p) =>
          has(p.full_name, f.name) &&
          has(p.email, f.email) &&
          digits(p.phone).includes(digits(f.phone)) &&
          (!f.auth || p.work_authorization === f.auth) &&
          (!f.startFrom || (p.employment_start_date || "") >= f.startFrom) &&
          (!f.endBy || (!!p.employment_end_date && p.employment_end_date <= f.endBy)) &&
          (!f.status || statusOf(p) === f.status),
      )
      .sort((a, b) => a.full_name.localeCompare(b.full_name, undefined, { sensitivity: "base" }));
  }, [data, f]);
  const filtered = JSON.stringify(f) !== JSON.stringify(EMPTY_FILTERS);

  return (
    <>
      <PageHeader title="Candidates" subtitle="Everyone from the Onboarding stage onward, sorted by name." />
      <Card>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 mb-4">
          <Field label="Name">
            <input className="input" value={f.name} onChange={set("name")} placeholder="Search name" />
          </Field>
          <Field label="Email">
            <input className="input" value={f.email} onChange={set("email")} placeholder="Search email" />
          </Field>
          <Field label="Phone no">
            <input className="input" value={f.phone} onChange={set("phone")} placeholder="Search phone" inputMode="tel" />
          </Field>
          <Field label="Work authorization">
            <select className="input" value={f.auth} onChange={set("auth")}>
              <option value="">All</option>
              {authOptions.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Start date (on or after)">
            <input type="date" className="input" value={f.startFrom} onChange={set("startFrom")} />
          </Field>
          <Field label="End date (on or before)">
            <input type="date" className="input" value={f.endBy} onChange={set("endBy")} />
          </Field>
          <Field label="Status">
            <select className="input" value={f.status} onChange={set("status")}>
              <option value="">All</option>
              {(Object.keys(STATUS) as Status[]).map((k) => (
                <option key={k} value={k}>
                  {STATUS[k].label}
                </option>
              ))}
            </select>
          </Field>
          <div className="flex items-end">
            <Button variant="ghost" disabled={!filtered} onClick={() => setF(EMPTY_FILTERS)}>
              Clear filters
            </Button>
          </div>
        </div>
        <ErrorBox error={error} />
        {loading && !data ? (
          <Loading />
        ) : !rows.length ? (
          <Empty icon={<Users className="h-8 w-8" />} title={filtered ? "No one matches these filters" : "No one at the Onboarding stage yet"} />
        ) : (
          <>
            <div className="text-xs text-slate-500 mb-2">
              {rows.length} of {data?.length} {data?.length === 1 ? "person" : "people"}
            </div>
            <div className="overflow-x-auto -mx-4">
              <table className="w-full min-w-[820px]">
                <thead>
                  <tr className="border-b border-slate-100 dark:border-white/5">
                    <th className="th">Name</th>
                    <th className="th">Email</th>
                    <th className="th">Phone no</th>
                    <th className="th">Work authorization</th>
                    <th className="th">Start date</th>
                    <th className="th">End date</th>
                    <th className="th">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id} className="border-b border-slate-50 dark:border-white/5 hover:bg-slate-50/60 dark:hover:bg-white/[.03]">
                      <td className="td">
                        <Link to={`/candidates/${p.id}`} className="font-medium text-brand-700 dark:text-brand-200 hover:underline">
                          {p.full_name}
                        </Link>
                      </td>
                      <td className="td">{p.email || "—"}</td>
                      <td className="td tabular whitespace-nowrap">{p.phone || "—"}</td>
                      <td className="td">{p.work_authorization || "—"}</td>
                      <td className="td whitespace-nowrap">{showDate(p.employment_start_date)}</td>
                      <td className="td whitespace-nowrap">{showDate(p.employment_end_date)}</td>
                      <td className="td">
                        <Badge tone={STATUS[statusOf(p)].tone}>{STATUS[statusOf(p)].label}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>
    </>
  );
}

