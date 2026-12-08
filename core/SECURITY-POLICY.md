# NEXUS Public Repository Security Policy (V1.0)

## 1. Public Disclosure Assumption

Both `NEXUS-Shared-Context` and product repositories configured as `PUBLIC` must be treated as permanently disclosed to the public internet.

## 2. Strictly Prohibited Content

Never commit, push, or transmit to external AI models:

- API keys, access tokens, OAuth tokens, or session cookies
- Passwords, passphrases, or private cryptographic keys (`*.pem`, `*.key`)
- Environment secret files (`.env`, `.env.local`, etc.)
- Personal identifiable information (PII) or customer records
- Sensitive internal URLs, private IPs, or local machine metadata
- Unredacted security vulnerabilities or exploit payloads
- Raw confidential conversations or private transcripts
- Proprietary third-party material without license
- Complete ECC local memory vaults (`.ecc/memory/`)

## 3. Operational Controls

- Maintain strict `.gitignore` rules in every repository.
- Review all staged files before every commit.
- Scan Git history before making any existing repository public.
- Stop immediately and alert the Human if sensitive content is detected.

## 4. Source of Truth Separation

- **Product Repository**: Authoritative application code, tests, and approved technical docs.
- **NEXUS-Shared-Context**: Authoritative public team coordination, task status, decision references, and sanitized evidence.
- **ECC Memory**: Local operational memory and session continuity (never auto-published).
