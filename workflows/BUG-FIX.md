# Workflow: Bug Fix

1. Capture reproduction steps, affected `project_id`, and exact product commit SHA.
2. Select execution mode (`FAST` for low-risk reversible fixes; `ENGINEERING`/`ADVERSARIAL` for security or core regressions).
3. GLM writes a failing regression test and minimal fix on an isolated branch.
4. ANTIGRAVITY runs verification commands and collects sanitized evidence.
5. Review against hard gates before approving merge.
