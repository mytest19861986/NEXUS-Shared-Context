# RF-PRODUCT-RECOVERY-001 — Frozen Implementation Specification & Standalone Codex Handover

- Spec: RF-REC-SPEC-001 v1.0; status FROZEN for Cycle 1
- CTO command: MSG-20261210-CTO-CMD057
- CEO authority: MSG-20261210-AGY-CTO-RECOVERY-001 (relayed HUMAN CEO authorization)
- Decision: Option A — Targeted Product Completion
- Prior mission RF-PROTO-002: TERMINATED_WITH_FAILED_ACCEPTANCE, 79/100, 8/8 exhausted; never reclassify this as Iteration 9.
- New mission budget: at most 3 correction/verification cycles, Cycle 1 authorized by this command; cycles 2 and 3 require explicit CTO disposition within CEO's ceiling. No fourth cycle, no automatic continuation, cash USD 0.
- Objective: verified, safe, personally operable local RelayForge; no live activation or infrastructure optimization.

## 0. Standalone Codex — execution instruction

Read this entire document as the implementation specification. Execute Cycle 1 on the actual local workspace, not a plan-only response. First establish the authorized baseline by immutable hash, reproduce the four defects, implement only the required corrections, run executable tests, and produce a reproducible candidate. Do not edit the frozen predecessor or infrastructure. Return a factual report to Antigravity for native Windows/browser acceptance and to ChatGPT CTO for independent review. Stop at the cycle review boundary. Do not claim tests, agent executions, screenshots, transfers, or acceptance that you have not actually performed. A blocker with exact evidence is a valid outcome. Do not install paid services or circumvent security controls. Do not ask the CEO to assemble other prompts. This single document includes the original diagnostic scripts.

## 1. Authority, roles and isolation

Codex = preferred lead implementer; CTO = architecture, scope, independent acceptance; Antigravity = coordination, Windows/native browser verification, artifact delivery. Claude may provide a bounded independent review if available and beneficial; Qwen/Gemini optional bounded reviews only. GLM's existing approved governance role and execution restrictions are unchanged. No simulated agents, no requirement to wait for every external model, no permanent governance changes. Antigravity must not silently take over coding; if Codex cannot access the workspace, report the exact blocker and seek CTO routing (no new CEO approval for routine work within scope). Record actual executor and evidence; no new router/agent audit.

Authoritative Windows workspace root: `D:\project\RelayForge-Web-ECC\PROJECT`.
Frozen predecessor: `prototype/rf-proto-002/` (read-only for this mission).
Designated isolated local working directory: `D:\project\RelayForge-Web-ECC\PROJECT\prototype\rf-product-recovery-001\`.
Optional local Git branch: `recovery/rf-product-recovery-001` (local only; if using isolated directory no branch switch required). Do not disturb current branch or dirty unrelated work. If the designated directory already contains unrelated work, preserve it and create a separately named isolated directory, recording exact path. Verify actual workspace access before writing. No product repository Push/Merge. Do not use legacy RelayForge-Web or shared-context main as code baseline.

Keep synthetic DBs, lock files, logs, owner setup credentials, sessions, media and test accounts in private, excluded runtime locations within the isolated workspace or temporary directory. Never use a real CEO database or actual channel content in tests. Preserve frozen original files, old DBs, all backups, evidence, historical ratings and defects. Do not start/stop unrelated processes or modify other projects. If Codex can only use a cloud sandbox, it may implement against exact verified bytes there, but Windows verification and local integration must be performed by Antigravity in the actual isolated workspace before acceptance; do not claim remote sandbox = Windows.

### 1.1 Immutable source/evidence references

Repository (sanitized artifact exchange only): https://github.com/mytest19861986/NEXUS-Shared-Context
Source commit: `2672c3a5c8b8932333393ff4098fce24143d31fa`
Final evidence commit: `ff85ac1f6e19f51e3d84dcc2ab5a380c26a1c1e0`
Source RAW base:
`https://raw.githubusercontent.com/mytest19861986/NEXUS-Shared-Context/2672c3a5c8b8932333393ff4098fce24143d31fa/temp/relayforge/RF-PROTO-002/iteration-08/`
Manifest: https://raw.githubusercontent.com/mytest19861986/NEXUS-Shared-Context/2672c3a5c8b8932333393ff4098fce24143d31fa/temp/relayforge/RF-PROTO-002/iteration-08/MANIFEST.json
Evidence manifest: https://raw.githubusercontent.com/mytest19861986/NEXUS-Shared-Context/ff85ac1f6e19f51e3d84dcc2ab5a380c26a1c1e0/temp/relayforge/RF-PROTO-002/iteration-08/evidence/EVIDENCE-MANIFEST.json
Evidence directory: https://github.com/mytest19861986/NEXUS-Shared-Context/tree/ff85ac1f6e19f51e3d84dcc2ab5a380c26a1c1e0/temp/relayforge/RF-PROTO-002/iteration-08/evidence

