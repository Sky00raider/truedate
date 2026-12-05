import { useState } from "react";
import type { Action, EventRow, Status } from "../api";
import { Badge, Empty, ErrorNote, PageHeader, Section, StatusPill } from "../components/bits";
import { fmtDateTime, human, shortKey } from "../format";
import { useData } from "../live";

const TYPES = ["", "ActionProposed", "ActionDispatched", "ActionConfirmed", "ActionFailed", "ToolCallFailed",
  "ApprovalRequested", "ApprovalDecided", "ApprovalInvalidated", "InboundReceived", "ForecastComputed",
  "DecisionMade", "SecurityFlagged", "SpecialistCalled", "WakeScheduled", "WokeUp", "JobCreated", "PlanConfirmed"];

export default function ActionLog({ version, status: st }: { version: number; status: Status | null }) {
  const [tab, setTab] = useState<"actions" | "events">("actions");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const acts = useData<Action[]>(`/actions${status ? `?status=${status}` : ""}`, version);
  // newest 400: unfiltered, start 400 back from the head; filtered, fetch wide and keep the tail
  const head = st?.events ?? 0;
  const evPath = st ? (type ? `/events?limit=2000&after=0&type=${type}` : `/events?limit=400&after=${Math.max(0, head - 400)}`) : null;
  const evs = useData<EventRow[]>(evPath, version);

  return (
    <div className="space-y-6">
      <PageHeader title="Action log" sub="Every side effect with its idempotency key, and the append-only event log behind it." />
      <div className="flex flex-wrap items-center gap-2">
        <button className={`btn ${tab === "actions" ? "btn-primary" : ""}`} onClick={() => setTab("actions")}>Actions (outbox)</button>
        <button className={`btn ${tab === "events" ? "btn-primary" : ""}`} onClick={() => setTab("events")}>Event log</button>
        {tab === "actions" ? (
          <select value={status} onChange={(e) => setStatus(e.target.value)} className="btn">
            {["", "confirmed", "pending", "dispatching", "awaiting_approval", "failed_retryable", "failed_final", "cancelled"]
              .map((s) => <option key={s} value={s}>{s ? human(s) : "all statuses"}</option>)}
          </select>
        ) : (
          <select value={type} onChange={(e) => setType(e.target.value)} className="btn">
            {TYPES.map((t) => <option key={t} value={t}>{t || "all event types"}</option>)}
          </select>
        )}
      </div>
      <ErrorNote error={acts.error ?? evs.error} />

      {tab === "actions" ? (
        <Section title="Every side effect, with its idempotency key">
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead><tr className="border-b border-white/[0.06]"><th className="py-1.5">Created (sim)</th><th>Item</th><th>Action</th>
                <th>Status</th><th>Attempts</th><th>Idempotency key</th><th>Effect</th><th>Reason</th></tr></thead>
              <tbody>
                {(acts.data ?? []).slice(0, 400).map((a) => (
                  <tr key={a.id} className="border-b border-white/[0.06]">
                    <td className="py-1.5 tabular">{fmtDateTime(a.created_at)}</td>
                    <td>{a.item_id}</td>
                    <td>{human(a.kind)} {a.irreversible && <Badge tone="warn">irreversible</Badge>}</td>
                    <td className="space-x-1"><StatusPill s={a.status} />
                      {a.reconciled && <Badge tone="good" title="Crash after send: found in the mailbox by key, not resent">dedup hit · reconciled</Badge>}</td>
                    <td className="tabular">{a.attempts}{a.last_error && <span className="ml-1 text-ink" title={a.last_error}>⚠</span>}</td>
                    <td className="font-mono text-ink-2" title={a.idempotency_key}>{shortKey(a.idempotency_key)}</td>
                    <td>{a.effect ?? "—"}</td>
                    <td className="max-w-64 truncate text-ink-2" title={a.reason}>{a.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!acts.data ? <Empty>Loading actions…</Empty> : acts.data.length === 0 && <Empty>No actions yet.</Empty>}
          </div>
        </Section>
      ) : (
        <Section title="Append-only event log (newest first)">
          <div className="overflow-x-auto">
            <table className="w-full text-[13px]">
              <thead><tr className="border-b border-white/[0.06]"><th className="py-1.5">#</th><th>Sim time</th><th>Type</th><th>Stream</th>
                <th>LLM</th><th className="text-right">Cost</th><th className="text-right">Latency</th><th>Payload</th></tr></thead>
              <tbody>
                {(evs.data ?? []).slice(-400).reverse().map((e) => (
                  <tr key={e.event_id} className="border-b border-white/[0.06] align-top">
                    <td className="py-1.5 tabular text-ink-2">{e.seq}</td>
                    <td className="tabular">{fmtDateTime(e.sim_time)}</td>
                    <td>{e.type}</td>
                    <td className="text-ink-2">{e.stream}</td>
                    <td>{e.llm?.model ?? "—"}</td>
                    <td className="text-right tabular">{e.llm ? `$${e.llm.cost_usd.toFixed(4)}` : ""}</td>
                    <td className="text-right tabular">{e.llm ? `${e.llm.latency_ms} ms` : ""}</td>
                    <td className="max-w-md truncate font-mono text-ink-2" title={JSON.stringify(e.payload)}>{JSON.stringify(e.payload)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!evs.data ? <Empty>Loading events…</Empty> : evs.data.length === 0 && <Empty>No events match.</Empty>}
          </div>
        </Section>
      )}
    </div>
  );
}
