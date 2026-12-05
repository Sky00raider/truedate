# TrueDate UI (control room)

Owner: Subhash · PRD section 14 · React + Vite + Tailwind + Recharts, dark "control room".

```bash
make api                 # API on :8000 (needs: docker compose up -d mailpit)
cd ui && npm install && npm run dev     # http://localhost:5173  (proxies /api -> :8000)
# or everything in Docker: docker compose --profile ui up --build
```

| Screen | Route | What it shows |
|---|---|---|
| 1 Job intake | `#/intake` | Plain-English request -> proposed plan (items, milestone ladder, cadence, ROS) -> Confirm |
| 2 Control room | `#/control` | Per item: vendor-claimed date (dashed), TrueDate P10-P90 band + P50, ROS (red), today; risk chip; energization banner; time-warp |
| 3 Item detail | `#/item/<id>` | Claim-vs-proof ledger (E0-E4), forecast over time, drivers + sources, what the agent asked and why, email thread (vendor text marked untrusted), actions with idempotency keys |
| 4 Approvals | `#/approvals` | Approval cards bound to a facts snapshot; approve re-checks facts, invalidation shows the diff; history |
| 5 Action log | `#/log` | Every side effect (status, attempts, key, "reconciled" dedup badge) and the raw event log with LLM cost/latency |
| 6 Chaos | `#/chaos` | Kill mid-send, kill -9, SMTP errors, duplicate inbound, clock jump; restart log; live invariant checks |
| 7 Benchmark | `#/bench` | `make chaos` summary, duplicate emails vs baselines, held-out benchmark table |

Live updates come from one SSE stream (`/events/stream`); every screen refetches when the agent writes an event.
Chart colors come from a palette validated for color-vision deficiency on the dark surface; status is always icon + label, never color alone.