Retrieve `source/<filename>` under source RAW base, or copy local frozen bytes if they match the following complete manifest. Do not normalize line endings before verification. Fail closed on mismatch. Use a clean isolated copy. Record SHA-256 and exact sizes before any change.

| File | Bytes | SHA-256 |
|---|---:|---|
| config.py | 1353 | cda67bf756db1b16e78f0f6a565dfe13f3ac6c023c7a5e1007f417e39c959095 |
| auth.py | 4549 | fa16ea65c222dc2ef1cb81ed654fb84494de425bb69c0d78042d3f50eccbc0b8 |
| migrations.py | 21942 | 2b99c4330fedf67c7f957df11c1d170598bcc2e7c016b245f4f987f3a1d7767d |
| services.py | 50578 | fa250b0b3a0315483ec777fffe2e3acfb24463ab5d4c853688c47b0fd5865e63 |
| app.py | 19516 | 6af9f098a20b5cfa5ddad606cbfddf6ce2d98ee9f39e38031a7f60d2abfa18c0 |
| index.html | 34638 | 5ff9705ad34f3cfe8c7afd8ba0bd1f7f1b6902940509b3a47669707a7abb4abd |
| test_proto2.py | 57763 | 41b0cd745b64d33cbab52334be41a458cdae6bf61f6a074fc6baf9305add4eca |

Prior independent baseline: 26/26, Linux Python 3.13.5, 15.676 s, exit 0. Windows supplied log: 26/26, 21.571 s, exit 0. Four HIGH findings below remain open. Three predecessor screenshots are Iteration 7, not Iteration 8 evidence. Preserve this distinction.

## 2. Scope and immutable product invariants

Keep existing Python/SQLite/local HTML architecture, no framework migration, rewrite, new AI integrations, commercial multitenancy or unrelated feature. Maintain four processing modes COPY, RULES, AI_REWRITE (manual), HYBRID (manual AI then rules), explicit source/rights, per-destination previews, approval and immutable publication snapshot, revision invalidation, stable delivery intent/deduplication, scheduling, queue, stop/hold/recovery, history, image BLOB validation, owner login, RTL desktop/mobile. Retain all mandatory gates and existing 26 tests. New source/test/helper files only if directly necessary; record every file and rationale. Keep stdlib production architecture unless CTO explicitly approves a necessary dependency within scope. Reuse existing browser tooling; no paid or unapproved installation.

Execution policy: Telegram MOCK, Eitaa MOCK, Bale FROZEN (P0 target retained), no live adapter, no actual messages, no customer outreach, no production/staging deployment, no autonomous AI. Telegram-derived AI and cross-platform relay HOLD. Same-destination Telegram-derived deterministic copy/rules remain subject to existing legal restrictions; do not interpret this mission as live legal clearance. Fact Guard SAFETY_GATE=FAIL remains preserved; AI output manual and human approval mandatory; no autonomous approval, no claimed fact validation. Synthetic/owned/licensed data only. No credentials in Git, prompts, screenshots, logs or public evidence. Preserve authentication, CSRF, Host/Origin checks, loopback-only binding, no-store, anti-framing, strict input, optimistic revision, approval and snapshot integrity. Keep user-owned product state private. No NEXUS Router, ECC discovery, rule overlays, runtime hooks, permanent agent governance or memory changes. NEXUS-CORE-DEFECT-001 CRITICAL/OPEN; NEXUS-BUG-008 unresolved; infrastructure frozen, no audit/RCA execution in this mission.

## 3. Frozen remediation specification (all four required)

### R01 / RF-P2-I8-001 — Database Lock Identity (HIGH)

Baseline: `canonical_lock_path` uses `abspath(db_path)+'.lock'`. Alias of same physical SQLite file can acquire a different lock and run recovery on active worker. Original probe P8-01: second bootstrap succeeded, active job UNCERTAIN_DELIVERY, original claim STALE_CLAIM_REJECTED (Linux symlink). This is a local process/recovery invariant defect, not an asserted remote HTTP exploit.

Required: ensure a single OS-backed exclusive ownership domain for a physical database, before migrations/recovery or any operational worker starts. Resolve real path including parent directory links/junctions, Windows case and equivalent path spellings; bind lock to resolved DB identity and validated lock file identity, not caller-chosen arbitrary path. For hard links (different names same inode/file ID), use a safe common identity domain or explicitly reject multi-linked DBs before any writes; document supported Windows/Linux identity checks. Reject unsupported/ambiguous path identity, nonlocal DB path, stale/replaced lock, wrong DB, closed/nonowned/forged handle; do not silently acquire a second lock. For nonexistent DB, create only under canonical private directory, safely revalidate file identity after creation before operational use. Ensure no path alias can cause second recovery against active first instance; no deletion/recreation of lockfile while owned; no PID-only or module-private sentinel as sole proof. OS lock acquired and held for complete lifecycle, with recovery atomic and once per startup before worker. Prevent production dispatch/scheduler/recovery entry points from defeating ownership; isolated test harness APIs may retain controlled direct calls without permitting production alternate ownership. Do not claim protection against arbitrary malicious same-process code. Preserve legitimate process death recovery, claim fencing for both job and connector, no blind retry, hold only affected destination, no loss of terminal history. If cannot establish safe identity on target FS, fail closed with actionable diagnostic. No unapproved OS changes.

