import type { ReactNode } from "react";
import { pct } from "../format";

/**
 * Status without a color ramp: brightness + icon + label.
 * High risk = inverted white pill (the loudest thing on screen), watch = raised pill, on track = quiet text.
 */
export function RiskChip({ p }: { p: number }) {
  const title = `Probability of missing the required-on-site date: ${pct(p)}`;
  if (p >= 0.6)
    return <span title={title} className="inline-flex h-[22px] items-center gap-1.5 rounded-full bg-white px-2.5 text-xs font-[510] text-page tabular">
      <span aria-hidden className="text-[10px]">▲</span>High risk {pct(p)}</span>;
  if (p >= 0.3)
    return <span title={title} className="inline-flex h-[22px] items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.07] px-2.5 text-xs font-[510] text-body tabular">
      <span aria-hidden className="text-[9px]">●</span>Watch {pct(p)}</span>;
  return <span title={title} className="inline-flex h-[22px] items-center gap-1.5 rounded-full px-2.5 text-xs font-[510] text-ink-2 tabular">
    <span aria-hidden>✓</span>On track {pct(p)}</span>;
}

const GRADE_TEXT = ["E0 nothing", "E1 vague claim", "E2 specific claim", "E3 vendor document", "E4 hard proof"];
/** Evidence grade: more proof = brighter. E3+ (proof) is filled. */
export function GradeChip({ g }: { g: number }) {
  const cls = g >= 3 ? "bg-white text-page border-white" : g === 2 ? "border-white/20 text-ink bg-white/[0.07]"
    : g === 1 ? "border-white/10 text-body" : "border-white/[0.06] text-faint";
  return <span className={`inline-flex h-5 items-center rounded-[4px] border px-1.5 text-[11px] font-[510] ${cls}`} title={GRADE_TEXT[g]}>E{g}</span>;
}

const STATUS: Record<string, [string, string]> = {
  confirmed: ["✓", "text-ink-2"], approved: ["✓", "text-ink"], pending: ["○", "text-body"],
  dispatching: ["◐", "text-ink"], awaiting_approval: ["◇", "text-ink"], failed_retryable: ["↻", "text-body"],
  failed_final: ["✕", "text-ink"], cancelled: ["–", "text-faint"], rejected: ["✕", "text-ink-2"],
  invalidated: ["⟲", "text-ink"], expired: ["–", "text-faint"],
};
export function StatusPill({ s }: { s: string }) {
  const [icon, cls] = STATUS[s] ?? ["·", "text-ink-2"];
  return <span className={`inline-flex items-center gap-1 whitespace-nowrap text-xs font-[510] ${cls}`}>
    <span aria-hidden className="w-3 text-center">{icon}</span>{s.replace(/_/g, " ")}</span>;
}

/** Small badge. tone only changes brightness: bad/warn = brighter + border, good/neutral = quiet, info = accent. */
export function Badge({ children, tone = "neutral", title }: { children: ReactNode; tone?: string; title?: string }) {
  const cls = tone === "bad" ? "border-white/30 text-ink bg-white/[0.1]"
    : tone === "warn" ? "border-white/[0.12] text-body bg-white/[0.07]"
    : tone === "info" ? "border-accent/40 text-link bg-accent/10"
    : tone === "good" ? "border-white/[0.08] text-ink-2 bg-white/[0.03]"
    : "border-white/[0.08] text-ink-2 bg-white/[0.05]";
  return <span title={title} className={`inline-flex h-5 items-center whitespace-nowrap rounded-[4px] border px-1.5 text-[11px] font-[510] ${cls}`}>{children}</span>;
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card px-4 pt-3 pb-4">
      <div className="t-caption">{label}</div>
      <div className="t-value mt-2">{value}</div>
      {sub && <div className="t-caption mt-1.5">{sub}</div>}
    </div>
  );
}

export function Section({ title, right, children, className = "" }:
  { title: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card px-4 pt-3 pb-4 ${className}`}>
      <div className="mb-3 flex min-h-7 items-center justify-between gap-3">
        <h2 className="t-heading">{title}</h2>{right}
      </div>
      {children}
    </section>
  );
}

export function PageHeader({ title, sub, right }: { title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="t-title">{title}</h1>
        {sub && <div className="mt-1 text-[13px] text-ink-2">{sub}</div>}
      </div>
      {right}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-10 text-center text-[13px] text-ink-2">{children}</div>;
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="flex items-center gap-2 rounded-md border border-white/20 bg-white/[0.06] px-3 py-2 text-[13px] text-ink">
    <span aria-hidden>⚠</span>{error}</div>;
}

/** Callout: a monochrome banner whose weight (not hue) says how important it is. */
export function Callout({ icon, children, strong }: { icon: string; children: ReactNode; strong?: boolean }) {
  return (
    <div className={`flex items-center gap-3 rounded-[9px] border px-4 py-3 text-[13px] ${strong ? "border-white/20 bg-white/[0.06] text-ink" : "border-white/[0.08] bg-white/[0.03] text-body"}`}>
      <span aria-hidden className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] ${strong ? "bg-white text-page" : "bg-white/10 text-ink"}`}>{icon}</span>
      <span>{children}</span>
    </div>
  );
}
