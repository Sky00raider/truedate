"""Live ProcureSim for the demo: vendor bots answer real mail in Mailpit.

Owner: Niranjan | PRD: 10

    python -m truedate.sim.run --scenario scenarios/demo.yaml --seconds-per-day 3

- 1 sim day = N wall seconds (time-warp). Current sim time is written to
  data/sim_clock.json so the API/agent can read the SAME clock.
  >>> ALIGN WITH SUBHASH: if the API owns the clock instead, swap _write_clock
      for a GET /sim/clock and replace the sleep with polling.
- Vendor bots read the agent's mail from Mailpit and reply via SMTP.
- A human can reply as a vendor straight from the Mailpit UI (http://localhost:8025);
  the agent can't tell the difference.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import timedelta
from pathlib import Path

from truedate.contracts.scenario import Scenario

from .mailpit_client import MailpitMailbox
from .vendors import LLMRenderer, TemplateRenderer
from .world import AGENT_EMAIL, World


def _write_clock(world: World, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sim_time": world.clock.now().isoformat(),
                                "day_index": world.clock.day_index(),
                                "scenario_id": world.sc.scenario_id}))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="scenarios/demo.yaml")
    ap.add_argument("--seconds-per-day", type=float, default=3.0)
    ap.add_argument("--clock-file", default="data/sim_clock.json")
    ap.add_argument("--renderer", choices=["template", "llm"], default=os.getenv("VENDOR_RENDERER", "llm"))
    ap.add_argument("--fresh", action="store_true", help="delete all Mailpit messages first")
    a = ap.parse_args()

    mb = MailpitMailbox(smtp_host=os.getenv("MAILPIT_SMTP_HOST", "localhost"),
                        smtp_port=int(os.getenv("MAILPIT_SMTP_PORT", "1025")),
                        api=os.getenv("MAILPIT_API", "http://localhost:8025"))
    if a.fresh:
        mb.clear()
    sc = Scenario.load(a.scenario)
    renderer = LLMRenderer() if a.renderer == "llm" else TemplateRenderer()
    world = World(sc, mailbox=mb, renderer=renderer, agent_email=os.getenv("AGENT_EMAIL", AGENT_EMAIL))
    clock_file = Path(a.clock_file)
    print(f"ProcureSim live: {sc.scenario_id}, {len(sc.items)} items, {a.seconds_per_day}s per sim day")
    for _ in range(sc.horizon_days):
        _write_clock(world, clock_file)
        world._vendor_phase()
        for e in world.log[-5:]:
            if e["date"] == world.clock.today().isoformat():
                print(e)
        time.sleep(a.seconds_per_day)
        world.clock.advance(1 + world.faults.clock_jump(world.clock.today()))
    print("scenario finished at", world.clock.now() - timedelta(days=1))


if __name__ == "__main__":
    main()
