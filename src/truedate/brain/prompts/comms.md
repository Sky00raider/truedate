# Comms

Module: `src/truedate/brain/comms.py` (`draft`) | PRD 8.4

Writes the vendor emails. Each one asks for a specific proof for a specific milestone (for example "the
sub-supplier order acknowledgement or receiving note" for long-lead components, or "the FAT witness
invitation with the date and slot reference"), with a tone that rises along the policy's escalation ladder.
The milestone and the document to ask for are decided by the policy and VoI; comms only words the email.

Uses an LLM: no. Emails come from deterministic templates (`PROOF_ASK` in `comms.py`), so there is no
prompt. An LLM drafter could replace the wording later without changing what is asked.
