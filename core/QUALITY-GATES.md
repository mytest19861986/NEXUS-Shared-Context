# NEXUS Quality Gates (V1.0)

## 1. Mandatory Hard Gates

Hard gates **never** get overridden by numerical evaluation scores:

1. Successful build (when applicable).
2. Required automated tests passing.
3. No unresolved critical security vulnerabilities.
4. No regressions in existing verified behavior.
5. All approved acceptance criteria satisfied.
6. Actual browser verification for critical UI flows.
7. No secret or sensitive data exposure.
8. No fabricated evidence or simulated tool outputs.

## 2. Evaluation Thresholds

- Default expert evaluation threshold (ADVERSARIAL mode): **92 / 100** (overridable per task by Human or ChatGPT, e.g., 96 / 100).
- Numerical scores are advisory unless all mandatory hard gates pass.

## 3. Stop Conditions

Stop execution and escalate when:
- All acceptance criteria and hard gates pass.
- Repeated non-progress occurs.
- Iteration budget is exhausted (`FAST`: 2, `ENGINEERING`: 4, `ADVERSARIAL`: 8).
- Required permissions, tools, or product decisions are missing.
