import { useState } from "react";
import { post, type ItemRow, type Status } from "../api";
import { Badge, Callout, Empty, ErrorNote, PageHeader, RiskChip, Stat } from "../components/bits";
import { makeScale, TimelineAxis, TimelineLegend, TimelineRow } from "../components/Timeline";
import { useWidth } from "../components/useWidth";
import { daysBetween, fmtDate, human } from "../format";
import { useData } from "../live";

export default function ControlRoom({ status, version, go, refresh }:
  { status: Status | null; version: number; go: (h: string) => void; refresh: () => void }) {
  const { data: rows, error } = useData<ItemRow[]>(status?.job_id ? "/items" : null, version);
  const [ref, width] = useWidth<HTMLDivElement>(560);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!status) return <Empty>Connecting to the TrueDate API…</Empty>;
  if (!status.job_id) return <Empty>No job running. <button className="btn btn-primary ml-2" onClick={() => go("#/intake")}>Start one</button></Empty>;

  const today = status.sim_time.slice(0, 10);
  const items = rows ?? [];
  const scale = items.length ? makeScale(items, today, width) : null;
  const late = items.filter((r) => r.truedate.p50 > r.ros_date);
  const worst = late.sort((a, b) => daysBetween(b.ros_date, b.truedate.p50) - daysBetween(a.ros_date, a.truedate.p50))[0];
  const atRisk = items.filter((r) => r.p_miss_ros >= 0.6).length;
  const naive = items.some((r) => r.model_version.startsWith("naive"));

  const advance = async (days: number) => {
    setBusy(true); setErr(null);
    try { await post("/sim/advance", { days }); refresh(); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };

  return (
    <div>
      <PageHeader title="Control room"
        sub={<>{status.project.name} · {items.length} long-lead items · energization {fmtDate(status.project.energization)}</>}
        right={
          <div className="flex items-center gap-2">
            {naive && <Badge tone="warn" title="Forecasts come from the runtime probe until the brain is wired in">Naive forecasts</Badge>}
            <span className="t-caption mr-1">Time-warp</span>
            {[1, 7, 14].map((d) => (
              <button key={d} className="btn" disabled={busy || status.clock_mode === "external"}
                      title={status.clock_mode === "external" ? "ProcureSim drives the clock" : `Advance ${d} sim-days`}
                      onClick={() => advance(d)}>+{d}d</button>
            ))}
          </div>
        } />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Sim date" value={<span className="tabular">{fmtDate(status.sim_time)}</span>}
              sub={status.clock_mode === "external" ? "Clock driven by ProcureSim" : "Internal clock"} />
        <Stat label="Energization" value={fmtDate(status.project.energization)} sub={status.project.name} />
        <Stat label="Items at risk" value={<span className="tabular">{atRisk}<span className="text-ink-2"> / {items.length}</span></span>}
              sub="P(miss ROS) ≥ 60%" />
        <Stat label="Approvals waiting" value={<span className="tabular">{status.pending_approvals}</span>}
              sub={status.pending_approvals ? <button className="link" onClick={() => go("#/approvals")}>Review →</button> : "None"} />
      </div>

      {worst && (
        <div className="mt-6">
          <Callout icon="▲" strong>
            <b className="text-ink">{late.length} item{late.length > 1 ? "s" : ""}</b> forecast to land after the required-on-site date.
            Worst is <b className="text-ink">{worst.id}</b>: P50 {fmtDate(worst.truedate.p50)}, {daysBetween(worst.ros_date, worst.truedate.p50)} days
            after ROS {fmtDate(worst.ros_date)}. Energization {fmtDate(status.project.energization)} depends on it.
          </Callout>
        </div>
      )}

      <div className="card mt-6 px-4 pt-3 pb-2">
        <div className="mb-2 flex min-h-7 items-center justify-between gap-3">
          <h2 className="t-heading">Vendor claim vs TrueDate</h2>
          <TimelineLegend />
        </div>
        <ErrorNote error={error ?? err} />
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-white/[0.06]">
              <th className="w-48 py-2.5">Item</th><th className="w-40">Risk</th>
              <th><div ref={ref}>{scale && <TimelineAxis scale={scale} width={width} />}</div></th>
              <th className="w-28 text-right">Vendor vs P50</th>
            </tr>
          </thead>
          <tbody>
            {scale && items.map((r) => {
              const gap = r.vendor_claimed_delivery ? daysBetween(r.vendor_claimed_delivery, r.truedate.p50) : null;
              return (
                <tr key={r.id} className="cursor-pointer border-b border-white/[0.06] last:border-0 hover:bg-white/[0.03]"
                    onClick={() => go(`#/item/${r.id}`)}>
                  <td className="py-3">
                    <div className="font-[510] text-ink">{r.id}</div>
                    <div className="t-caption mt-0.5">{human(r.type)} · {r.vendor}</div>
                    {(r.pending_approvals > 0 || r.security_flags > 0 || r.needs_human) && (
                      <div className="mt-1.5 flex gap-1">
                        {r.pending_approvals > 0 && <Badge tone="warn">◇ Approval</Badge>}
                        {r.security_flags > 0 && <Badge tone="bad">⚑ Security flag</Badge>}
                        {r.needs_human && <Badge>Needs human</Badge>}
                      </div>
                    )}
                  </td>
                  <td><RiskChip p={r.p_miss_ros} /></td>
                  <td><TimelineRow row={r} scale={scale} width={width} today={today} /></td>
                  <td className="text-right tabular">
                    {gap === null ? <span className="text-faint">—</span> : gap === 0 ? <span className="text-ink-2">same</span>
                      : <span className={gap > 0 ? "font-[510] text-ink" : "text-ink-2"}>{gap > 0 ? "+" : ""}{gap}d</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!items.length && <Empty>Loading items…</Empty>}
      </div>
    </div>
  );
}