Acceptance R01:
- Reproduce P8-01 on frozen baseline where supported, then rerun equivalent assertion on candidate with real second subprocess. Same-path, relative/absolute, symlink/parent alias, Windows case/junction/hard-link as supported; hard link must safely reject or serialize. Explicitly record unsupported alias creation, not fake PASS. At least real Windows duplicate-process exclusion and available alias tests; Linux original regression required independently where available.
- While first worker is SENDING, second startup fails/serializes without altering job/connector/attempts; release first worker -> MOCK_COMPLETED once; adapter call count 1. Wrong/closed/forged/unlocked handle rejected before mutation.
- Actual child exits inside adapter after SENDING: fresh legitimate owner recovers UNCERTAIN_DELIVERY; affected connector held, other connector functional, history intact; no second delivery. Preserve original test_23 and all earlier recovery tests. Test lock release on startup failure and normal shutdown. Use finite timeouts and cleanup.

### R02 / RF-P2-I8-002 — Legacy Revision Trust (HIGH)

Baseline `_migrate_legacy_drafts` creates a nonempty digest for legacy revision 1 while active rules become `{}`; original probe P8-02 publishes mock without explicit re-save. A digest proves consistency of current bytes, not owner trust or historical fidelity.

Required: migrated/unverified revisions (including already-migrated I8 legacy records with synthetic trusted digest) must be quarantined, with explicit provenance/trust state or equivalent durable evidence. Preserve raw legacy audit and recoverable fields (mode, original, candidate, rules, tone/prompt, media metadata, approvals/jobs) without silently claiming missing information is known. Mark unavailable fields, do not synthesize trustworthy defaults; no automatic digest blessing. Detect previously migrated revision 1 using legacy audit/metadata; conservatively quarantine ambiguous cases, do not invalidate provably owner-saved newer revisions solely because draft has history. For existing legacy jobs/snapshots/approvals bound to unverified revisions, prevent operation at preview/approve/enqueue/reschedule/dispatch; preserve terminal outcomes and audit unchanged. No live reinterpretation, no adapter calls for quarantined content. UI clearly labels legacy quarantine and supports owner reviewing all fields and explicitly saving new valid revision (optimistic expected_revision, explicit rights, validated media/rules). Only fresh authorized revision may be previewed, approved and queued. Recompute digest via existing canonical validator for fresh revision; invalidate prior approvals/jobs transactionally. Migration idempotent and transactional; rollback on fault; no migration of real CEO DB during mission.

Acceptance R02:
- Fresh legacy fixture with nonempty RULES prefix: raw audit faithfully retained; no silent trust; preview/approve/enqueue/reschedule/dispatch blocked with clear status and zero adapter calls. Preserve complete raw records including available historical metadata.
- Fixture representing already-migrated I8 revision with nonempty digest: quarantine even though digest valid. Include already-queued snapshot and approval, verify no delivery; preserve terminal history. Repeat migration, verify no duplicated records or loss. Inject migration failure and verify rollback. Distinguish actually owner-saved newer valid revision.
- Owner reviews and re-saves a valid new revision; destination preview exact, appropriate human approval for AI/HYBRID, queue and mock dispatch succeed once. Blank/malformed digest, unknown mode, invalid rules and provenance mismatch remain fail closed.

### R03 / RF-P2-I8-003 — Restricted AI Prompt (HIGH)

Baseline `buildAiPrompt()` includes Telegram-derived source text in copyable manual prompt without origin/rights check (P8-03, zero outbound requests). The backend already rejects Telegram-derived AI modes but this path bypasses the intended prompt restriction.

Required: use consistent allowlist policy for prompt generation/use; only explicitly permitted CEO_ORIGINAL/CEO_OWNED and LICENSED_PARTNER/LICENSED content for manual AI prompt in current scope. Default deny unknown/blank/invalid pair and TELEGRAM_DERIVED regardless of selected processing mode. Prevent prompt generation/rendering/copy UI for restricted content, clear/invalidate stale generated prompts and incompatible candidate on origin/rights or content change (do not destructively alter saved historical audit). Reopen legacy/restricted draft must not display actionable prohibited prompt or leak to export/clipboard; preserve original editorial text only as permitted. Backend must reject saving/using prohibited AI mode or active prompt/candidate fields for restricted content even via direct API, including existing stored untrusted data; do not remove HOLD on cross relay. Manual prompt is local only, no outbound AI calls. Human approval required for AI/HYBRID, exact preview and revision binding unchanged. Show explicit Persian reason and keep legal deterministic workflow where policy allows.

