# Browser Execution Evidence (RF-PROTO-002 Iteration 8)

- **Target URL**: `http://127.0.0.1:8026/` (synthetic demo DB, CEO DB untouched)
- **Browser**: Live Chrome via `chrome-devtools-mcp`
- **Verified Runtime Checks (Iteration 8)**:
  - Login + Page Reload (`navigate_page reload`): `studioVisible=true`, `hasCsrf=true`, `cookieHasSessionId=false`, `execModeBadge="حالت اجرا: MOCK | هزینه: $0"`.
  - Multi-destination workflow (`FIX-05`): Saved one `HYBRID` draft, generated Telegram preview & scheduled (`telegram:SCHEDULED`), switched `#dest` to Eitaa (`onDestinationChange()`), confirmed `isDirtyAfterSwitch=false` & `previewCleared=true`, generated Eitaa preview & scheduled (`eitaa:SCHEDULED`).
  - Media replace & remove: Uploaded 100x60 PNG, replaced with 80x50 PNG (`isDirty=true`, `approvalCleared=true`), removed via `removeMedia()` (`mediaId=0`, `imgHidden=true`).
- **Screenshots**:
  - Available in `../screenshots/` (commit `2672c3a5c8b8932333393ff4098fce24143d31fa`):
    * `01_dashboard_connectors.png` (Iteration 7)
    * `02_editor_image_preview_approval.jpg` (Iteration 7)
    * `03_queue_and_history.jpg` (Iteration 7)
  - Iteration 8 dedicated screenshots & 360px mobile screenshot: `NOT_AVAILABLE` (`chrome-devtools-mcp` `take_screenshot` timed out after 3m0s on mobile viewport; `360x800` layout check passed via `evaluate_script` with `scrollWidth=360`).
