const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const day = (iso: string) => Date.parse(iso.slice(0, 10) + "T00:00:00Z") / 86_400_000;
export const fromDay = (d: number) => new Date(d * 86_400_000).toISOString().slice(0, 10);

export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}`;
}
export const fmtDateTime = (iso?: string | null) => (iso ? `${fmtDate(iso)} ${iso.slice(11, 16)}` : "—");
export const pct = (x: number) => `${Math.round(x * 100)}%`;
export const daysBetween = (a: string, b: string) => Math.round(day(b) - day(a));
export const human = (s: string) => s.replace(/_/g, " ");
export const shortKey = (k: string) => (k ? `${k.slice(0, 8)}…` : "—");
