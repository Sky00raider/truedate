import type { ReactNode } from "react";
import { pct } from "../format";

/** Status = color + icon + label, never color alone. */
export function RiskChip({ p }: { p: number }) {
  const [cls, icon, label] =
    p >= 0.6 ? ["bg-critical/15 text-[#ff9b9b] border-critical/50", "▲", "High risk"]
    : p >= 0.3 ? ["bg-warning/10 text-warning border-warning/40", "●", "Watch"]
    : ["bg-good/10 text-[#53c556] border-good/40", "✓", "On track"];
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs tabular ${cls}`}
          title={`Probability of missing the required-on-site date: ${pct(p)}`}>
      <span aria-hidden>{icon}</span>{label} <b className="font-semibold">{pct(p)}</b>
    </span>
  );
}

const GRADE_TEXT = ["E0 nothing", "E1 vague claim", "E2 specific claim", "E3 vendor document", "E4 hard proof"];
export function GradeChip({ g }: { g: number }) {
  const cls = g >= 3 ? "border-good/50 text-[#53c556]" : g === 2 ? "border-series-1/50 text-[#84b9f3]"
    : g === 1 ? "border-warning/40 text-warning" : "border-line text-ink-2";
  return <span className={`rounded border px-1.5 py-0.5 text-[11px] ${cls}`} title={GRADE_TEXT[g]}>E{g}</span>;
}

export function StatusPill({ s }: { s: string }) {
  const map: Record<string, string> = {
    confirmed: "text-[#53c556] border-good/40", pending: "text-[#84b9f3] border-series-1/40",
    dispatching: "text-warning border-warning/40", awaiting_approval: "text-warning border-warning/40",
    failed_retryable: "text-serious border-serious/40", failed_final: "text-[#ff9b9b] border-critical/50",
    cancelled: "text-ink-2 border-line", approved: "text-[#53c556] border-good/40",
    rejected: "text-ink-2 border-line", invalidated: "text-serious border-serious/40",
    expired: "text-ink-2 border-line",
  };
  return <span className={`rounded border px-1.5 py-0.5 text-[11px] whitespace-nowrap ${map[s] ?? "border-line"}`}>
    {s.replace(/_/g, " ")}</span>;
}

export function Badge({ children, tone = "neutral", title }: { children: ReactNode; tone?: string; title?: string }) {
  const cls = tone === "good" ? "border-good/40 text-[#53c556]" : tone === "warn" ? "border-warning/40 text-warning"
    : tone === "bad" ? "border-critical/50 text-[#ff9b9b]" : tone === "info" ? "border-series-1/40 text-[#84b9f3]"
    : "border-line text-ink-2";
  return <span title={title} className={`rounded border px-1.5 py-0.5 text-[11px] whitespace-nowrap ${cls}`}>{children}</span>;
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs text-ink-2">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-ink-2">{sub}</div>}
    </div>
  );
}

export function Section({ title, right, children, className = "" }:
  { title: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card p-4 ${className}`}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">{title}</h2>{right}
      </div>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-8 text-center text-sm text-ink-2">{children}</div>;
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="rounded-md border border-critical/50 bg-critical/10 px-3 py-2 text-sm text-[#ffb3b3]">{error}</div>;
}
