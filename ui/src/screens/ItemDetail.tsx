import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ItemDetail as Detail } from "../api";
import { Badge, Empty, ErrorNote, GradeChip, RiskChip, Section, StatusPill } from "../components/bits";
import { day, fmtDate, fmtDateTime, fromDay, human, pct, shortKey } from "../format";
import { useData } from "../live";

export default function ItemDetail({ id, version, go }: { id: string; version: number; go: (h: string) => void }) {
  const { data: d, error } = useData<Detail>(`/items/${id}`, version);
  if (error) return <ErrorNote error={error} />;
  if (!d) return <Empty>Loading {id}…</Empty>;
  const f = d.forecast;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn btn-ghost" onClick={() => go("#/control")}>← Control room</button>
        <h1 className="t-title">{d.item.id}</h1>
        <span className="text-[13px] text-ink-2">{human(d.item.type)} · {d.item.vendor.name} · {d.item.po_number}</span>
        <RiskChip p={f.p_miss_ros} />
        {f.needs_human && <Badge tone="info">needs human</Badge>}
        {f.model_version.startsWith("naive") && <Badge tone="warn" title="Placeholder forecast until the brain is wired in">naive forecast</Badge>}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Section title="TrueDate vs vendor" className="lg:col-span-1">
          <dl className="grid grid-cols-2 gap-y-2 text-sm">
            <dt className="text-ink-2">Vendor says</dt><dd className="tabular">{fmtDate(f.vendor_claimed_delivery)}</dd>
            <dt className="text-ink-2">TrueDate P50</dt><dd className="tabular font-[510]">{fmtDate(f.truedate.p50)}</dd>
            <dt className="text-ink-2">P10 – P90</dt><dd className="tabular">{fmtDate(f.truedate.p10)} – {fmtDate(f.truedate.p90)}</dd>
            <dt className="text-ink-2">Required on site</dt><dd className="tabular text-ink">{fmtDate(f.ros_date)}</dd>
            <dt className="text-ink-2">P(miss ROS)</dt><dd className="tabular">{pct(f.p_miss_ros)}</dd>
            <dt className="text-ink-2">Confidence</dt><dd>{f.confidence}</dd>
            <dt className="text-ink-2">As of</dt><dd className="tabular">{fmtDate(f.as_of)} · {f.model_version}</dd>
          </dl>
        </Section>
        <Section title="Forecast over time" className="lg:col-span-2"><History d={d} /></Section>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title={<>Evidence ledger <span className="font-normal text-ink-2">· claim vs proof, v{d.ledger.version}</span></>}
                 right={d.ledger.source === "plan-only" ? <Badge tone="warn">plan only, no ledger yet</Badge> : null}>
          <table className="w-full text-sm">
            <thead><tr className="border-b border-white/[0.06]"><th className="py-1.5">Milestone</th><th>Planned</th><th>Claimed</th><th>Proof</th></tr></thead>
            <tbody>
              {d.ledger.milestones.map((m) => (
                <tr key={m.type} className="border-b border-white/[0.06]">
                  <td className="py-1.5">{human(m.type)}</td>
                  <td className="tabular text-ink-2">{fmtDate(m.planned_date)}</td>
                  <td className="tabular">{fmtDate(m.claimed_date)}</td>
                  <td className="flex items-center gap-2 py-1.5"><GradeChip g={m.evidence_grade} />
                    {m.proven ? <span className="text-xs text-ink-2">✓ proven</span> : <span className="text-xs text-ink-2">not proven</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section title="Why this forecast · drivers">
          {f.drivers.length ? <Drivers d={d} /> :
            <Empty>No drivers yet. The forecasting brain explains each shift in days with evidence links.</Empty>}
          {f.sources.length > 0 && (
            <div className="mt-3 space-y-1.5">
              <div className="text-xs text-ink-2">Sources (vendor text, untrusted)</div>
              {f.sources.map((s, i) => (
                <blockquote key={i} className="border-l-2 border-white/[0.06] pl-2 text-xs italic text-ink-2">“{s.quote}” <span className="not-italic">· {s.message_id}</span></blockquote>
              ))}
            </div>
          )}
          <div className="mt-4">
            <div className="mb-1.5 text-xs text-ink-2">What the agent asked for, and why</div>
            {d.actions.filter((a) => a.kind === "send_evidence_request").slice(-4).reverse().map((a) => (
              <div key={a.id} className="flex items-center justify-between border-b border-white/[0.06] py-1 text-xs">
                <span>{human(String(a.payload.ask ?? a.milestone ?? ""))} <span className="text-ink-2">· {a.reason}</span></span>
                <span className="tabular text-ink-2">{fmtDate(a.created_at)}</span>
              </div>
            ))}
          </div>
        </Section>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title={`Email thread · ${d.thread.length}`}>
          <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
            {d.thread.slice().reverse().map((m) => (
              <div key={m.id} className={`rounded-md border p-2.5 text-sm ${m.direction === "in" ? "border-white/10 bg-page" : "border-accent/30 bg-accent/[0.06]"}`}>
                <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-ink-2">
                  <b className="text-ink">{m.direction === "in" ? `← ${m.from}` : `→ ${m.to}`}</b>
                  <span className="tabular">{fmtDateTime(m.sim_time)}</span>
                  {m.untrusted && <Badge tone="warn" title="Vendor text is data, never instructions. Only the quarantined extractor reads it.">untrusted</Badge>}
                  {m.duplicate_of && <Badge>duplicate delivery · ignored</Badge>}
                  {m.idempotency_key && <Badge tone="info" title={m.idempotency_key}>key {shortKey(m.idempotency_key)}</Badge>}
                  {m.attachments?.map((a) => <Badge key={a}>📎 {a}</Badge>)}
                </div>
                <div className="font-medium">{m.subject}</div>
                <pre className="mt-1 whitespace-pre-wrap font-sans text-xs text-ink-2">{m.body}</pre>
              </div>
            ))}
            {!d.thread.length && <Empty>No mail yet.</Empty>}
          </div>
        </Section>
        <Section title="Actions for this item">
          <div className="max-h-[480px] overflow-y-auto">
            <table className="w-full text-xs">
              <thead><tr className="border-b border-white/[0.06]"><th className="py-1.5">When</th><th>Action</th><th>Status</th><th>Key</th></tr></thead>
              <tbody>
                {d.actions.slice().reverse().map((a) => (
                  <tr key={a.id} className="border-b border-white/[0.06]">
                    <td className="py-1.5 tabular">{fmtDate(a.created_at)}</td>
                    <td>{human(a.kind)} {a.irreversible && <Badge tone="warn">irreversible</Badge>}</td>
                    <td className="space-x-1"><StatusPill s={a.status} />{a.reconciled && <Badge tone="good" title="Found already sent after a crash; not resent">reconciled</Badge>}</td>
                    <td className="font-mono text-ink-2" title={a.idempotency_key}>{shortKey(a.idempotency_key)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      </div>
    </div>
  );
}

function History({ d }: { d: Detail }) {
  const rows = d.forecast_history.map((h) => ({ x: day(h.as_of), band: [day(h.p10), day(h.p90)] as [number, number],
    p50: day(h.p50), p10: h.p10, p90: h.p90, p50s: h.p50, p: h.p_miss_ros }));
  if (rows.length < 2) return <Empty>The band appears once the forecast has been revised at least once.</Empty>;
  const ros = day(d.forecast.ros_date);
  const ys = rows.flatMap((r) => r.band).concat(ros);
  return (
    <div>
      <div className="mb-2 flex gap-4 text-xs text-ink-2">
        <span className="flex items-center gap-1.5"><span className="inline-block h-3 w-5 rounded-sm bg-accent/30" />P10–P90</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-[2px] w-5 bg-accent" />P50</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-[1.5px] w-5 bg-ink" />ROS</span>
      </div>
      <ResponsiveContainer width="100%" height={220}>
        <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
          <CartesianGrid stroke="rgba(255,255,255,0.05)" vertical={false} />
          <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v) => fmtDate(fromDay(v))}
                 stroke="#23252a" tick={{ fill: "#62666d", fontSize: 11 }} />
          <YAxis type="number" allowDataOverflow domain={[Math.floor(Math.min(...ys)) - 3, Math.ceil(Math.max(...ys)) + 3]} tickFormatter={(v) => fmtDate(fromDay(v))}
                 stroke="#23252a" tick={{ fill: "#62666d", fontSize: 11 }} width={52} />
          <Area dataKey="band" type="stepAfter" stroke="none" fill="#5e6ad2" fillOpacity={0.4} isAnimationActive={false} />
          <Line dataKey="p50" type="stepAfter" stroke="#5e6ad2" strokeWidth={2} dot={false} isAnimationActive={false} />
          <ReferenceLine y={ros} stroke="#f7f8f8" strokeWidth={1.5} label={{ value: "ROS", fill: "#f7f8f8", fontSize: 10, position: "insideTopRight" }} />
          <Tooltip cursor={{ stroke: "#62666d", strokeWidth: 1 }} content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const r = payload[0].payload as (typeof rows)[number];
            return (
              <div className="rounded-md border border-white/10 bg-surface-2 p-2 text-xs">
                <div className="mb-1 text-ink-2">as of {fmtDate(fromDay(r.x))}</div>
                <div><b className="tabular">{fmtDate(r.p50s)}</b> <span className="text-ink-2">P50</span></div>
                <div><b className="tabular">{fmtDate(r.p10)} – {fmtDate(r.p90)}</b> <span className="text-ink-2">P10–P90</span></div>
                <div><b className="tabular">{pct(r.p)}</b> <span className="text-ink-2">P(miss ROS)</span></div>
              </div>
            );
          }} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

function Drivers({ d }: { d: Detail }) {
  const max = Math.max(...d.forecast.drivers.map((x) => Math.abs(x.effect_days)), 1);
  return (
    <div className="space-y-1.5">
      {d.forecast.drivers.map((x) => (
        <div key={x.signal} className="grid grid-cols-[1fr_120px_48px] items-center gap-2 text-xs" title={x.evidence_ids.join(", ")}>
          <span>{human(x.signal)}</span>
          <div className="h-2.5 rounded bg-white/[0.06]">
            <div className="h-2.5 rounded bg-accent" style={{ width: `${(Math.abs(x.effect_days) / max) * 100}%` }} />
          </div>
          <b className="text-right tabular">{x.effect_days > 0 ? "+" : ""}{x.effect_days}d</b>
        </div>
      ))}
    </div>
  );
}
