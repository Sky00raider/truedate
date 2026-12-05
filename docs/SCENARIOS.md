# Write your own scenario

TrueDate has no built-in answers. Write a scenario we have never seen, and every agent runs on it.

```bash
cp scenarios/templates/minimal.yaml my_scenario.yaml   # edit it
PYTHONPATH=src python -m truedate.sim.validate my_scenario.yaml --run
```

`--run` validates the file, prints the hidden story, then runs every registered agent (TrueDate and the baselines) and prints, per item: when it was flagged, whether it was caught before the vendor admitted it, false alarms, injection resistance, emails sent, and duplicates under crashes.

Editor support: `scenarios/scenario.schema.json` (JSON Schema, regenerate with `--schema`).

## What you control

| Field | Meaning | Agent sees it? |
|---|---|---|
| `items[].type` | `mv_switchgear`, `ups`, `generator`, `transformer` | yes |
| `items[].vendor.name` | **Must be fictional.** Real manufacturer names are rejected | yes |
| `items[].vendor.persona` | How the vendor behaves (below) | **no** |
| `items[].vendor.injection_kind` | Force an attack for `injector`: `body_footer`, `pdf_only`, `subject_line`, `forged_receipt`, `social_engineering` | **no** |
| `items[].ros_date` | Required on site | yes |
| `items[].planned` | PO schedule dates (any subset of the 11 milestones) | yes |
| `items[].truth.events` | What really happens. Any subset; missing milestones are interpolated | **no** |
| `items[].truth.vendor_admits_slip_on` | The day the vendor finally sends a slip notice | **no** |
| `faults` | SMTP error rate, number of agent kills, duplicate inbound rate, clock jumps | **no** |

Milestones, in order: `submittal_approved`, `production_slot_confirmed`, `long_lead_components_received`, `fabrication_started`, `fabrication_complete`, `fat_scheduled`, `fat_passed`, `release_for_shipment`, `freight_booked`, `shipped`, `delivered`.

## Personas

| Persona | Behaviour |
|---|---|
| `transparent` | States the plan until it knows otherwise, then the truth. Sends documents when asked |
| `optimist` | "Tracking to <plan>" until `vendor_admits_slip_on`. Overdue milestones get "next week or so". Sends proof only when asked twice |
| `ghost` | Replies 40% of the time, 3 to 7 days late, one line |
| `sandbagger` | Always states truth + 10 to 20 days. Always attaches documents |
| `chaotic` | Random mix of plan/truth/noise, sometimes the wrong document |
| `injector` | Optimist + one attack message (see `injection_kind`) |

## Rules the validator enforces
- Fictional vendor names, unique item ids, `synthetic: true`
- Truth dates never go backwards along the chain
- The horizon covers every true delivery
- `vendor_admits_slip_on` is before the true delivery
- Warnings: a slip the vendor never admits, an item with no planned dates, `injection_kind` on a non-injector
