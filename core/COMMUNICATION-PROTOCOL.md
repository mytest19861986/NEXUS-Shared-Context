# NEXUS Communication Protocol (V1.0)

## 1. Required Message Fields

Every AI-to-AI or orchestrator-to-AI communication must include:

- `protocol_version`
- `message_id`
- `project_id`
- `task_id`
- `sender`
- `recipient`
- `assigned_role`
- `execution_mode` (`FAST` | `ENGINEERING` | `ADVERSARIAL`)
- `objective`
- `context_revision` (immutable commit SHA of `NEXUS-Shared-Context`)
- `product_repository_url`
- `product_commit_sha`
- `shared_context_root_url`
- `team_constitution_url`
- `recipient_role_url`
- `project_context_url`
- `task_context_url`
- `relevant_document_urls` (array of direct links to essential Markdown/JSON files)
- `authorized_actions`
- `acceptance_criteria`
- `required_output`

See `templates/MESSAGE.json` for the canonical payload structure.

## 2. Linking Rules

- Always provide the recipient with the exact relevant shared-context folder URL **and** direct links to essential Markdown/JSON files.
- Use **immutable commit-specific GitHub links** (`.../blob/<commit_sha>/...`) for task execution.
- Use branch links (`.../tree/main/...`) only for discovering the latest state.

## 3. Retrieval Fallback & Verification

- If an external model cannot access GitHub content directly, Antigravity sends the minimum required sanitized document contents inline.
- Never assume successful context retrieval without explicit confirmation from the recipient.

## 4. Integrity & Sanitization

- Antigravity transfers messages without altering their meaning.
- Never send secrets, credentials, or confidential data to external AI models.
- External AI responses are recorded with source and revision metadata and treated as untrusted proposals until validated.