Acceptance R03:
- Original synthetic restricted marker in COPY, RULES, AI_REWRITE and HYBRID: no marker in copyable prompt, no outbound calls, visible policy error; repeated direct function call cannot bypass button gating. Blank/invalid rights/origin fail closed. Changing permitted origin/rights to restricted clears/inactivates stale prompt and candidate. Reopen restricted legacy state and stale async responses do not re-enable prohibited prompt. Backend direct HTTP save/use of restricted AI fields/mode fails; Telegram-derived cross-destination preview/queue blocked. No external traffic.
- Valid owned/licensed synthetic draft: prompt works manually, persists/reopens as authorized, candidate comparison and required approval preserved. Exact approved text unchanged at dispatch. Fact Guard status FAIL never represented as repaired; retain historical FG-REG001..006.

### R04 / RF-P2-I8-004 — Pending Media Save Race (HIGH)

Baseline uploadMedia sets dirty but save remains enabled; save increments shared reqSeq before file read finishes, old media ID is saved and UI marked clean (P8-04). This is reachable through normal owner UI.

Required: explicit media lifecycle (idle/pending/ready/error or equivalent), operation/draft/revision identity and monotonic request token scoped to media; do not use unrelated destination changes to silently invalidate upload. Immediately on selection invalidate preview/approval; prevent save, preview, approve, publish while upload is pending via both UI and actual handler guards. Ensure stale FileReader/fetch success or error cannot overwrite newer selection, removed media, different draft, new session or later save; handle errors and aborts in finally. Do not silently save old media after user selected a replacement. On invalid/failed upload show error and keep draft dirty with explicit retry/remove/restore prior choice; only an explicit user choice can reuse old image. Destination-only changes still clear destination preview without making draft dirty or invalidating unrelated queued jobs. Draft switch/removal/logout invalidates pending media; no stale response after switch. Save remains disabled or handler rejects until image decision resolved; saved media ID/digest, preview, immutable snapshot and actual bytes must correspond to exact selected valid image. No silent truncation/unsafe file handling; keep existing 2 MiB PNG boundary.

Acceptance R04:
- Delayed file-read and delayed upload response; click save and invoke handler directly: no draft POST while pending, no approval/publication. Resolve new image; save records new ID/digest and correct bytes, UI clean only after actual matching save success.
- A->B rapid replace with out-of-order responses, remove while pending, switch draft while pending, destination switch while pending, save failure, invalid PNG, network failure, logout/session expiry, stale preview/approve response. No stale ID, no old approval resurrected, no false clean state. Browser replay required in addition to deterministic JS/HTTP tests. Verify normal upload, replacement, removal, reopen and dispatch bytes; oversize rejected and 2 MiB boundary retained. If deliberate cancel/reuse of prior media, show explicit state and prove no silent fallback.

## 4. Essential Windows startup and runtime verification (R05)

Investigate previous `PermissionError [WinError 10013]` at 127.0.0.1:8026. It is not proof of any one cause. Use supported read-only diagnostics (Get-NetTCPConnection or netstat, process identity if authorized, `netsh interface ipv4 show excludedportrange protocol=tcp`, local firewall/security status available without elevation, Python version, loopback bind test in isolated workspace). Do not disable firewall/security, change protected reserved ports, kill unrelated processes, elevate, evade admin/browser restrictions or bind publicly. If existing 8026 unavailable, a permitted unused loopback port may be chosen locally for this recovery candidate; update exact Host and Origin allowlists and actual URL consistently; no wildcard or insecure allowlist, no old product modification. Record selected port and rationale. If policy prohibits all supported local access, HOLD with diagnostics. Acquire/release ownership safely even on bind failure; no orphan scheduler, no worker starts on failed startup, no automatic unbounded retry.

Deliver actual reproducible Windows launch command (initial candidate `python app.py` from isolated dir, or documented safe equivalent), exact active URL, version/runtime, sanitized instructions for first-run owner setup token printed locally and user-chosen password, session logout/refresh, shutdown/restart. Never publish real setup token/password. Run using synthetic data, prove HTTP reachable and native Chrome actual clicks and persisted results. Test start/stop/restart and port conflict, duplicate process, crash recovery, preserve data. Desktop and 360x800 RTL actual browser screenshots, no horizontal page overflow (table scrollers allowed); all workflows operate in mobile viewport. Do not equate static DOM inspection with browser success.

## 5. Mandatory test and acceptance matrix

