import { useState } from "react";
import type { ItemRow } from "../api";
import { day, fmtDate, fromDay, pct } from "../format";

/**
 * Shared date scale for every item row in the control room.
 * Marks per row: TrueDate band P10-P90 (shaded, series-1), P50 tick (series-1),
 * vendor-claimed date (dashed, secondary ink), ROS (critical, labelled), today (hairline).
 */
export type Scale = { lo: number; hi: number; x: (iso: string) => number; ticks: number[] };

export function makeScale(rows: ItemRow[], today: string, width: number): Scale {
  const ds = rows.flatMap((r) => [r.truedate.p10, r.truedate.p90, r.ros_date, r.vendor_claimed_delivery ?? r.ros_date])
    .concat(today).map(day);
  const lo = Math.floor(Math.min(...ds)) - 5;
  const hi = Math.ceil(Math.max(...ds)) + 7;
  const x = (iso: string) => ((day(iso) - lo) / (hi - lo)) * width;
  const ticks: number[] = [];
  const start = new Date(lo * 86_400_000);
  const d = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 1));
  while (d.getTime() / 86_400_000 <= hi) {
    ticks.push(d.getTime() / 86_400_000);
    d.setUTCMonth(d.getUTCMonth() + 1);
  }
  return { lo, hi, x, ticks };
}

export function TimelineAxis({ scale, width }: { scale: Scale; width: number }) {
  return (
    <svg width={width} height={18} className="block overflow-visible" aria-hidden>
      {scale.ticks.map((t) => {
        const x = ((t - scale.lo) / (scale.hi - scale.lo)) * width;
        return <text key={t} x={x} y={12} fontSize={11} fill="#62666d" textAnchor="middle" className="tabular">
          {fmtDate(fromDay(t))}</text>;
      })}
    </svg>
  );
}

export function TimelineRow({ row, scale, width, today }: { row: ItemRow; scale: Scale; width: number; today: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const H = 34, cy = H / 2;
  const { p10, p50, p90 } = row.truedate;
  const claim = row.vendor_claimed_delivery;
  const bx = scale.x(p10), bw = Math.max(4, scale.x(p90) - bx);
  return (
    <div className="relative" onMouseLeave={() => setHover(null)}>
      <svg width={width} height={H} className="block overflow-visible"
           onMouseMove={(e) => setHover(e.clientX - e.currentTarget.getBoundingClientRect().left)}
           role="img" aria-label={`${row.id}: vendor says ${fmtDate(claim)}, TrueDate ${fmtDate(p10)} to ${fmtDate(p90)}, median ${fmtDate(p50)}, needed on site ${fmtDate(row.ros_date)}`}>
        {scale.ticks.map((t) => {
          const x = ((t - scale.lo) / (scale.hi - scale.lo)) * width;
          return <line key={t} x1={x} x2={x} y1={0} y2={H} stroke="rgba(255,255,255,0.05)" strokeWidth={1} />;
        })}
        <line x1={scale.x(today)} x2={scale.x(today)} y1={0} y2={H} stroke="#62666d" strokeWidth={1} strokeDasharray="1 3" />
        <rect x={bx} y={cy - 7} width={bw} height={14} rx={4} fill="#5e6ad2" fillOpacity={0.45} />
        <line x1={scale.x(p50)} x2={scale.x(p50)} y1={cy - 11} y2={cy + 11} stroke="#5e6ad2" strokeWidth={3} strokeLinecap="round" />
        {claim && <line x1={scale.x(claim)} x2={scale.x(claim)} y1={cy - 12} y2={cy + 12}
                        stroke="#8a8f98" strokeWidth={2} strokeDasharray="3 3" />}
        <line x1={scale.x(row.ros_date)} x2={scale.x(row.ros_date)} y1={2} y2={H - 2} stroke="#f7f8f8" strokeWidth={1.5} />
        <text x={scale.x(row.ros_date) + 4} y={10} fontSize={10} fontWeight={510} fill="#f7f8f8">ROS</text>
      </svg>
      {hover !== null && (
        <div className="pointer-events-none absolute z-50 w-60 rounded-lg border border-white/[0.08] bg-surface-2 p-3 text-xs shadow-[rgba(0,0,0,0.6)_0_0_0_1px,rgba(0,0,0,0.3)_0_8px_16px]"
             style={{ left: Math.min(Math.max(hover + 12, 0), width - 200), top: H + 4 }}>
          <div className="mb-2 text-[13px] font-[510] text-ink">{row.id} · {row.vendor}</div>
          <TipRow k="TrueDate P50" v={fmtDate(p50)} mark={<span className="inline-block h-3 w-[3px] rounded bg-accent" />} />
          <TipRow k="P10 to P90" v={`${fmtDate(p10)} – ${fmtDate(p90)}`} mark={<span className="inline-block h-2.5 w-3 rounded-sm bg-accent/45" />} />
          <TipRow k="Vendor says" v={fmtDate(claim)} mark={<span className="inline-block h-3 w-0 border-l-2 border-dashed border-ink-2" />} />
          <TipRow k="Required on site" v={fmtDate(row.ros_date)} mark={<span className="inline-block h-3 w-[1.5px] bg-ink" />} />
          <TipRow k="P(miss ROS)" v={pct(row.p_miss_ros)} />
        </div>
      )}
    </div>
  );
}

function TipRow({ k, v, mark }: { k: string; v: string; mark?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-0.5">
      <span className="flex items-center gap-2 text-ink-2"><span className="w-3">{mark}</span>{k}</span>
      <b className="tabular text-ink">{v}</b>
    </div>
  );
}

export function TimelineLegend() {
  return (
    <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2">
      <span className="flex items-center gap-1.5"><span className="inline-block h-3 w-5 rounded-[3px] bg-accent/45" />TrueDate P10–P90</span>
      <span className="flex items-center gap-1.5"><span className="inline-block h-3.5 w-[3px] rounded bg-accent" />P50</span>
      <span className="flex items-center gap-1.5"><span className="inline-block h-3.5 w-0 border-l-2 border-dashed border-ink-2" />Vendor says</span>
      <span className="flex items-center gap-1.5"><span className="inline-block h-3.5 w-[1.5px] bg-ink" />ROS (required on site)</span>
      <span className="flex items-center gap-1.5"><span className="inline-block h-3.5 w-0 border-l border-dotted border-faint" />Today</span>
    </div>
  );
}
