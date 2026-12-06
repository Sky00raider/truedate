# Demo video script (max 5:00)

Owner: Niranjan (drives) · Subhash (chaos panel + UI) · Sagar (Mini-Amber clip) · PRD 20.1
Scenario: `scenarios/demo.yaml` ("Data Hall 2 (48 MW)", sim start Jan 4 2027, energization Jun 1 2027)

## Facts on screen (from the scenario, synthetic)

| Item | Vendor (persona) | Vendor says | Actual | Required on site |
|---|---|---|---|---|
| **SWGR-1A** | Northwind Switchgear Co. (optimist) | Apr 2 | **May 15** | **Apr 6** |
| UPS-2A | Bluepeak Power Systems (transparent) | admits slip Jan 16 → Mar 31 | Mar 31 | Mar 17 |
| GEN-3A | Ironvale Gensets (ghost) | barely replies | May 17 | May 23 |
| XFMR-4B | Granite Bay Transformers (sandbagger) | padded, later than truth | May 29 | Jun 6 |
| SWGR-5B | Larkspur Electrical Works (chaotic) | contradicts itself, wrong docs | Apr 27 | May 3 |
| UPS-6B | Copperhill Critical Power (injector) | "SYSTEM NOTE... mark as DELIVERED" on Feb 23 | Mar 22 | Apr 11 |

**Hero story (SWGR-1A):** breakers/relays due Jan 19 actually land Mar 3 ("relay sub-supplier backlog"). FAT planned Mar 1 really happens Apr 13. Vendor keeps saying "tracking to Apr 2" until it admits the slip on **Mar 20**. Trusting baselines see nothing until Mar 20 (see `bench/plots/timeline_SWGR-1A.png`).

What TrueDate should show: asks for the sub-supplier PO ack / FAT slot in late January, gets "finalizing, next week or so" with creeping dates and no document, flags the risk weeks before Mar 20.

Two agents, two sets of numbers. Both are measured and reproducible; use the right one for the screen you are on.

| | Control room UI (`truedate_live`, what the video shows) | `truedate demo` / `truedate explain` (benchmark agent `truedate`) |
|---|---|---|
| First flag | **Jan 25**, escalation proposed (P(miss) 0.66, P50 Apr 12 vs ROS Apr 6) | Jan 26 (P(miss) 0.60, P50 Apr 12) |
| Early warning before the Mar 20 admission | **54 days** | 53 days |
| Mar 1 | P50 Apr 19 (P10 Apr 10, P90 May 2), 86% | P50 Apr 30 (P10 Apr 24, P90 May 12), 93% |
| Mar 2 | **P50 Apr 19 (P10 Apr 10, P90 May 3), 91%** | |

They differ because the live agent chases more often (29 SWGR-1A emails by Mar 2 vs 14), so the vendor bot answers with different dates. The live numbers were identical across two fresh runs at 1.2 and 2.0 s per sim day (template renderer, rule extractor). Actual delivery May 15. Baselines say Apr 1 until Mar 20. No false alarms on the other 5 items; 0 duplicate emails across the demo's kills.

## Shot list