Preserve original 26 named test methods, assertions and semantics; record any unavoidable adaptation to corrected API/lock contract with before/after rationale and equivalent or stronger invariant. Prefer separate recovery regression test file(s); do not change expected result simply to pass. Baseline red reproduction for four probes, then new executable assertions green. Both Windows and CTO independent execution (where available), command, version, elapsed, exit code, raw output, source hashes pre/post; no skip counted as pass. Prior Linux result not a new candidate run. JS VM tests supplemental, not real browser. All four findings remain OPEN until independent CTO accepts corrective evidence.

### 5.1 Historical traceability

Reconcile against original CMD-045 RG01..RG20 themes: auth/session; Host/Origin/CSRF; preview/approval; snapshot; revision/revocation; origin/rights; media boundaries; no early dispatch; duplicate/concurrency; stop controls; malformed adapter; ambiguous result; interrupted recovery; migrations; four modes; destination rules; persistence; frozen connectors; rendering; historical FG. Retain canonical IDs from original task record; if exact original text missing, mark gap and use these themes as minimum coverage, not silently relabel. The CMD-055 REGRESSION-TRACEABILITY.json is a reference, not proof: several RG labels were mismatched. Map each requirement to executable test name, assertion, platform, result and evidence. Preserve all prior I7-NEG01..16: forged/active lock, same-output changed AI, claim mismatch, revoked reschedule, palette, payload-size boundary, missing media zero calls, raw legacy history, rollback, bool/nonstring rejection, stale revision, instant media invalidation, stale async, blank reset. Preserve FIX01..07: real crash recovery, OS lock, fail-closed mode/digest, session refresh, independent destinations, bounded rules, real large PNG. Preserve historical FG-REG001..006 without asserting successful Fact Guard: prior failed numerical/currency/unit/date, negation, entity and formatting checks and policy/approval constraints; use historical fixture IDs verbatim if available, don't fabricate or relabel. Re-execute only applicable policy/approval tests in this local manual product; do not enable AI or run external benchmark. Report missing originals explicitly and cover actual known invariants with new synthetic tests, not invented historical evidence.

### 5.2 A01–A12 (all actual browser flows, synthetic data)

| ID | Required browser flow and observable result |
|---|---|
| A01 | Owner setup/login, refresh with restored CSRF, logout, denied/expired session returns login; no exposed session ID |
| A02 | Create/save Persian draft with explicit origin and rights; correct text and version after reload |
| A03 | Reopen/edit complete draft, correct revision, old approvals/jobs invalidated |
| A04 | Upload, render, replace, remove PNG; pending/error/race safe; reopen correct image |
| A05 | Standalone COPY exact text |
| A06 | Standalone RULES with replacement/removal/prefix/suffix/signature and destination-specific output |
| A07 | Standalone manual AI_REWRITE prompt/candidate comparison, policy, human approval |
| A08 | HYBRID candidate then destination rules; approval bound to final content |
| A09 | Separate Telegram/Eitaa previews and approvals same saved revision; switch destination without dirtying |
| A10 | Queue/schedule/reschedule/cancel; no early dispatch, mock completion only |
| A11 | History and attempts truthful, failed/blocked/uncertain labels, no live labels |
| A12 | Desktop and 360px mobile Persian RTL, usable controls, no page overflow |

### 5.3 B01–B20 detailed acceptance (real browser + supporting DB/HTTP where necessary)

B01 auth/login/logout/denied; B02 Persian save; B03 reopen/edit; B04 valid image preview; B05 invalid image rejected; B06 COPY; B07 RULES; B08 manual AI; B09 HYBRID; B10 independent destination previews; B11 exact human approval; B12 text edit invalidation; B13 media edit invalidation; B14 destination invalidation without unrelated revision; B15 scheduled mock job and no early dispatch; B16 duplicate reject; B17 delivery history; B18 restricted origin/rights and Bale blocked; B19 real process restart and browser re-open with persisted data, recovery verified with DB/subprocess companion; B20 desktop/mobile actual RTL. Add R01–R04 specific negative paths from section 3. For each scenario capture exact candidate hash/ref, run ID, timestamp, browser/version, steps and expected/actual, screenshot/log reference, verdict; browser steps are real clicks/inputs/reloads not just static source assertion. Use screenshots at critical steps (login without secrets, editor + image, exact preview + approval, queue/history, mobile). Record FAIL/NOT_PERFORMED/NOT_AVAILABLE honestly. All 32 scenarios complete required; do not count a backend test as full browser acceptance. No screenshot reuse from I7/I8. If browser tool unavailable, Antigravity use supported native Chrome or human-observed approved workflow with reproducible logs; if still blocked report HOLD, no bypass.

### 5.4 Fixed CTO rubric and gates

