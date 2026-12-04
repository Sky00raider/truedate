"""Mini-Amber: an orchestrator agent that delegates expediting to TrueDate over MCP.

Owner: Sagar | PRD: 17 (Sagar B), 13.2

Connects as an MCP CLIENT to TrueDate's FastMCP server (Subhash) and calls:
start_expediting_job -> confirm_plan -> list_at_risk_items -> explain_forecast
-> list_pending_approvals (surface to the human). Claude Sonnet drives the tool calls.

    python examples/amber_conductor.py --mcp http://localhost:8000/mcp
"""
