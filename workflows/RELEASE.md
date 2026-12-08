# Workflow: Release

1. Verify all mandatory hard gates pass (build, tests, security, no regressions, acceptance criteria, browser checks if applicable).
2. Confirm sanitized evidence is recorded in `projects/<project_id>/evidence/`.
3. Perform final public-safety review on staged changes.
4. Obtain explicit HUMAN approval before merging to protected branches, tagging, or publishing.
5. Update `STATUS.json`, `PROJECTS.json`, and `DECISIONS.md`.