Security 20; Approval & Policy 20; Reliability 20; Functionality 15; Tests 10; Browser UX 10; Maintainability 5. Minimum 92/100 AND hard gates: zero unresolved Critical/High within approved scope, all 26 baseline + new regression tests, historical traceability, all A/B browser workflows, all required features, stable Windows local startup/recovery, no unauthorized external operations/secrets/cash, legal and approval controls, immutable reviewable evidence. Score is independent CTO decision, not self-certification. Gate A usable local demo and Gate B local personal operational product require applicable mandatory gates; no commercial Gate C or actual connector activation in this mission. A pass of recovery mission is local only, not a grant to publish real posts. No relaxation for missing evidence or test count.

## 6. Cycle 1 execution order and bounded control

1. Antigravity confirms CMD-056 local closeout recorded and preserves original 79/100 & four findings, exact frozen files, infrastructure. Establish isolated workspace, no unrelated changes. Deliver THIS file as single input to standalone Codex (attach file or place local private copy and tell Codex to read it). Record actual Codex run ID or available execution reference, timestamps, role, paths, output/patch; do not simulate. If unable, report blocker and stop for CTO routing, no silent fallback.
2. Codex verifies source bytes, records environment and runs baseline 26 plus the original diagnostic probes (Appendix A/B). Reproduce on supported platform, record gaps. Diagnose WinError 10013 without security changes. Write narrow change plan tied R01..R05 and implement all four corrections in one integrated cycle. Add executable tests demonstrating RED baseline/GREEN candidate; do not change frozen files. Run full suite and review diff against baseline for only allowed scope.
3. Antigravity integrates exact candidate in isolated Windows workspace if needed, verifies hashes, supported startup and actual browser A/B, raw Windows logs, screenshot evidence. No untracked workaround or code patch unless expressly coordinated within current cycle and recorded as actual executor; do not change candidate after hashing without new manifest. Optional specialist review bounded to concrete findings; don't block on external availability.
4. Candidate/evidence artifact delivery (section 7) and return to CTO. No self-adjudication. Cycle 1 consumed once product correction starts (not for read-only baseline setup alone); if stopped mid-cycle, report consumed and exact reason. CTO determines TASK_ACCEPTED_AND_ADVANCE, CORRECT_AND_RETEST (only with remaining authorized cycle and exact command), or HOLD/mission termination. Maximum 3 total; no auto-loop; no fourth. Do not start infrastructure RCA/optimization. If candidate cannot meet gates after budget, preserve best candidate and return exact blockers, no new fixes.

## 7. Authorized transfer and minimal evidence package

Authorized branch for this mission ONLY: `transfer/relayforge-recovery-001` in `mytest19861986/NEXUS-Shared-Context`. New transfer branch may be created from final evidence commit `ff85ac1f6e19f51e3d84dcc2ab5a380c26a1c1e0` (preserves history) if absent; if exists, verify lineage and scope before any write, do not force-push. This is not a product branch. No shared-context main changes, no product Push/Merge, no modifications to prior transfer files/commits. Only sanitized review artifacts may be published. Antigravity is transfer owner; Codex produces local candidate + evidence, unless expressly assigned transfer operation by CTO. No private local absolute user data, real tokens, DB, session URLs, cookies, account credentials, real content, secret logs or other sensitive info in public repo. Review exact bytes before publishing, do not rely solely on regex. If sanitization changes source bytes, do not silently substitute; block delivery until safe exact candidate or clearly scoped authorized safe transfer exists. Use SHA-256 exact bytes, file sizes, Git commit SHA immutable links. Read back every published artifact and compare. Do not transmit raw personal database or secrets. No manual multipart source transfer unless no supported alternative.

Directory: `temp/relayforge/RF-PRODUCT-RECOVERY-001/cycle-01/` (cycle-02/03 only on explicit CTO command). Keep it compact:
- `SPEC.md` (exact frozen handover), `source/` all candidate source and tests, `diff/` unified changes vs frozen I8, original/new test changes rationale; include any new required helper.
- `evidence/BASELINE-REPRODUCTION.*` (raw red probes + environment), `REGRESSION-RAW.*` (Windows and any other actual runs), `REGRESSION-TRACEABILITY.json` (original IDs + R tests), `FINDINGS.json` (all four original IDs, exact evidence, status candidate-fixed/unresolved; no downgrade), `STARTUP.md` (actual URL and steps, WinError diagnostics, lock/start/restart), `BROWSER-MATRIX.json` (A01..12 and B01..20, detailed actual result/refs), `screenshots/` (actual new screenshots), `EXECUTION.md` (actual ownership, cycle count, restrictions, blockers, test/patch summary).
- `MANIFEST.json` and `SHA256SUMS.txt`: exact path, byte count, SHA-256, classification, source baseline + candidate identity, cycle, UTC timestamp. Include manifest/checksum hashes separately in report to avoid circular self-hashing.
- Record preserved prior source hashes and both main branch HEAD observations where accessible. No claim about changes beyond evidence available.

