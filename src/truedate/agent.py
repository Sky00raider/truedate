"""TrueDate agent adapters for ProcureSim (see eval/agent_protocol.py).

Owner: Subhash + Rohan | PRD: 10.6, 16.2

- `truedate_runtime`: the real runtime + a naive rule brain (runtime/probe_agent.py). Used by
  `make chaos` and conformance to prove exactly-once / approvals / recovery.
- `truedate`: the real runtime + Rohan's brain. Registered here once the brain lands.
"""
from truedate.runtime import probe_agent  # noqa: F401  (registers truedate_runtime)
