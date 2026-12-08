# Workflow: Feature Development

1. Resolve `project_id` from `PROJECTS.json` and verify product commit SHA.
2. CHATGPT defines specification, acceptance criteria, and execution mode (`FAST` | `ENGINEERING` | `ADVERSARIAL`).
3. In `ADVERSARIAL` mode, QWEN critiques the architecture and GEMINI verifies assumptions/research.
4. GLM implements approved specs on an isolated Git branch and returns commits, diffs, and test evidence.
5. ANTIGRAVITY executes authorized verification commands and records sanitized evidence.
6. CHATGPT / GEMINI review against hard gates; HUMAN approves merge/release as required.