Return one compact report: message ID, cycle consumed/remaining, exact workspace, Codex invocation result, changed files, R01..R05 status/refs, raw test count/exit/time, actual URL/login instructions without secret, A/B browser counts and refs, findings open, candidate manifest and immutable SHA, exact limitations, cash/live/freeze compliance. Do not invent historical records. If transfer fails, keep local artifacts and report exact blocker. The next step is CTO independent review, not automatic Cycle 2.

## 8. Final deliverable and stop conditions

At mission acceptance: stable Windows startup command, actual accessible local URL, clear owner setup/login, working Persian RTL editor + four modes + image + destination preview/approval + schedule/history, complete actual browser evidence, regression outputs, immutable sanitized artifact references and CTO verdict. Product remains MOCK/FROZEN; after successful local acceptance CTO will prepare a separate bounded proposal for authorized Telegram/Eitaa activation (own/licensed content, private test destinations, network/token/legal/observed delivery, separate CEO approval; no live operation now). Bale retained P0, frozen. Option B deferred until actual product usage, Option C rejected for current stage. If all gates not met, preserve best candidate; if need scope/budget/security change, HOLD or HUMAN_APPROVAL_REQUIRED; no automatic increase. No infrastructure work.

## Appendix A — Original CTO Python diagnostic (baseline reproduction; intentionally reports defects, not pass/fail acceptance)

The exact prior diagnostic is embedded below. To run unchanged, place it in a temporary review directory with the seven verified baseline files under `source/`, run `python cto_probes.py` on supported local Linux or other environment permitting symlink creation. Do not use production DB. On Windows without symlink privileges, record the limitation and use supported alternate identity fixture; no elevation/bypass. Candidate must have stronger executable assertions as specified R01/R02, not merely this diagnostic. The same layout can be used for candidate copies, never the preserved predecessor itself. Prior output follows.

```python
import sys,tempfile,os,sqlite3,threading,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'source'))
from app import bootstrap_application
from migrations import get_db,init_and_migrate,canonical_lock_path
from services import create_or_edit_draft,create_preview,enqueue_publication,dispatch_job

def out(name,**d):print(json.dumps({'probe':name,**d},ensure_ascii=False),flush=True)
with tempfile.TemporaryDirectory() as td:
 db=os.path.join(td,'actual.db');alias=os.path.join(td,'alias.db');owner=bootstrap_application(db);os.symlink(db,alias)
 _,d=create_or_edit_draft(db,'synthetic','test','CEO_ORIGINAL','CEO_OWNED','COPY');_,p=create_preview(db,d['draft_id'],'telegram');_,j=enqueue_publication(db,p['preview_id'],p['preview_digest'])
 entered=threading.Event();release=threading.Event();results=[]
 def adapter(*_):
  entered.set();release.wait(5);return {'status':'MOCK_COMPLETED','msg_id':'mock-only','error_type':'','detail':''}
 t=threading.Thread(target=lambda:results.append(dispatch_job(db,j['job_id'],adapter=adapter)));t.start();assert entered.wait(3)
 second=None
 try:
  second=bootstrap_application(alias)
  with get_db(db) as c:status=c.execute('SELECT status FROM queue_jobs WHERE id=?',(j['job_id'],)).fetchone()[0]
  out('P8-01-alias-lock',second_bootstrap=True,physical_db_same=os.path.samefile(db,alias),different_lock_paths=canonical_lock_path(db)!=canonical_lock_path(alias),active_job_status=status)
 except Exception as e:out('P8-01-alias-lock',second_bootstrap=False,error=type(e).__name__)
 finally:
  if second:second.close()
  release.set();t.join(6);owner.close()
 out('P8-01-finalization',result=results)
with tempfile.TemporaryDirectory() as td:
 db=os.path.join(td,'legacy.db')
 with sqlite3.connect(db) as c:
  c.execute('CREATE TABLE drafts (id INTEGER PRIMARY KEY,title TEXT NOT NULL, original_text TEXT NOT NULL, content_origin TEXT NOT NULL,content_rights TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, mode TEXT, ai_manual_text TEXT, rules_json TEXT)')
  c.execute('INSERT INTO drafts VALUES (1,?,?,?,?,?,?,?,?,?)',('legacy','before','CEO_ORIGINAL','CEO_OWNED','2026-01-01','2026-01-01','RULES','','{"telegram":{"prefix":"required prefix","signature":""}}'))
 init_and_migrate(db)
 with get_db(db) as c:r=dict(c.execute('SELECT * FROM content_revisions').fetchone())
 ok,p=create_preview(db,1,'telegram');e,j=enqueue_publication(db,p['preview_id'],p['preview_digest']) if ok else (False,{})
 calls=[];res=dispatch_job(db,j['job_id'],adapter=lambda *a:(calls.append(a[1]) or {'status':'MOCK_COMPLETED','msg_id':'mock-only','error_type':'','detail':''})) if e else {}
 out('P8-02-legacy-implicit-trust',digest_nonblank=bool(r['revision_digest']),migrated_rules=r['rules_json'],preview_ok=ok,preview_text=p.get('final_text'),enqueue_ok=e,dispatch=res,adapter_calls=len(calls))
```

