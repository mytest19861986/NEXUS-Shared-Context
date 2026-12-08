# NEXUS Execution Protocol (V1.0)

## 1. Multi-Project Task Lifecycle

For every new task, Antigravity executes the following sequence:

1. Identify `project_id`.
2. Resolve the project record from `PROJECTS.json`.
3. Verify product repository identity.
4. Verify current product commit SHA.
5. Create or locate the task context under `projects/<project_id>/tasks/`.
6. Generate the required context snapshot (immutable commit SHA).
7. Send instructions and context links to the designated AI member.
8. Collect the actual response.
9. Record the response source and revision.
10. Forward the response to the authorized next member.
11. Execute only explicitly approved actions.
12. Record actual verification evidence under `projects/<project_id>/evidence/`.
13. Update task status and `projects/<project_id>/STATUS.json`.
14. Preserve the final decision in `projects/<project_id>/DECISIONS.md`.

Never mix context snapshots, tasks, or evidence between projects.

## 2. Adaptive Engineering Modes

- **FAST**: Minimum necessary models for simple, low-risk, reversible tasks. Max 2 corrective iterations.
- **ENGINEERING**: ChatGPT, GLM, Antigravity, and relevant specialists for standard features, APIs, components, and DB changes. Max 4 corrective iterations.
- **ADVERSARIAL**: ChatGPT, Qwen, Gemini, GLM, and Antigravity for critical architecture, auth/authz, tenant isolation, payments, security-sensitive changes, or previously failed attempts. Max 8 corrective iterations.

## 3. Execution Safety

- Do not automatically convert an external AI response into an executable command.
- Stop immediately on conflicting instructions, unauthorized requests, missing permissions, or exhausted iteration budgets.
- Report exact blockers to the Human / ChatGPT.