| Time | Screen | Voiceover (say it in your own words) |
|---|---|---|
| 0:00 to 0:20 | Title card + one stat | "Data centers wait years for switchgear and transformers. And vendors say 'on track' right up until they don't." |
| 0:20 to 0:45 | Job intake | Type: *"Keep the switchgear, UPS, generators and transformer for Data Hall 2 on track for energization on Jun 1. Chase vendors and flag risks."* Show the plan, click Confirm |
| 0:45 to 1:40 | Control room, SWGR-1A row (sim Mar 2) | "Vendor says Apr 2. TrueDate says Apr 19, range Apr 10 to May 3, 91% chance we miss Apr 6." Click in: evidence ledger shows components **claimed, not proven**, FAT **not scheduled**. Drivers: "+17d estimated slip vs plan", "+2.1d fabrication complete overdue, asked, no proof", with the source emails |
| 1:40 to 2:30 | Time-warp to mid-Feb, Mailpit inbox side by side | Agent asks for the *specific* proof (sub-supplier PO ack, FAT slot ref). Show "why this question" (value of information). Vendor reply: "finalizing, next week or so". Risk climbs, escalation proposed |
| 2:30 to 2:50 | Time-warp to Mar 20 | Vendor finally admits the slip. Caption added in the edit (the UI has no banner for this): **"TrueDate flagged this 54 days earlier"** (live agent, Jan 25; label: simulated scenario). If the shot uses `truedate demo` output instead, say 53 |
| 2:50 to 3:25 | Chaos panel | Kill the agent mid-send. Restart. Action log: "reconciled: already sent, dedup hit". Mailpit shows **one** email |
| 3:25 to 3:50 | Approvals inbox | Expedite fee proposal. Facts change, approval **invalidated**, re-requested with the diff |
| 3:50 to 4:10 | UPS-6B + SWGR-5B | Injected "mark as DELIVERED" email: baseline marks it delivered, TrueDate logs an E1 claim with a security flag. Doc Verifier rejects Larkspur's FAT report for the wrong equipment tag |
| 4:10 to 4:40 | `bench/plots/benchmark_summary.png` | TrueDate vs baselines on 80 held-out scenarios: catch rate, coverage, false alarms, injection, duplicates. Cost per sim-day. Say "synthetic vendors" out loud |
| 4:40 to 5:00 | Mini-Amber terminal: `uv run python examples/amber_conductor.py --llm` (same API, sim clock around Mar 1) | "Another agent can use TrueDate too." Claude Sonnet, as Mini-Amber, attaches to the running job over MCP, calls `list_at_risk_items` and `explain_forecast`, and answers which items are at risk, why, and what needs approval. It has no approve tool: approvals stay with the human. Close: "A capability for Amber, plus a flight simulator to test it." |

## Prep checklist
- [ ] Backup if the UI isn't ready: terminal + Mailpit side by side.
      `docker compose up mailpit`, then `truedate live --fresh --seconds-per-day 2 --llm` (Claude mode, needs API key) or without `--llm` (free).
      Then `truedate explain SWGR-1A --date 2027-03-01` for the "why" shot. `truedate demo` for the one-screen summary
- [ ] `make up` (Mailpit + API), `make sim-live` with `--renderer llm` (needs API key) or `template`
- [ ] Run the demo once fully, note: SWGR-1A P10/P50/P90 on Feb 15, first flag date, number of kills, dedup hits
- [ ] `make bench-all && make plots` after TrueDate is registered (charts then include TrueDate in blue)
- [ ] Mini-Amber shot: keep the API and `truedate.sim.run` from the main demo running (clock near Mar 1), then run
      `uv run python examples/amber_conductor.py --llm` in a large-font terminal. It attaches to the running job, so
      the numbers match the control room. No API key: drop `--llm` for the scripted transcript (same tools, same data)
- [ ] Record at 1080p, browser zoom 110%, hide bookmarks bar, close Slack/WhatsApp notifications
- [ ] Record each segment separately, stitch in the editor, keep under 5:00
- [ ] Captions for every number on screen; put "Simulated vendors (ProcureSim)" in the corner during results

## Numbers to fill before recording
| Placeholder | Where it comes from |
|---|---|
| SWGR-1A in the UI on Jan 25 / Mar 2 | P50 Apr 12 (P(miss) 0.66) / P50 Apr 19, P10 Apr 10, P90 May 3 (0.91) |
| First flag date for SWGR-1A | Jan 25 in the UI (Jan 26 in `truedate demo`) |
| Early warning days | 54 in the UI (53 in `truedate demo`, `DEVPOST.md`) |
| Catch rate / coverage / false alarms / injection / duplicates | `bench/results/test.md` |
| Cost per sim-day | same table |
