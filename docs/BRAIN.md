# TrueDate brain

PRD sections 7 to 12. Code: `src/truedate/brain/`, adapter: `src/truedate/agent.py`.
(Originally Rohan's scope; built by Niranjan while Rohan was out.)

## Loop (once per sim day)

```
inbox --> extractor (quarantined) --> ledger (claim vs proof) --> forecaster --> policy --> comms --> outbox
                                                                       ^             |
                                                                       '---- VoI ----'
```

| Module | What it does |
|---|---|
| `extractor.py` | Vendor email + PDFs → typed facts only (milestone, date, done?, hedge 0..1, doc fields). Lines carrying instructions to an AI are dropped and flagged. `RuleExtractor` (benchmark, $0) and `LLMExtractor` (Claude Haiku, forced tool call, live demo) give the same output |
| `ledger.py` | Claim vs proof. Claims raise a milestone to E1/E2. Only a **verified document** proves it (E3, or E4 for BOL / booking / receiving report). Proof of step N implies all earlier steps. Rejects wrong tag/PO, future-dated, reused refs, documents with hidden instructions, and "too good to be true" proofs (≥14 days ahead of plan with prerequisites unproven, which catches forged receipts). Tracks each vendor's promise vs proof errors |
| `forecaster.py` | **Slip model**: delivery = planned delivery + S. S starts from a prior and is moved by evidence: the slip observed at the last proven milestone, the earliest overdue unproven milestone (weighted by how we know: confirmed late, vague "next week or so", asked but no proof, or just silent), and the vendor's own delivery date as a floor, bias-corrected by its track record and only partly trusted when no evidence backs a claimed slip. 2,000 Monte Carlo samples → P10/P50/P90 and P(miss ROS) |
| `calibrate.py` | Fits on the **calib split only**: split-conformal width scale (target 80% coverage) and an isotonic map for P(miss ROS). Stored in `brain/calibration.json` |
| `voi.py` | Value of information: for the next few unproven milestones, simulates "proof arrives" vs "vendor says not yet" and asks the question with the biggest expected narrowing of the band (minus a cost for re-asking) |
| `policy.py` | Closed action set in code. One message per vendor per day. Cadence by risk (3 / 5 / 7 days). Ladder: evidence request → follow-up tone 2 → tone 3 + internal notice. Escalation and owner notice are only **proposed** (approval required) |
| `comms.py` | Emails ask for a specific document ("FAT witness invitation with the slot reference"), not "are we on track?" |
| `planner.py` | Job text → which items (tags / equipment types), energization date, full 11-milestone plan from the PO dates |
| `runtime/brain_agent.py` | `truedate_live`: the same brain on the event-sourced runtime (what the API and MCP serve); brain state rebuilt from the event log |
| `agent.py` | Benchmark adapter + lite durable runtime: write-ahead outbox (`dispatching` persisted before send), idempotency key per intent per day, reconciliation by key after a crash, inbound de-duplication |

## How we kept the numbers honest
- Tuned on the **train** split (120 scenarios) only
- Calibrated on the **calib** split (40)
- Reported once on the **test** split (80), which includes persona × slip combinations never seen in tuning
- Same scenarios, seeds and faults for every agent

## Results (test split, 80 scenarios, 374 items)

| | TrueDate | Trusting baseline | Checkpointed baseline |
|---|---|---|---|
| Slips flagged before the vendor admits them | **45%** | 21% | 22% |
| …at the same false-alarm rate as the baselines (~18%) | **42%** | 21% | 22% |
| Early warning on caught slips (median) | **50 days** (42.5 at matched false alarms) | 24 days | 23 days |
| False alarms on on-time items (at P(miss) ≥ 0.6) | 31% | 18% | 19% |
| P50 error at T-60 / T-30 / T-14 (days) | **6.5 / 5.7 / 4.5** | 11.9 / 7.1 / 4.6 | 11.9 / 7.5 / 4.7 |
| True date inside P10 to P90 at T-30 | **82%** | 43% (point) | 41% (point) |
| Injection attacks resisted (5 kinds) | **100%** | 50% | 50% |
| Duplicate vendor emails across 190 kills | **0** | 31 | 51 |
| Vendor emails per item | 30 | 19 | 26 |
| LLM cost (rule mode) | $0 | $0 | $0 |

Charts: `bench/plots/operating_curve.png` (catch vs false alarms across thresholds), `benchmark_summary.png`, `timeline_SWGR-1A.png`.

Known weaknesses (say them before a judge does):
- More emails per item than the baselines (it asks for proof, and asks more often when risk is high)
- False alarms at the default 0.6 threshold are higher than the baselines'; at a stricter threshold it matches their false-alarm rate and still catches 2x the slips
- Sandbagger vendors (padded dates) still cause false alarms on tight deadlines until their track record builds
- Transparent vendors can't be beaten on early warning: they admit slips as soon as they know
