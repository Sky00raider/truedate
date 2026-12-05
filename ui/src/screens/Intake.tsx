import { useState } from "react";
import { post, type Plan, type Status } from "../api";
import { Badge, ErrorNote, PageHeader, Section } from "../components/bits";
import { fmtDate, human } from "../format";

const EXAMPLE = "Keep the switchgear, UPS, generators and transformer for Data Hall 2 on track for " +
  "energization on Jun 1. Chase vendors and flag risks.";

export default function Intake({ status, go, refresh }:
  { status: Status | null; go: (h: string) => void; refresh: () => void }) {
  const [text, setText] = useState(EXAMPLE);
  const [plan, setPlan] = useState<{ job_id: string; plan: Plan } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const propose = async () => {
    setBusy(true); setError(null);
    try { setPlan(await post("/jobs", { text })); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const confirm = async () => {
    if (!plan) return;
    setBusy(true); setError(null);
    try { await post(`/jobs/${plan.job_id}/confirm`); refresh(); go("#/control"); }
    catch (e) { setError((e as Error).message); }
    setBusy(false);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader title="New expediting job" sub="Describe the job in plain English. TrueDate proposes a plan; nothing runs until you confirm." />
      {status?.job_id && (
        <div className="card flex items-center justify-between px-4 py-3 text-[13px]">
          <span>Job <b>{status.job_id}</b> is running for {status.project.name}.</span>
          <button className="btn" onClick={() => go("#/control")}>Open control room →</button>
        </div>
      )}
      <Section title="What should TrueDate expedite?">
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3}
                  className="input w-full resize-y p-4 text-[15px] leading-relaxed" />
        <div className="mt-3 flex items-center gap-3">
          <button className="btn btn-primary" disabled={busy || !text.trim()} onClick={propose}>Propose plan</button>
          <span className="t-caption">TrueDate proposes items, milestones and a check-in cadence.</span>
        </div>
        <div className="mt-3"><ErrorNote error={error} /></div>
      </Section>

      {plan && (
        <Section title={<>Proposed plan <span className="ml-2 font-normal text-ink-2">{plan.job_id}</span></>}
                 right={<Badge tone="info" title="register-lookup = deterministic fallback until the LLM planner lands">planner: {plan.plan.planner}</Badge>}>
          <div className="mb-3 text-sm text-ink-2">
            {plan.plan.project.name} · energization <b className="text-ink">{fmtDate(plan.plan.project.energization)}</b> ·
            check-ins every {plan.plan.cadence.high_risk_days} sim-days when at risk, {plan.plan.cadence.low_risk_days} otherwise
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-white/[0.06]">
                <th className="py-2 pr-3">Item</th><th className="pr-3">Vendor</th><th className="pr-3">PO</th>
                <th className="pr-3">Needed on site</th><th className="pr-3">Vendor plan: delivery</th><th>Milestone ladder</th>
              </tr></thead>
              <tbody>
                {plan.plan.items.map((it) => (
                  <tr key={it.id} className="border-b border-white/[0.06] align-top">
                    <td className="py-2.5 pr-3"><b className="text-ink">{it.id}</b><div className="text-xs text-ink-2">{human(it.type)}</div></td>
                    <td className="pr-3">{it.vendor}<div className="text-xs text-ink-2">{it.vendor_email}</div></td>
                    <td className="pr-3 tabular">{it.po_number}</td>
                    <td className="pr-3 tabular">{fmtDate(it.ros_date)}</td>
                    <td className="pr-3 tabular">{fmtDate(it.milestones.find((m) => m.type === "delivered")?.planned_date)}</td>
                    <td>
                      <div className="flex flex-wrap gap-1">
                        {it.milestones.map((m, i) => (
                          <span key={m.type} title={`${human(m.type)}: ${fmtDate(m.planned_date)}`}
                                className={`rounded border px-1 text-[10px] tabular ${m.planned_date ? "border-white/[0.12] text-body bg-white/[0.04]" : "border-white/[0.06] text-faint"}`}>
                            {i + 1}</span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <button className="btn btn-primary" disabled={busy} onClick={confirm}>Confirm plan and start</button>
            <button className="btn" onClick={() => setPlan(null)}>Discard</button>
            <span className="text-xs text-ink-2">Irreversible steps (escalations, expedite fees, owner notices) always wait for your approval.</span>
          </div>
        </Section>
      )}
    </div>
  );
}
