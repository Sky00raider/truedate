import { useState } from "react";
import { post, type Approval } from "../api";
import { Badge, Empty, ErrorNote, Section, StatusPill } from "../components/bits";
import { fmtDate, fmtDateTime, human } from "../format";
import { useData } from "../live";

export default function Approvals({ version, refresh, go }: { version: number; refresh: () => void; go: (h: string) => void }) {
  const { data, error } = useData<Approval[]>("/approvals", version);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const all = data ?? [];
  const pending = all.filter((a) => a.status === "pending");
  const history = all.filter((a) => a.status !== "pending");

  const decide = async (a: Approval, decision: "approved" | "rejected") => {
    setBusy(a.id); setErr(null);
    try { await post(`/approvals/${a.id}`, { decision, note: notes[a.id] || null, decided_by: "priya" }); refresh(); }
    catch (e) { setErr((e as Error).message); refresh(); }
    setBusy(null);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <ErrorNote error={error ?? err} />
      <Section title={`Waiting for you · ${pending.length}`}>
        {!pending.length && <Empty>Nothing to approve. Irreversible actions appear here before they run.</Empty>}
        <div className="space-y-3">
          {pending.map((a) => (
            <div key={a.id} className="rounded-lg border border-warning/40 bg-page p-4">
              <div className="flex flex-wrap items-center gap-2">
                <b>{human(a.action.kind)}</b>
                <button className="text-sm text-[#84b9f3] underline" onClick={() => go(`#/item/${a.item_id}`)}>{a.item_id}</button>
                <Badge tone="warn">irreversible</Badge>
                {a.replaces && (a.diff && Object.keys(a.diff).length
                  ? <Badge tone="info" title={`replaces ${a.replaces}`}>re-requested: facts changed</Badge>
                  : <Badge title={`replaces ${a.replaces}`}>re-requested: previous one expired</Badge>)}
                <span className="ml-auto text-xs text-ink-2 tabular">requested {fmtDateTime(a.requested_at)} · expires {fmtDateTime(a.expires_at)}</span>
              </div>
              <div className="mt-2 text-sm text-ink-2">{a.reason}</div>
              {a.diff && Object.keys(a.diff).length > 0 && (
                <div className="mt-2 rounded-md border border-serious/40 bg-serious/10 px-3 py-2 text-sm">
                  <div className="mb-1 text-xs text-serious">Since the last request</div>
                  {Object.entries(a.diff).map(([k, [o, n]]) => (
                    <div key={k} className="tabular">{human(k)}: <s className="text-ink-2">{String(o)}</s> → <b>{String(n)}</b></div>
                  ))}
                </div>
              )}
              <div className="mt-3 grid gap-3 text-sm md:grid-cols-3">
                <div><div className="text-xs text-ink-2">Facts this approval is bound to</div>
                  {Object.entries(a.snapshot ?? {}).map(([k, v]) => <div key={k} className="tabular">{human(k)}: <b>{String(v)}</b></div>)}
                  <div className="mt-1 font-mono text-[10px] text-ink-2" title={a.state_hash}>state {a.state_hash.slice(0, 12)}…</div>
                </div>
                <div><div className="text-xs text-ink-2">Action payload</div>
                  {Object.entries(a.action.payload).map(([k, v]) => <div key={k} className="tabular">{human(k)}: <b>{String(v)}</b></div>)}
                </div>
                <div><div className="text-xs text-ink-2">Schedule impact</div>
                  <div>Current P50 <b className="tabular">{fmtDate(a.current_forecast?.p50)}</b></div>
                  <div>Energization <b className="tabular">{fmtDate(a.energization)}</b></div>
                </div>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <input placeholder="Note (optional)" value={notes[a.id] ?? ""} onChange={(e) => setNotes({ ...notes, [a.id]: e.target.value })}
                       className="min-w-48 flex-1 rounded-md border border-white/10 bg-surface px-2 py-1.5 text-sm outline-none focus:border-series-1" />
                <button className="btn btn-primary" disabled={busy === a.id} onClick={() => decide(a, "approved")}>Approve</button>
                <button className="btn btn-danger" disabled={busy === a.id} onClick={() => decide(a, "rejected")}>Reject</button>
              </div>
              <div className="mt-2 text-xs text-ink-2">Approving re-checks the facts first. If they changed, this approval is invalidated and re-requested with the diff.</div>
            </div>
          ))}
        </div>
      </Section>

      <Section title="History">
        {!history.length ? <Empty>No decisions yet.</Empty> : (
          <table className="w-full text-sm">
            <thead><tr className="border-b border-line"><th className="py-1.5">Requested</th><th>Item</th><th>Action</th><th>Status</th><th>Decided by</th><th>Detail</th></tr></thead>
            <tbody>
              {history.map((a) => (
                <tr key={a.id} className="border-b border-line/50 align-top">
                  <td className="py-1.5 tabular">{fmtDate(a.requested_at)}</td>
                  <td>{a.item_id}</td>
                  <td>{human(a.action.kind)}</td>
                  <td><StatusPill s={a.status} /></td>
                  <td>{a.decided_by ?? "—"}</td>
                  <td className="text-xs text-ink-2">
                    {a.status === "invalidated" && a.diff ? <span className="text-serious">INVALIDATED: facts changed </span> : null}
                    {a.diff && Object.entries(a.diff).map(([k, [o, n]]) => `${human(k)} ${o} → ${n}`).join("; ")}
                    {a.note}
                    {a.action.status === "confirmed" && a.status === "approved" ? `executed ${fmtDate(a.action.executed_at)}` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
