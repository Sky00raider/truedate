# Policy

Module: `src/truedate/brain/policy.py` (`decide`) | PRD 8.2, 8.3

Chooses the next actions for an item from typed state only (ledger, vendor track, forecast). It never sees
raw vendor text. Rules:

- Closed action set; at most one message per vendor per sim day (unless answering)
- Ladder: evidence request -> follow-up (tone 2) -> follow-up (tone 3) + internal notice -> approval-gated escalation
- Cadence by risk: P(miss ROS) >= 0.6 every 3 days, >= 0.3 every 5 days, else every 7 days
- Which proof to ask for comes from the value-of-information ranking in `brain/voi.py`
- Irreversible actions (escalate, expedite fee, owner notice, resequence, vendor switch) are only proposed;
  they run only after a human approval (`runtime/approvals.py`)

Uses an LLM: no. It is a pure function with hard rules, so there is no prompt. Keeping the decision path
LLM-free is deliberate: nothing a vendor writes can steer it.
