# Workflow: Security Review

1. Trigger `ADVERSARIAL` mode for auth, authz, tenant isolation, payments, or public repository exposure.
2. Scan staged files, diffs, and Git history for secrets, tokens, PII, or unredacted findings.
3. QWEN and GEMINI independently audit threat surfaces and evidence.
4. Any unresolved critical security vulnerability fails the mandatory hard gate and blocks release.