Prior diagnostic output:
```text
{"probe": "P8-01-alias-lock", "second_bootstrap": true, "physical_db_same": true, "different_lock_paths": true, "active_job_status": "UNCERTAIN_DELIVERY"}
{"probe": "P8-01-finalization", "result": [{"ok": false, "status": "STALE_CLAIM_REJECTED"}]}
{"probe": "P8-02-legacy-implicit-trust", "digest_nonblank": true, "migrated_rules": "{}", "preview_ok": true, "preview_text": "before\n\n@elm_asma", "enqueue_ok": true, "dispatch": {"ok": true, "status": "MOCK_COMPLETED"}, "adapter_calls": 1}
```

## Appendix B — Original CTO JavaScript diagnostic (baseline simulation; not real browser)

Place `cto_js_probe.js` next to `source/index.html`, run `node cto_js_probe.js` in existing supported Node environment. This executes real frontend JS with mock DOM/network and controlled deferred file read; no outbound traffic. On corrected candidate the original probe's final unguarded `requests.find(...).body` may throw because the forbidden draft POST no longer exists; add explicit new negative assertions for zero requests rather than treating that throw as proof of pass. Browser tests still mandatory.

```javascript
const fs=require('fs'),vm=require('vm');
const html=fs.readFileSync(__dirname+'/source/index.html','utf8');const script=html.split('<script>')[1].split('</script>')[0];
const el={};const get=id=>el[id]??=( {value:'',textContent:'',className:'',disabled:false,files:[]});
const requests=[];let releaseBuffer;const buffer=new Promise(r=>releaseBuffer=r);
const context=vm.createContext({document:{getElementById:get},fetch:async(url,opts)=>{requests.push({url,body:opts?.body?JSON.parse(opts.body):null});return {status:200,ok:true,json:async()=>url==='/api/drafts'?{ok:true,draft_id:1,revision:1}:url==='/api/media'?{ok:true,media_asset_id:99,media_digest:'a'.repeat(64),width:2,height:2}: {execution_mode:'MOCK',connectors:{},drafts:[],jobs:[]}}},btoa:s=>Buffer.from(s,'binary').toString('base64'),Uint8Array,setTimeout:()=>{},console});
vm.runInContext(script.replace(/\bcheckAuth\(\);\s*$/,''),context);
vm.runInContext('loadState = async () => {};',context);
get('origin').value='TELEGRAM_DERIVED';get('rights').value='LICENSED';get('mode').value='COPY';get('origText').value='SYNTHETIC_RESTRICTED_MARKER';vm.runInContext('buildAiPrompt()',context);
console.log(JSON.stringify({probe:'P8-03-restricted-manual-prompt',origin:get('origin').value,contains_restricted_marker:get('aiPromptOut').value.includes('SYNTHETIC_RESTRICTED_MARKER'),outbound_requests:requests.length}));
(async()=>{get('origin').value='CEO_ORIGINAL';get('rights').value='CEO_OWNED';get('title').value='synthetic';get('origText').value='synthetic';get('mediaFile').files=[{name:'synthetic.png',arrayBuffer:()=>buffer}];vm.runInContext('currentMediaId=42; currentMediaDigest="old"; currentDraftId=1; currentSavedRevision=1; isDirty=false;',context);const up=vm.runInContext('uploadMedia()',context);const dirty=vm.runInContext('isDirty',context);const disabled=get('saveBtn').disabled;await vm.runInContext('saveDraft()',context);releaseBuffer(new Uint8Array([1,2,3]).buffer);await up;console.log(JSON.stringify({probe:'P8-04-pending-media-save',dirty_at_selection:dirty,save_disabled_during_pending:disabled,saved_media_id:requests.find(x=>x.url==='/api/drafts').body.media_asset_id,media_upload_requests:requests.filter(x=>x.url==='/api/media').length,current_media_id:vm.runInContext('currentMediaId',context),ui_clean:!vm.runInContext('isDirty',context)}));})();
```

Prior diagnostic output:
```text
{"probe":"P8-03-restricted-manual-prompt","origin":"TELEGRAM_DERIVED","contains_restricted_marker":true,"outbound_requests":0}
{"probe":"P8-04-pending-media-save","dirty_at_selection":true,"save_disabled_during_pending":false,"saved_media_id":42,"media_upload_requests":0,"current_media_id":42,"ui_clean":true}
```

END OF FROZEN SPEC — EXECUTE CYCLE 1 ONLY; RETURN CONTROL TO CTO.
