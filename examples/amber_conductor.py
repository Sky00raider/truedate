"""Mini-Amber: an orchestrator agent that delegates expediting to TrueDate over MCP.

PRD: 17 (Sagar B), 13.2

Mini-Amber is a stand-in for a bigger operations agent. It does not know anything about vendors or
forecasts; it connects to TrueDate's FastMCP server as an MCP *client* and delegates the whole job:
start_expediting_job -> confirm_plan -> get_status / list_at_risk_items -> explain_forecast
-> list_pending_approvals (surfaced to the human, never approved here).

Two modes:

    # scripted, no API key: a fixed, readable delegation flow
    uv run python examples/amber_conductor.py
    uv run python examples/amber_conductor.py --advance-days 56     # time-warp the API's internal clock first

    # Claude-driven: Claude Sonnet picks the MCP tools itself (needs ANTHROPIC_API_KEY in .env)
    uv run python examples/amber_conductor.py --llm

Start the API first: uv run uvicorn truedate.api.app:create_app --factory --port 8000
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any, Callable, Optional

DEFAULT_MCP = "http://127.0.0.1:8000/mcp/"
JOB_TEXT = ("Keep the switchgear, UPS, generators and transformer for Data Hall 2 on track for "
            "energization on Jun 1. Chase vendors and flag risks.")
LLM_GOAL = ("Make sure Data Hall 2 energizes on Jun 1; tell me which equipment is at risk, why, and what "
            "needs my approval. Do not approve anything yourself.")
LLM_SYSTEM = (
    "You are Mini-Amber, an operations orchestrator for a data-center construction program. You do not "
    "chase vendors yourself: you delegate long-lead equipment expediting to TrueDate through its tools. "
    "If no job is running (see get_status), start one with start_expediting_job and confirm the plan. "
    "Then find the items most likely to miss their required-on-site date, explain the riskiest ones with "
    "explain_forecast, and list what is waiting for a human approval. You cannot approve or reject "
    "anything: approvals belong to the human. Finish with a short brief for the human: items at risk "
    "(vendor date vs TrueDate P50 and P10 to P90, P(miss)), the main reasons with their sources, and the "
    "approvals waiting for them. The brief is printed in a terminal: plain text only, no markdown (no **, # "
    "or | tables), lines under 100 characters, ASCII punctuation only (write 'to' for ranges, no em or en dashes)."
)
# Tools Claude never gets: approvals are a human decision.
LLM_EXCLUDED_TOOLS = {"decide_approval"}
RISK_THRESHOLD = 0.5


# ---- transcript helpers ---------------------------------------------------------------------------
def _short(v: Any, n: int = 70) -> str:
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return s if len(s) <= n else s[: n - 3] + "..."


def _args(args: dict) -> str:
    return ", ".join(f"{k}={_short(v, 40)}" for k, v in args.items())


def _say(line: str = "") -> None:
    print(line, flush=True)


def _date(d: Optional[str]) -> str:
    """'2027-04-30' -> 'Apr 30'."""
    if not d:
        return "-"
    from datetime import date
    try:
        return date.fromisoformat(str(d)[:10]).strftime("%b %d")
    except ValueError:
        return str(d)


def _unwrap(res: Any) -> Any:
    """fastmcp CallToolResult -> plain python data (dict / list)."""
    data = getattr(res, "data", None)
    if data is not None:
        return data
    sc = getattr(res, "structured_content", None)
    if sc is not None:
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    for block in getattr(res, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return text
    return None


async def call(client, name: str, args: Optional[dict] = None, quiet: bool = False) -> Any:
    args = args or {}
    if not quiet:
        _say(f"  -> {name}({_args(args)})")
    return _unwrap(await client.call_tool(name, args))


# ---- time-warp (only for the API's internal clock) -------------------------------------------------
def http_advancer(mcp_url: str) -> Callable[[int], Optional[str]]:
    """Returns advance(days) that POSTs /sim/advance one day at a time (the agent wakes every sim-day).
    Returns None on success, or a message when the API refuses (e.g. ProcureSim owns the clock)."""
    import httpx
    base = mcp_url.rstrip("/")
    base = base[: -len("/mcp")] if base.endswith("/mcp") else base

    def advance(days: int) -> Optional[str]:
        with httpx.Client(base_url=base, timeout=60) as h:
            for _ in range(days):
                r = h.post("/sim/advance", json={"days": 1})
                if r.status_code != 200:
                    try:
                        return r.json().get("detail") or r.text
                    except ValueError:
                        return r.text
        return None
    return advance


async def ensure_job(client) -> str:
    """Attach to the running job, or start one and confirm its plan."""
    st = await call(client, "get_status")
    _say(f"  <- sim time {_date(st.get('sim_time'))} {str(st.get('sim_time'))[:4]}, clock {st.get('clock_mode')}, "
         f"project {st.get('project', {}).get('name', '?')}")
    if st.get("job_id"):
        _say(f"  .. TrueDate is already running job {st['job_id']}: attaching to it")
        return st["job_id"]
    plan = await call(client, "start_expediting_job", {"text": JOB_TEXT})
    if "error" in plan:
        raise SystemExit(f"TrueDate refused the job: {plan['error']}")
    items = plan["plan"]["items"]
    _say(f"  <- plan {plan['job_id']}: {len(items)} items ({', '.join(i['id'] for i in items)})")
    job = await call(client, "confirm_plan", {"job_id": plan["job_id"]})
    if "error" in job:  # e.g. someone confirmed another job from the UI meanwhile
        st = await call(client, "get_status", quiet=True)
        if st.get("job_id"):
            _say(f"  .. {job['error']}: attaching to {st['job_id']}")
            return st["job_id"]
        raise SystemExit(f"TrueDate refused the plan: {job['error']}")
    _say(f"  <- job {plan['job_id']} {job.get('status')}: TrueDate is now chasing {job.get('n_items')} vendors")
    return plan["job_id"]


async def maybe_advance(client, advance: Optional[Callable[[int], Optional[str]]], days: int) -> None:
    if days <= 0 or advance is None:
        return
    _say(f"\n[time] Advancing the API's sim clock {days} day(s), one day at a time")
    err = await asyncio.to_thread(advance, days)
    if err:
        _say(f"  .. not advanced: {err}")
        _say("  .. (ProcureSim drives the clock; Mini-Amber just reads the current state)")
    st = await call(client, "get_status", quiet=True)
    _say(f"  <- sim time is now {_date(st.get('sim_time'))} {str(st.get('sim_time'))[:4]}")


# ---- scripted mode --------------------------------------------------------------------------------
async def run_scripted(client, advance_days: int = 0, advance: Optional[Callable[[int], Optional[str]]] = None,
                       polls: int = 1, poll_interval: float = 2.0) -> dict:
    """The fixed delegation flow. Takes an already-connected fastmcp.Client. Never approves anything."""
    tools = sorted(t.name for t in await client.list_tools())
    _say(f"Mini-Amber connected to TrueDate over MCP: {len(tools)} tools")
    _say(f"  {', '.join(tools)}")

    _say("\n[1] Delegate the job")
    _say(f'  Mini-Amber: "{JOB_TEXT}"')
    job_id = await ensure_job(client)

    await maybe_advance(client, advance, advance_days)

    _say("\n[2] Check in")
    at_risk: list[dict] = []
    for i in range(max(1, polls)):
        if i:
            await asyncio.sleep(poll_interval)
        st = await call(client, "get_status")
        _say(f"  <- {_date(st.get('sim_time'))}: {st.get('emails_sent', 0)} vendor emails sent, "
             f"{st.get('pending_approvals', 0)} approvals pending, {st.get('kills', 0)} crashes survived")
        at_risk = await call(client, "list_at_risk_items", {"threshold": RISK_THRESHOLD})
        _say(f"  <- {len(at_risk)} item(s) at risk (P(miss ROS) >= {RISK_THRESHOLD:.0%})"
             + (f": {', '.join(i['id'] for i in at_risk)}" if at_risk else ""))

    items = await call(client, "list_at_risk_items", {"threshold": 0.0})
    _say("")
    _say(f"  {'Item':<9}{'Vendor':<32}{'Vendor says':>12}{'TrueDate P50':>14}{'ROS':>8}{'P(miss)':>9}")
    for it in items:
        _say(f"  {it['id']:<9}{_short(it['vendor'], 30):<32}{_date(it.get('vendor_claimed_delivery')):>12}"
             f"{_date(it['truedate']['p50']):>14}{_date(it['ros_date']):>8}{it['p_miss_ros']:>9.0%}")

    why: dict = {}
    if items:
        top = items[0]
        label = "Riskiest item" if top["p_miss_ros"] >= RISK_THRESHOLD else "Riskiest item (below the risk bar)"
        _say(f"\n[3] {label}: {top['id']} ({top['vendor']})")
        why = await call(client, "explain_forecast", {"item_id": top["id"]})
        band = why["truedate"]
        _say(f"  <- TrueDate P50 {_date(band['p50'])} (P10 {_date(band['p10'])} to P90 {_date(band['p90'])}), "
             f"ROS {_date(top['ros_date'])}, vendor says {_date(top.get('vendor_claimed_delivery'))}")
        _say(f"     P(miss ROS) {why['p_miss_ros']:.0%}, confidence {why['confidence']}")
        drivers = sorted(why.get("drivers") or [], key=lambda d: -abs(d.get("effect_days", 0)))[:3]
        if drivers:
            _say("     Top drivers:")
            for d in drivers:
                _say(f"       {d['effect_days']:+.0f}d  {d['signal']}"
                     + (f"  [{', '.join(d['evidence_ids'][:2])}]" if d.get("evidence_ids") else ""))
        sources = (why.get("sources") or [])[:3]
        if sources:
            _say("     Sources (vendor text, untrusted):")
            for s in sources:
                _say(f"       {s['message_id']}: \"{_short(s.get('quote', ''), 80)}\"")
        asks = [a for a in why.get("agent_asks") or [] if a.get("ask")][-1:]
        for a in asks:
            _say(f"     Last evidence request to the vendor: \"{_short(a['ask'], 90)}\"")

    _say("\n[4] Waiting for a human")
    pending = await call(client, "list_pending_approvals", {"job_id": job_id})
    if not pending:
        _say("  <- nothing needs a human decision right now")
    for ap in pending:
        act = ap.get("action") or {}
        _say(f"  <- {ap['id']}  {ap.get('item_id')}  {act.get('kind', '?')}: {_short(ap.get('reason') or '', 70)}")
    if pending:
        _say(f"  Mini-Amber: {len(pending)} irreversible action(s) need your approval in the TrueDate control room. "
             "I have not approved anything.")

    return {"job_id": job_id, "items": items, "at_risk": at_risk, "explained": why, "pending": pending}


# ---- Claude-driven mode ---------------------------------------------------------------------------
def anthropic_tools(mcp_tools) -> list[dict]:
    """MCP tool schemas -> Anthropic tool definitions (minus the tools Claude must not have)."""
    def schema(t):  # MCP SDK v2 renamed inputSchema -> input_schema
        s = getattr(t, "input_schema", None)
        return s if s is not None else t.inputSchema
    return [{"name": t.name, "description": t.description or "", "input_schema": schema(t)}
            for t in mcp_tools if t.name not in LLM_EXCLUDED_TOOLS]


async def run_llm(client, llm, model: Optional[str] = None, max_turns: int = 12, goal: str = LLM_GOAL,
                  advance_days: int = 0, advance: Optional[Callable[[int], Optional[str]]] = None) -> dict:
    """Claude drives the MCP tools. `llm` is an anthropic.Anthropic-compatible client."""
    model = model or os.getenv("MODEL_POLICY", "claude-sonnet-5-5")
    tools = anthropic_tools(await client.list_tools())
    allowed = {t["name"] for t in tools}
    _say(f"Mini-Amber ({model}) connected to TrueDate over MCP: {len(tools)} tools "
         f"(withheld: {', '.join(sorted(LLM_EXCLUDED_TOOLS))})")
    await maybe_advance(client, advance, advance_days)
    _say(f'\nHuman: "{goal}"\n')

    messages: list[dict] = [{"role": "user", "content": goal}]
    calls: list[str] = []
    usage = {"input_tokens": 0, "output_tokens": 0}
    final = ""
    for turn in range(max_turns):
        resp = await asyncio.to_thread(
            llm.messages.create, model=model, max_tokens=16000, system=LLM_SYSTEM, tools=tools,
            messages=messages, output_config={"effort": "medium"})
        # Keep every block (thinking included) so the next turn sees the conversation unchanged.
        messages.append({"role": "assistant", "content": resp.content})
        u = getattr(resp, "usage", None)
        if u is not None:
            usage["input_tokens"] += getattr(u, "input_tokens", 0) or 0
            usage["output_tokens"] += getattr(u, "output_tokens", 0) or 0
        texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
        if resp.stop_reason != "tool_use":
            final = "\n".join(texts)
            if resp.stop_reason == "refusal":
                final = final or "(Claude declined this request.)"
            elif resp.stop_reason == "max_tokens":
                final += "\n(answer cut off at max_tokens)"
            break
        for t in texts:
            _say(f"Claude: {t}")
        results = []
        for b in (b for b in resp.content if b.type == "tool_use"):
            calls.append(b.name)
            if b.name not in allowed:
                _say(f"  -> {b.name}({_args(b.input)})  REFUSED: not available to Mini-Amber")
                results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                "content": f"{b.name} is not available: approvals are decided by the human."})
                continue
            try:
                data = await call(client, b.name, dict(b.input or {}))
                out = json.dumps(data, default=str)
                _say(f"  <- {_short(out, 100)}")
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            except Exception as e:  # a failed tool call goes back to Claude, it does not end the run
                _say(f"  <- error: {e}")
                results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content": str(e)})
        messages.append({"role": "user", "content": results})
    else:
        final = f"(stopped after {max_turns} turns)"

    _say("\nMini-Amber's brief:\n")
    _say(final)
    if usage["input_tokens"]:
        _say(f"\n({len(calls)} tool calls, {usage['input_tokens']:,} input + {usage['output_tokens']:,} output tokens)")
    return {"tool_calls": calls, "final": final, "usage": usage, "turns": len([m for m in messages if m["role"] == "assistant"])}


# ---- entry point ----------------------------------------------------------------------------------
async def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mcp", default=os.getenv("TRUEDATE_MCP", DEFAULT_MCP), help="TrueDate MCP URL")
    ap.add_argument("--llm", action="store_true", help="let Claude drive the tool calls (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--advance-days", type=int, default=0,
                    help="time-warp the API's internal sim clock N days first (ignored when ProcureSim owns it)")
    ap.add_argument("--polls", type=int, default=1, help="scripted mode: status check-ins before the report")
    ap.add_argument("--poll-interval", type=float, default=2.0, help="seconds between check-ins")
    ap.add_argument("--max-turns", type=int, default=12, help="--llm: max model turns")
    a = ap.parse_args(argv)

    from dotenv import load_dotenv
    from fastmcp import Client
    load_dotenv()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    advance = http_advancer(a.mcp) if a.advance_days > 0 else None
    t0 = time.time()
    try:
        async with Client(a.mcp) as client:
            if a.llm:
                import anthropic
                try:
                    await run_llm(client, anthropic.Anthropic(), max_turns=a.max_turns,
                                  advance_days=a.advance_days, advance=advance)
                except (anthropic.AuthenticationError, TypeError) as e:
                    if isinstance(e, TypeError) and "authentication" not in str(e).lower():
                        raise
                    _say("Claude mode needs credentials: set ANTHROPIC_API_KEY in .env (or run without --llm).")
                    return 2
                except anthropic.APIError as e:
                    _say(f"Claude API error: {e}")
                    return 2
            else:
                await run_scripted(client, a.advance_days, advance, a.polls, a.poll_interval)
    except Exception as e:  # connection refused etc.: say what to start, no stack trace on screen
        if "Connect" in type(e).__name__ or "connect" in str(e).lower():
            _say(f"Can't reach TrueDate at {a.mcp}. Start the API first:\n"
                 "  uv run uvicorn truedate.api.app:create_app --factory --port 8000")
            return 1
        raise
    _say(f"\n(done in {time.time() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
