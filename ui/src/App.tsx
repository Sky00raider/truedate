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

function ApiDown({ error }: { error: string }) {
  return (
    <div className="mb-8 rounded-[10px] border border-white/[0.08] bg-white/[0.03] px-5 py-4 text-sm text-body">
      <div className="mb-1 font-[590] text-ink">Can't reach the TrueDate API</div>
      <div className="mb-3 text-ink-2">{error}. The UI keeps retrying every 3 seconds.</div>
      <div className="mb-1">Start the API in another terminal from the repo root:</div>
      <pre className="mb-2 overflow-x-auto rounded-md bg-black/40 px-3 py-2 text-xs text-ink">docker compose up -d mailpit{"\n"}uv run uvicorn truedate.api.app:create_app --factory --port 8000</pre>
      <div className="text-xs text-ink-2">Or everything in Docker: <code>docker compose --profile ui up --build</code>.
        If the API runs elsewhere, start the UI with <code>API_URL=http://host:8000 npm run dev</code>.</div>
    </div>
  );
}

export default function App() {
  const { status, version, connected, refresh, apiError } = useLiveFeed();
  const [hash, go] = useHash();
  const route = hash.split("/")[1] ?? "control";
  const itemId = route === "item" ? decodeURIComponent(hash.split("/")[2] ?? "") : null;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-[100] border-b border-white/[0.06] bg-page/80 backdrop-blur-md">
        <div className="mx-auto flex h-[72px] max-w-[1344px] items-center gap-8 px-4 md:px-7 xl:px-[46px]">
          <a href="#/control" className="flex items-center gap-2.5">
            <span aria-hidden className="flex h-6 w-6 items-center justify-center rounded-[6px] bg-white text-[13px] font-[590] text-page">T</span>
            <span className="text-[15px] font-[590] tracking-[-0.16px] text-ink">TrueDate</span>
          </a>
          <nav className="flex flex-wrap items-center gap-1">
            {NAV.map(([h, label]) => {
              const active = hash.startsWith(h) || (h === "#/control" && route === "item");
              return (
                <a key={h} href={h}
                   className={`inline-flex h-7 items-center gap-1.5 rounded-full px-3 text-[13px] transition-colors ${active ? "bg-white/[0.07] text-ink" : "text-ink-2 hover:bg-white/[0.04] hover:text-ink"}`}>
                  {label}
                  {h === "#/approvals" && status?.pending_approvals
                    ? <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-white px-1 text-[10px] font-[590] text-page tabular">{status.pending_approvals}</span>
                    : null}
                </a>
              );
            })}
          </nav>
          <div className="ml-auto hidden items-center gap-4 text-xs text-ink-2 lg:flex">
            {status && <span className="tabular">Sim {fmtDateTime(status.sim_time)}</span>}
            {status && <span className="tabular">{status.events.toLocaleString()} events</span>}
            {status && <span className="tabular">${status.usage.cost_usd.toFixed(3)} LLM</span>}
            <span className="flex items-center gap-1.5">
              <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-ink" : "border border-ink-2"}`} />
              {connected ? "Live" : "Reconnecting"}
            </span>
          </div>
        </div>
        {status?.last_error && (
          <div className="border-t border-white/[0.06] px-[46px] py-1.5 text-xs text-body"><span aria-hidden>⚠</span> Agent: {status.last_error} (retrying)</div>
        )}
      </header>
      <main className="mx-auto max-w-[1344px] px-4 py-10 md:px-7 xl:px-[46px]">
        {!status && apiError && <ApiDown error={apiError} />}
        {route === "intake" && <Intake status={status} go={go} refresh={refresh} />}
        {route === "control" && <ControlRoom status={status} version={version} go={go} refresh={refresh} />}
        {route === "item" && itemId && <ItemDetail id={itemId} version={version} go={go} />}
        {route === "approvals" && <Approvals version={version} refresh={refresh} go={go} />}
        {route === "log" && <ActionLog version={version} status={status} />}
        {route === "chaos" && <Chaos status={status} version={version} refresh={refresh} />}
        {route === "bench" && <BenchScreen version={version} />}
      </main>
    </div>
  );
}
