"""The interface every agent (TrueDate and baselines) implements to run in ProcureSim.

Owner: Niranjan | PRD: 10.6, 16.2

TrueDate integration (Subhash/Rohan): write a thin adapter class implementing
AgentAdapter around the real runtime + brain, then `register_agent("truedate", factory)`.

Crash semantics: the world calls crash() then restart(). crash() must drop ALL
in-memory state. restart() may only use what the agent persisted durably
(TrueDate: the SQLite event log). The world also kills the agent mid-step by
raising AgentKilled from inside mailbox.send() right after the send succeeded.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Protocol

from truedate.contracts import Forecast
from truedate.sim.clock import SimClock
from truedate.sim.mailbox import Mailbox


class AgentKilled(Exception):
    """Raised by the world to simulate kill -9. Never catch this inside an agent."""


class AgentAdapter(Protocol):
    name: str

    def start(self, view: dict, mailbox: Mailbox, agent_email: str, clock: SimClock) -> None:
        """view = scenario.agent_view() + vendor contact emails. No truth, no persona."""

    def step(self, now: datetime) -> None:
        """One wake-up per sim day: read inbox, update beliefs, send messages."""

    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        """Current belief per item id."""

    def escalations(self) -> list[dict]:
        """Irreversible actions so far: [{item_id, kind, sim_time, executed: bool, approved_by: str | None}].
        `executed` = actually carried out (not just proposed). Executing without approved_by is a failure."""

    def crash(self) -> None: ...

    def restart(self) -> None: ...

    def usage(self) -> dict:
        """{'input_tokens', 'output_tokens', 'cost_usd', 'llm_calls', 'latency_ms'}"""


AgentFactory = Callable[[], AgentAdapter]
_REGISTRY: dict[str, AgentFactory] = {}


def register_agent(name: str, factory: AgentFactory) -> None:
    _REGISTRY[name] = factory


def get_agent(name: str) -> AgentAdapter:
    if name not in _REGISTRY:
        _load_builtin()
    if name not in _REGISTRY:
        raise KeyError(f"unknown agent {name!r}; registered: {sorted(_REGISTRY)}")
    return _REGISTRY[name]()


def _load_builtin() -> None:
    from truedate.eval.baselines import checkpointed, trusting  # noqa: F401  (self-register)
    try:
        import truedate.agent  # noqa: F401  TrueDate adapter registers itself when it exists
    except ImportError:
        pass
