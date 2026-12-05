import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty, ErrorNote, Section, Stat } from "../components/bits";
import { PageHeader } from "../components/bits";
import { useData } from "../live";

type Bench = {
  table_md: string | null;
  chaos: { scenarios: number; kills: number; emails_sent: number; reconciled_after_crash: number;
           duplicate_effects: number; runs_with_violations: number } | null;
};

function parseMd(md: string): string[][] {
  return md.split("\n").filter((l) => l.startsWith("|") && !/^\|\s*-/.test(l))
    .map((l) => l.split("|").slice(1, -1).map((c) => c.trim()));
}

export default function BenchScreen({ version }: { version: number }) {
  const { data, error } = useData<Bench>("/bench/latest", version);
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Empty>Loading…</Empty>;
  const rows = data.table_md ? parseMd(data.table_md) : [];
  const [head, ...body] = rows;
  const dupRow = body.find((r) => r[0].startsWith("Duplicate vendor emails"));
  const dups = head && dupRow ? head.slice(1).map((agent, i) => ({ agent, dups: Number(dupRow[i + 1]) })) : [];
  if (data.chaos) dups.unshift({ agent: "TrueDate (chaos run)", dups: data.chaos.duplicate_effects });

  return (
    <div className="space-y-6">
      <PageHeader title="Benchmark" sub="TrueDate vs baselines on held-out ProcureSim scenarios." />
      {data.chaos && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label="Chaos scenarios" value={<span className="tabular">{data.chaos.scenarios}</span>} />
          <Stat label="Random kills" value={<span className="tabular">{data.chaos.kills.toLocaleString()}</span>} />
          <Stat label="Duplicate emails" value={<span className="tabular">{data.chaos.duplicate_effects}</span>}
                sub={`across ${data.chaos.emails_sent.toLocaleString()} sends`} />
          <Stat label="Invariant violations" value={<span className="tabular">{data.chaos.runs_with_violations}</span>} />
        </div>
      )}
      {dups.length > 0 && (
        <Section title="Duplicate vendor emails under crashes (lower is better)">
          <ResponsiveContainer width="100%" height={60 + dups.length * 36}>
            <BarChart data={dups} layout="vertical" margin={{ left: 8, right: 48 }}>
              <CartesianGrid stroke="rgba(255,255,255,0.05)" horizontal={false} />
              <XAxis type="number" stroke="#23252a" tick={{ fill: "#62666d", fontSize: 11 }} allowDecimals={false} />
              <YAxis type="category" dataKey="agent" width={170} stroke="#23252a" tick={{ fill: "#d0d6e0", fontSize: 12 }} />
              <Tooltip cursor={{ fill: "rgba(255,255,255,0.03)" }} contentStyle={{ background: "#161718", border: "1px solid rgba(255,255,255,0.08)", borderRadius: 8, fontSize: 12 }}
                       formatter={(v) => [v, "duplicate emails"]} />
              <Bar dataKey="dups" fill="#5e6ad2" radius={[0, 4, 4, 0]} barSize={18} minPointSize={3} isAnimationActive={false}>
                <LabelList dataKey="dups" position="right" fill="#d0d6e0" fontSize={12} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div className="text-xs text-ink-2">Chaos run and baselines use different fault settings; see the table for the like-for-like benchmark.</div>
        </Section>
      )}
      <Section title="Benchmark on held-out test scenarios">
        {!head ? <Empty>No benchmark yet. Run <code>make bench-all</code>.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-white/[0.06]">{head.map((h) => <th key={h} className="py-2 pr-4">{h}</th>)}</tr></thead>
              <tbody>{body.map((r) => (
                <tr key={r[0]} className="border-b border-white/[0.06]">{r.map((c, i) => <td key={i} className={`py-1.5 pr-4 ${i ? "tabular" : ""}`}>{c}</td>)}</tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <div className="mt-3 text-xs text-ink-2">Simulated vendors (ProcureSim). Truth timelines are synthetic; results show behaviour on these patterns, not field accuracy.</div>
      </Section>
    </div>
  );
}
