# Planner

Module: `src/truedate/brain/planner.py` (`propose_plan`) | PRD 8.1, 8.4

Turns a plain-English job ("Keep the switchgear, UPS, generators and transformer for Data Hall 2 on track
for energization on Jun 1...") into a plan: the register items the job names (by tag or equipment type; all
items if none are named), the energization date if given, and the full 11-milestone ladder per item built
from the PO schedule. The API's `POST /jobs` and the MCP tool `start_expediting_job` both use it.

Uses an LLM: no. It is rule-based and deterministic, so there is no prompt. The plan is always built by
code; an LLM interpreter for free-form job text was planned but not built.
