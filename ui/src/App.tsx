import { useEffect, useState } from "react";
import { fmtDateTime } from "./format";
import { useLiveFeed } from "./live";
import ActionLog from "./screens/ActionLog";
import Approvals from "./screens/Approvals";
import BenchScreen from "./screens/Bench";
import Chaos from "./screens/Chaos";
import ControlRoom from "./screens/ControlRoom";
import Intake from "./screens/Intake";
import ItemDetail from "./screens/ItemDetail";

const NAV: [string, string][] = [["#/intake", "Job intake"], ["#/control", "Control room"], ["#/approvals", "Approvals"],
  ["#/log", "Action log"], ["#/chaos", "Chaos"], ["#/bench", "Benchmark"]];

function useHash() {
  const [h, setH] = useState(window.location.hash || "#/control");
  useEffect(() => {
    const on = () => setH(window.location.hash || "#/control");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [h, (x: string) => { window.location.hash = x; }] as const;
}

export default function App() {
  const { status, version, connected, refresh } = useLiveFeed();
  const [hash, go] = useHash();
  const route = hash.split("/")[1] ?? "control";
  const itemId = route === "item" ? decodeURIComponent(hash.split("/")[2] ?? "") : null;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-white/10 bg-page/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-6 gap-y-2 px-5 py-3">
          <div className="flex items-baseline gap-2">
            <span className="text-lg font-semibold">TrueDate</span>
            <span className="hidden text-xs text-ink-2 md:inline">Vendors tell you when. TrueDate tells you the truth.</span>
          </div>
          <nav className="flex flex-wrap gap-1">
            {NAV.map(([h, label]) => (
              <a key={h} href={h} className={`rounded-md px-3 py-1.5 text-sm ${hash.startsWith(h) || (h === "#/control" && route === "item") ? "bg-surface-2 text-ink" : "text-ink-2 hover:text-ink"}`}>
                {label}{h === "#/approvals" && status?.pending_approvals ? <span className="ml-1.5 rounded bg-warning px-1.5 text-[11px] font-semibold text-black">{status.pending_approvals}</span> : null}
              </a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-xs text-ink-2">
            {status && <span className="tabular">sim {fmtDateTime(status.sim_time)} · {status.events} events · ${status.usage.cost_usd.toFixed(3)} LLM</span>}
            <span className="flex items-center gap-1.5">
              <span className={`inline-block h-2 w-2 rounded-full ${connected ? "bg-good" : "bg-critical"}`} />
              {connected ? "live" : "reconnecting"}
            </span>
          </div>
        </div>
        {status?.last_error && <div className="bg-serious/15 px-5 py-1 text-xs text-serious">Agent: {status.last_error} (retrying)</div>}
      </header>
      <main className="mx-auto max-w-[1400px] px-5 py-5">
        {route === "intake" && <Intake status={status} go={go} refresh={refresh} />}
        {route === "control" && <ControlRoom status={status} version={version} go={go} refresh={refresh} />}
        {route === "item" && itemId && <ItemDetail id={itemId} version={version} go={go} />}
        {route === "approvals" && <Approvals version={version} refresh={refresh} go={go} />}
        {route === "log" && <ActionLog version={version} />}
        {route === "chaos" && <Chaos status={status} version={version} refresh={refresh} />}
        {route === "bench" && <BenchScreen version={version} />}
      </main>
    </div>
  );
}
