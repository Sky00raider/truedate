import { useState } from "react";
import { post, type ItemRow, type Status } from "../api";
import { Badge, Empty, ErrorNote, RiskChip, Stat } from "../components/bits";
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
  if (!status.job_id) return <Empty>No job running. <button className="btn ml-2" onClick={() => go("#/intake")}>Start one</button></Empty>;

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
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Sim date" value={<span className="tabular">{fmtDate(status.sim_time)}</span>}
              sub={status.clock_mode === "external" ? "clock driven by ProcureSim" : "time-warp below"} />
        <Stat label="Energization" value={fmtDate(status.project.energization)} sub={status.project.name} />
        <Stat label="Items at risk (≥60%)" value={<span className="tabular">{atRisk} / {items.length}</span>} />
        <Stat label="Approvals waiting" value={<span className="tabular">{status.pending_approvals}</span>}
              sub={status.pending_approvals ? <button className="underline" onClick={() => go("#/approvals")}>review →</button> : "none"} />
      </div>

      {worst && (
        <div className="flex items-center gap-3 rounded-lg border border-critical/50 bg-critical/10 px-4 py-3 text-sm">
          <span aria-hidden className="text-[#ff9b9b]">▲</span>
          <span><b>{late.length} item{late.length > 1 ? "s" : ""}</b> forecast to land after the required-on-site date.
            Worst: <b>{worst.id}</b> P50 {fmtDate(worst.truedate.p50)}, {daysBetween(worst.ros_date, worst.truedate.p50)} days after
            ROS {fmtDate(worst.ros_date)}. Energization {fmtDate(status.project.energization)} depends on it.</span>
        </div>
      )}

      <div className="card p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <TimelineLegend />
          <div className="flex items-center gap-2">
            {naive && <Badge tone="warn" title="Forecasts come from the runtime probe until the brain is wired in">naive forecasts</Badge>}
            <span className="text-xs text-ink-2">Time-warp</span>
            {[1, 7, 14].map((d) => (
              <button key={d} className="btn" disabled={busy || status.clock_mode === "external"} onClick={() => advance(d)}>+{d}d</button>
            ))}
          </div>
        </div>
        <ErrorNote error={error ?? err} />
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-line">
              <th className="w-44 py-2">Item</th><th className="w-36">Risk</th>
              <th><div ref={ref}>{scale && <TimelineAxis scale={scale} width={width} />}</div></th>
              <th className="w-28 text-right">Vendor vs P50</th>
            </tr>
          </thead>
          <tbody>
            {scale && items.map((r) => {
              const gap = r.vendor_claimed_delivery ? daysBetween(r.vendor_claimed_delivery, r.truedate.p50) : null;
              return (
                <tr key={r.id} className="cursor-pointer border-b border-line/60 hover:bg-white/[0.03]"
                    onClick={() => go(`#/item/${r.id}`)}>
                  <td className="py-2">
                    <div className="font-semibold">{r.id}</div>
                    <div className="text-xs text-ink-2">{human(r.type)} · {r.vendor}</div>
                    <div className="mt-1 flex gap-1">
                      {r.pending_approvals > 0 && <Badge tone="warn">approval</Badge>}
                      {r.security_flags > 0 && <Badge tone="bad">security flag</Badge>}
                      {r.needs_human && <Badge tone="info">needs human</Badge>}
                    </div>
                  </td>
                  <td><RiskChip p={r.p_miss_ros} /></td>
                  <td><TimelineRow row={r} scale={scale} width={width} today={today} /></td>
                  <td className="text-right tabular">
                    {gap === null ? "—" : gap === 0 ? "same" : <span className={gap > 0 ? "text-serious" : "text-[#53c556]"}>{gap > 0 ? "+" : ""}{gap}d</span>}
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
