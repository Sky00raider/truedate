import { useState } from "react";
import { post, type Status } from "../api";
import { Badge, Empty, ErrorNote, Section, Stat } from "../components/bits";
import { PageHeader } from "../components/bits";
import { fmtDateTime } from "../format";
import { useData } from "../live";

type Inv = { ok: boolean; violations: Record<string, string[]> };
const INV_TEXT: Record<string, string> = {
  no_duplicate_effects: "No action ever sent twice (checked against the mailbox)",
  irreversible_approved: "Every irreversible action had a valid approval first",
  no_lost_wakes: "No scheduled wake-up was lost",
  replay_equals_state: "Live state equals a clean replay of the log",
  no_orphan_approvals: "No action stuck without a pending approval",
};

export default function Chaos({ status, version, refresh }: { status: Status | null; version: number; refresh: () => void }) {
  const inv = useData<Inv>("/invariants", version);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const fire = async (kind: string, extra: Record<string, unknown> = {}) => {
    setBusy(true); setErr(null);
    try {
      const r = await post<Record<string, unknown>>("/sim/chaos", { kind, ...extra });
      setMsg(String(r.detail ?? r.reason ?? JSON.stringify(r)));
      refresh();
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  if (!status) return <Empty>Connecting…</Empty>;
  const last = status.chaos_log[status.chaos_log.length - 1];

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader title="Chaos" sub="Break the agent on purpose. Recovery must never repeat an action." />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Kills survived" value={<span className="tabular">{status.kills}</span>} />
        <Stat label="Emails sent" value={<span className="tabular">{status.emails_sent}</span>} />
        <Stat label="Reconciled after crash" value={<span className="tabular">{status.reconciled_after_crash}</span>} sub="found already sent, not resent" />
        <Stat label="Events in log" value={<span className="tabular">{status.events}</span>} />
      </div>

      <Section title="Break it" right={status.kill_mid_send_armed ? <Badge tone="bad">armed: next send dies</Badge> : null}>
        <div className="grid gap-2 md:grid-cols-2">
          <ChaosBtn busy={busy} onClick={() => fire("kill_mid_send")} title="Kill mid-send"
                    text="The next email goes out, then the agent dies before recording it. Recovery must find it in the mailbox and NOT resend." danger />
          <ChaosBtn busy={busy} onClick={() => fire("kill")} title="Kill -9 now"
                    text="Drop every in-memory structure and recover from the SQLite event log." danger />
          <ChaosBtn busy={busy} onClick={() => fire("smtp_errors", { on: true })} title="SMTP errors on"
                    text="Mail server rejects sends (Mailpit chaos). The outbox retries with backoff." />
          <ChaosBtn busy={busy} onClick={() => fire("smtp_errors", { on: false })} title="SMTP errors off" text="Back to normal." />
          <ChaosBtn busy={busy} onClick={() => fire("dup_inbound")} title="Duplicate inbound"
                    text="Deliver the last vendor email again. It must be recorded as a duplicate, not acted on twice." />
          <ChaosBtn busy={busy || status.clock_mode === "external"} onClick={() => fire("clock_jump", { days: 5 })} title="Clock jump +5 days"
                    text="The process was 'down' for 5 days. Overdue wake-ups must all fire." />
        </div>
        <div className="mt-3 space-y-2"><ErrorNote error={err} />{msg && <div className="text-sm text-ink-2">{msg}</div>}</div>
      </Section>

      {last && (
        <div className="flex items-center gap-3 rounded-lg border border-white/[0.08] bg-white/[0.03] px-4 py-3 text-sm">
          <span aria-hidden className="text-ink-2">✓</span>
          <span>Last restart recovered in <b className="tabular">{last.recovery_ms} ms</b>: replayed {last.recovery.events_replayed} events,
            reconciled <b>{last.recovery.outbox.reconciled}</b>, resent {last.recovery.outbox.resent}, {last.recovery.due_wakes} wake-ups due.</span>
        </div>
      )}

      <Section title="Invariants (checked live against the event log and the mailbox)"
               right={inv.data ? <Badge tone={inv.data.ok ? "good" : "bad"}>{inv.data.ok ? "✓ all hold" : "✗ violation"}</Badge> : null}>
        <ErrorNote error={inv.error} />
        {!inv.data && !inv.error && <div className="text-sm text-ink-2">Checking against the event log and the mailbox…</div>}
        <ul className="space-y-1.5 text-sm">
          {Object.entries(inv.data?.violations ?? {}).map(([k, v]) => (
            <li key={k} className="flex items-start gap-2">
              <span className={v.length ? "text-ink" : "text-ink-2"}>{v.length ? "✗" : "✓"}</span>
              <span>{INV_TEXT[k] ?? k}{v.length > 0 && <div className="text-xs text-ink">{v.slice(0, 3).join("; ")}</div>}</span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Restart log">
        {!status.chaos_log.length ? <Empty>No kills yet.</Empty> : (
          <table className="w-full text-xs">
            <thead><tr className="border-b border-white/[0.06]"><th className="py-1.5">Sim time</th><th>Reason</th><th className="text-right">Recovery</th><th className="text-right">Reconciled</th><th className="text-right">Resent</th></tr></thead>
            <tbody>
              {status.chaos_log.slice().reverse().map((c, i) => (
                <tr key={i} className="border-b border-white/[0.06]">
                  <td className="py-1.5 tabular">{fmtDateTime(c.sim_time)}</td><td>{c.reason}</td>
                  <td className="text-right tabular">{c.recovery_ms} ms</td>
                  <td className="text-right tabular">{c.recovery.outbox.reconciled}</td>
                  <td className="text-right tabular">{c.recovery.outbox.resent}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}

function ChaosBtn({ title, text, onClick, busy, danger }:
  { title: string; text: string; onClick: () => void; busy: boolean; danger?: boolean }) {
  return (
    <button disabled={busy} onClick={onClick}
            className={`rounded-lg border p-3 text-left transition hover:bg-white/[0.04] disabled:opacity-40 ${danger ? "border-white/20" : "border-white/10"}`}>
      <div className={`text-sm font-[510] ${danger ? "text-ink" : ""}`}>{title}</div>
      <div className="mt-1 text-xs text-ink-2">{text}</div>
    </button>
  );
}
