"""FastMCP server (Streamable HTTP): start_expediting_job, confirm_plan, get_item_forecast, explain_forecast, list_at_risk_items, list_pending_approvals, decide_approval, run_scenario.

Owner: Subhash | PRD: 13.2

Mounted by the API at http://localhost:8000/mcp/ . Standalone:

    python -m truedate.api.mcp_server            # http://localhost:8001/mcp/

Claude Code:  claude mcp add --transport http truedate http://localhost:8000/mcp/
"""
from __future__ import annotations

from typing import Optional

from fastmcp import FastMCP

from .service import LiveService, ServiceError

INSTRUCTIONS = """TrueDate is an expediting agent for long-lead data-center equipment (switchgear, UPS,
generators, transformers). It treats vendor dates as claims, asks for proof, and forecasts the real
delivery date as a P10/P50/P90 range with the probability of missing the required-on-site (ROS) date.
Typical flow: start_expediting_job -> confirm_plan -> list_at_risk_items -> explain_forecast ->
list_pending_approvals -> decide_approval (only with a human's go-ahead). Irreversible actions
never run without an approval, and approvals are invalidated if the facts change."""


def build_mcp(svc: Optional[LiveService] = None) -> FastMCP:
    svc = svc or LiveService()
    mcp = FastMCP("TrueDate", instructions=INSTRUCTIONS)

    def _err(e: ServiceError) -> dict:
        return {"error": str(e), "status": e.status}

    @mcp.tool
    def start_expediting_job(text: str) -> dict:
        """Create an expediting job from a plain-English request and return the proposed plan
        (items, milestone ladder, check-in cadence, ROS dates). Call confirm_plan to start it."""
        try:
            return svc.create_job(text)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def confirm_plan(job_id: str) -> dict:
        """Confirm a proposed plan and start the long-running agent for that job."""
        try:
            return svc.confirm_job(job_id)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def get_item_forecast(item_id: str) -> dict:
        """TrueDate forecast for one item: vendor-claimed date, P10/P50/P90, ROS, p_miss_ros,
        confidence, needs_human, drivers and sources."""
        try:
            return svc.forecast(item_id)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def explain_forecast(item_id: str) -> dict:
        """Why the forecast is what it is: drivers (signal, days of effect, evidence ids), cited
        sources, and the agent's recent evidence requests to the vendor."""
        try:
            return svc.explain(item_id)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def list_at_risk_items(job_id: Optional[str] = None, threshold: float = 0.5) -> list[dict]:
        """Items of the running job ranked by probability of missing their ROS date (>= threshold)."""
        if job_id and job_id != svc.job_id:
            return []
        return svc.items(threshold)

    @mcp.tool
    def list_pending_approvals(job_id: Optional[str] = None) -> list[dict]:
        """Irreversible actions waiting for a human decision, with reason, facts snapshot and diff."""
        return svc.approvals("pending")

    @mcp.tool
    def decide_approval(approval_id: str, decision: str, note: Optional[str] = None,
                        decided_by: str = "agent-relayed-human") -> dict:
        """Approve or reject a pending approval ('approved' | 'rejected'). Only relay a decision a
        human actually made. Approved actions are re-checked against current facts before running."""
        try:
            return svc.decide(approval_id, decision, note, decided_by)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def run_scenario(scenario_yaml: str, agent: str = "truedate_runtime") -> dict:
        """Run a ProcureSim scenario (YAML, see docs/SCENARIOS.md) offline against an agent and return
        benchmark metrics (duplicates, early warning, coverage, injection resistance, cost)."""
        try:
            return svc.run_scenario(scenario_yaml, agent)
        except ServiceError as e:
            return _err(e)

    @mcp.tool
    def get_status() -> dict:
        """Sim time, running job, action counts, emails sent, crash recoveries, LLM cost so far."""
        return svc.status()

    return mcp


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    s = LiveService()
    s.start_background()
    build_mcp(s).run(transport="http", host="0.0.0.0", port=8001)
