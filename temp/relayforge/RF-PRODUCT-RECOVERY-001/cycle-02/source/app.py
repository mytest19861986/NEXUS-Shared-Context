import json
import os
import secrets
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

from auth import get_session_csrf, is_owner_configured, login_owner, logout_session, setup_owner, validate_session
from config import (
    ALLOWED_HOSTS,
    ALLOWED_WEB_ORIGINS,
    BASE_DIR,
    DB_PATH,
    HOST,
    HTML_PATH,
    MAX_BODY_BYTES,
    MAX_MEDIA_HTTP_BYTES,
    MEDIA_DIR,
    PORT,
    SERVER_EXECUTION_MODE,
)
from migrations import ProcessLockHandle, acquire_process_lock, canonical_lock_path, get_db, init_and_migrate, recover_with_lock
from services import (
    approve_preview,
    cancel_job,
    create_or_edit_draft,
    create_preview,
    enqueue_publication,
    is_valid_int_id,
    load_verified_media,
    permits_manual_ai,
    reschedule_job,
    revoke_approval,
    run_scheduler_tick,
    save_media_asset,
    validate_rules_schema,
)


class AppState:
    def __init__(self, db_path: str = DB_PATH, execution_mode: str = SERVER_EXECUTION_MODE, setup_token: str = ""):
        self.db_path = db_path
        self.execution_mode = execution_mode
        self.setup_token = setup_token or secrets.token_urlsafe(18)


def _parse_int_id(val: object, allow_none: bool = False) -> tuple[bool, int | None]:
    if val is None and allow_none:
        return True, None
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        return False, None
    return True, val


def make_handler(state: AppState):
    class Proto2Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, data: dict, extra_headers: dict | None = None):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _get_session_id(self) -> str:
            raw_cookie = self.headers.get("Cookie") or ""
            c = SimpleCookie()
            c.load(raw_cookie)
            return c["rf_session"].value if "rf_session" in c else ""

        def _validate_host_origin(self, require_json: bool = False) -> tuple[bool, int, str]:
            host = (self.headers.get("Host") or "").strip()
            if host not in ALLOWED_HOSTS:
                return False, 403, "Forbidden Host"
            origin = (self.headers.get("Origin") or "").strip()
            if origin and origin not in ALLOWED_WEB_ORIGINS:
                return False, 403, "Forbidden Origin"
            if require_json:
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/json":
                    return False, 415, "Content-Type must be application/json"
            return True, 200, ""

        def _require_auth(self, require_csrf: bool = True) -> tuple[bool, int, str]:
            sid = self._get_session_id()
            csrf = (self.headers.get("X-CSRF-Token") or "").strip()
            if not validate_session(state.db_path, sid, csrf, require_csrf=require_csrf):
                return False, 401, "Authentication required"
            return True, 200, ""

        def _read_json(self, max_bytes: int = MAX_BODY_BYTES) -> tuple[bool, int, dict | str]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return False, 400, "Invalid Content-Length"
            if length <= 0 or length > max_bytes:
                if 0 < length <= 262144:
                    self.rfile.read(length)
                return False, 413 if length > max_bytes else 400, "Invalid payload size"
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("JSON object required")
                return True, 200, data
            except Exception:
                return False, 400, "Malformed JSON"

        def do_GET(self):
            ok, code, err = self._validate_host_origin(require_json=False)
            if not ok:
                self._send_json(code, {"error": err})
                return

            parsed = urlparse(self.path)
            if parsed.path == "/":
                with open(HTML_PATH, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path == "/api/auth/status":
                sid = self._get_session_id()
                csrf_token = get_session_csrf(state.db_path, sid)
                payload = {
                    "configured": is_owner_configured(state.db_path),
                    "authenticated": csrf_token is not None,
                }
                if csrf_token is not None:
                    payload["csrf_token"] = csrf_token
                self._send_json(200, payload)
                return

            if parsed.path.startswith("/api/media/"):
                a_ok, a_code, a_err = self._require_auth(require_csrf=False)
                if not a_ok:
                    self._send_json(a_code, {"error": a_err})
                    return
                digest = parsed.path.split("/api/media/", 1)[1].strip()
                raw = load_verified_media(digest, media_dir=MEDIA_DIR, db_path=state.db_path)
                if raw is None:
                    self._send_json(404, {"error": "Media not found"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(raw)
                return

            if parsed.path == "/api/state":
                a_ok, a_code, a_err = self._require_auth(require_csrf=True)
                if not a_ok:
                    self._send_json(a_code, {"error": a_err})
                    return
                with get_db(state.db_path) as conn:
                    drafts = [dict(r) for r in conn.execute("SELECT * FROM drafts ORDER BY id DESC").fetchall()]
                    revs = [dict(r) for r in conn.execute(
                        """SELECT r.* FROM content_revisions r JOIN drafts d
                           ON d.id=r.draft_id AND d.current_revision=r.revision ORDER BY r.id DESC"""
                    )]
                    legacy_rows = conn.execute(
                        "SELECT record_id, raw_json FROM legacy_audit_log WHERE source_table='drafts' ORDER BY id"
                    ).fetchall()
                    jobs = [dict(r) for r in conn.execute("SELECT * FROM queue_jobs ORDER BY id DESC").fetchall()]
                    attempts = [dict(r) for r in conn.execute("SELECT * FROM delivery_attempts ORDER BY id DESC LIMIT 100").fetchall()]
                    ctrls = {r["destination"]: dict(r) for r in conn.execute("SELECT * FROM connector_controls").fetchall()}
                draft_by_id = {draft["id"]: draft for draft in drafts}
                legacy_by_id = {row["record_id"]: row["raw_json"] for row in legacy_rows}
                for rev in revs:
                    draft = draft_by_id.get(rev["draft_id"])
                    allowed_ai = draft and permits_manual_ai(draft["content_origin"], draft["content_rights"])
                    if rev["legacy_unverified"] and rev["draft_id"] in legacy_by_id:
                        try:
                            raw = json.loads(legacy_by_id[rev["draft_id"]])
                            if isinstance(raw, dict):
                                rules = raw.get("rules_json")
                                if isinstance(rules, str) and validate_rules_schema(json.loads(rules))[0]:
                                    rev["rules_json"] = rules
                                for field in ("ai_tone", "ai_prompt"):
                                    if isinstance(raw.get(field), str):
                                        rev[field] = raw[field]
                        except (TypeError, ValueError):
                            pass
                    if not allowed_ai:
                        for field in ("ai_manual_text", "ai_tone", "ai_prompt"):
                            rev[field] = ""
                self._send_json(
                    200,
                    {
                        "execution_mode": state.execution_mode,
                        "connectors": {
                            "telegram": {
                                "status": "STOPPED" if ctrls.get("telegram", {}).get("stopped") else "MOCK_READY",
                                "stop_reason": ctrls.get("telegram", {}).get("stop_reason", ""),
                                "target": "@elm_asma",
                            },
                            "eitaa": {
                                "status": "STOPPED" if ctrls.get("eitaa", {}).get("stopped") else "MOCK_READY",
                                "stop_reason": ctrls.get("eitaa", {}).get("stop_reason", ""),
                                "target": "@elm_asma",
                            },
                            "bale": {"status": "FROZEN", "stop_reason": "FROZEN", "target": "@elm_asma (disabled)"},
                        },
                        "drafts": drafts,
                        "revisions": revs,
                        "jobs": jobs,
                        "attempts": attempts,
                    },
                )
                return

            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            ok, code, err = self._validate_host_origin(require_json=True)
            if not ok:
                self._send_json(code, {"error": err})
                return

            parsed = urlparse(self.path)
            max_bytes = MAX_MEDIA_HTTP_BYTES if parsed.path == "/api/media" else MAX_BODY_BYTES
            j_ok, j_code, data = self._read_json(max_bytes=max_bytes)
            if not j_ok:
                self._send_json(j_code, {"error": data})
                return

            if parsed.path == "/api/auth/setup":
                pw = data.get("password", "")
                st = data.get("setup_token", "")
                if not isinstance(pw, str) or not isinstance(st, str):
                    self._send_json(400, {"ok": False, "error": "password and setup_token must be strings"})
                    return
                s_ok, s_err = setup_owner(
                    state.db_path,
                    pw,
                    expected_setup_token=state.setup_token,
                    provided_setup_token=st,
                )
                self._send_json(200 if s_ok else 403 if "setup_token" in s_err else 400, {"ok": s_ok, "error": s_err})
                return

            if parsed.path == "/api/auth/login":
                pw = data.get("password", "")
                if not isinstance(pw, str):
                    self._send_json(400, {"ok": False, "error": "password must be string"})
                    return
                l_ok, l_res = login_owner(state.db_path, pw)
                if not l_ok:
                    self._send_json(l_res["code"], {"ok": False, "error": l_res["error"]})
                    return
                cookie = f"rf_session={l_res['session_id']}; HttpOnly; SameSite=Strict; Path=/"
                self._send_json(200, {"ok": True, "csrf_token": l_res["csrf_token"]}, extra_headers={"Set-Cookie": cookie})
                return

            a_ok, a_code, a_err = self._require_auth(require_csrf=True)
            if not a_ok:
                self._send_json(a_code, {"error": a_err})
                return

            if parsed.path == "/api/auth/logout":
                logout_session(state.db_path, self._get_session_id())
                self._send_json(200, {"ok": True}, extra_headers={"Set-Cookie": "rf_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
                return

            if parsed.path == "/api/media":
                fn = data.get("filename", "image.png")
                b64 = data.get("content_b64", "")
                if not isinstance(fn, str) or not isinstance(b64, str):
                    self._send_json(400, {"ok": False, "error": "filename and content_b64 must be strings"})
                    return
                m_ok, m_res = save_media_asset(state.db_path, fn, b64)
                self._send_json(200 if m_ok else 400, {"ok": m_ok, **m_res})
                return

            if parsed.path == "/api/drafts":
                if "rules" in data and data["rules"] is not None and not isinstance(data["rules"], dict):
                    self._send_json(400, {"ok": False, "error": "rules must be a JSON object"})
                    return
                ok_did, did = _parse_int_id(data.get("draft_id"), allow_none=True)
                if not ok_did:
                    self._send_json(400, {"ok": False, "error": "draft_id must be a positive integer or null"})
                    return
                exp_rev = None
                if did is not None:
                    ok_er, exp_rev = _parse_int_id(data.get("expected_revision"), allow_none=False)
                    if not ok_er:
                        self._send_json(400, {"ok": False, "error": "expected_revision (positive integer) is required when editing a draft"})
                        return
                mid_raw = data.get("media_asset_id", 0)
                if mid_raw is None:
                    mid = 0
                elif isinstance(mid_raw, bool) or not isinstance(mid_raw, int) or mid_raw < 0:
                    self._send_json(400, {"ok": False, "error": "media_asset_id must be a non-negative integer"})
                    return
                else:
                    mid = mid_raw

                title = data.get("title", "بدون عنوان")
                original_text = data.get("original_text", "")
                content_origin = data.get("content_origin", "")
                content_rights = data.get("content_rights", "")
                mode = data.get("mode", "")
                ai_manual_text = data.get("ai_manual_text", "")
                ai_tone = data.get("ai_tone", "")
                ai_prompt = data.get("ai_prompt", "")

                d_ok, d_res = create_or_edit_draft(
                    state.db_path,
                    title,
                    original_text,
                    content_origin,
                    content_rights,
                    mode,
                    ai_manual_text,
                    mid,
                    data.get("rules"),
                    did,
                    expected_revision=exp_rev,
                    ai_tone=ai_tone,
                    ai_prompt=ai_prompt,
                )
                self._send_json(200 if d_ok else d_res.get("code", 400), {"ok": d_ok, **d_res})
                return

            if parsed.path == "/api/preview":
                ok_did, did = _parse_int_id(data.get("draft_id"))
                dest = data.get("destination", "")
                if not ok_did or not isinstance(dest, str):
                    self._send_json(400, {"error": "Valid integer draft_id and string destination required"})
                    return
                p_ok, p_res = create_preview(state.db_path, did, dest)
                self._send_json(200 if p_ok else p_res.get("code", 400), {"ok": p_ok, **p_res})
                return

            if parsed.path == "/api/approve":
                ok_pid, pid = _parse_int_id(data.get("preview_id"))
                p_dig = data.get("preview_digest", "")
                if not ok_pid or not isinstance(p_dig, str):
                    self._send_json(400, {"error": "Valid integer preview_id and string preview_digest required"})
                    return
                ap_ok, ap_res = approve_preview(state.db_path, pid, p_dig)
                self._send_json(200 if ap_ok else ap_res.get("code", 400), {"ok": ap_ok, **ap_res})
                return

            if parsed.path == "/api/publish":
                if "execution_mode" in data:
                    self._send_json(403, {"error": "Client cannot override execution_mode"})
                    return
                ok_pid, pid = _parse_int_id(data.get("preview_id"))
                p_dig = data.get("preview_digest", "")
                sched = data.get("scheduled_at", "")
                if not ok_pid or not isinstance(p_dig, str) or not isinstance(sched, str):
                    self._send_json(400, {"error": "Valid preview_id, preview_digest, and scheduled_at required"})
                    return
                ok_aid, aid = _parse_int_id(data.get("approval_id"), allow_none=True)
                if not ok_aid:
                    self._send_json(400, {"error": "approval_id must be a positive integer or null"})
                    return
                pub_ok, pub_res = enqueue_publication(
                    state.db_path, pid, p_dig, aid, sched, state.execution_mode
                )
                self._send_json(200 if pub_ok else pub_res.get("code", 400), {"ok": pub_ok, **pub_res})
                return

            if parsed.path == "/api/jobs/cancel":
                ok_jid, jid = _parse_int_id(data.get("job_id"))
                if not ok_jid:
                    self._send_json(400, {"error": "Valid integer job_id required"})
                    return
                c_ok, c_msg = cancel_job(state.db_path, jid)
                self._send_json(200 if c_ok else 409, {"ok": c_ok, "status": c_msg})
                return

            if parsed.path == "/api/jobs/reschedule":
                ok_jid, jid = _parse_int_id(data.get("job_id"))
                sched = data.get("scheduled_at", "")
                if not ok_jid or not isinstance(sched, str):
                    self._send_json(400, {"error": "Valid integer job_id and string scheduled_at required"})
                    return
                r_ok, r_res = reschedule_job(state.db_path, jid, sched)
                self._send_json(200 if r_ok else r_res.get("code", 400), {"ok": r_ok, **r_res})
                return

            if parsed.path == "/api/approvals/revoke":
                ok_aid, aid = _parse_int_id(data.get("approval_id"))
                if not ok_aid:
                    self._send_json(400, {"error": "Valid integer approval_id required"})
                    return
                r_ok = revoke_approval(state.db_path, aid)
                self._send_json(200 if r_ok else 404, {"ok": r_ok})
                return

            self._send_json(404, {"error": "Not found"})

    return Proto2Handler


def scheduler_loop(db_path: str, stop: threading.Event):
    while not stop.is_set():
        try:
            run_scheduler_tick(db_path)
        except Exception as exc:
            print(f"[scheduler_error] {type(exc).__name__}", file=sys.stderr)
        stop.wait(2)


def bootstrap_application(db_path: str = DB_PATH, lock_path: str | None = None) -> ProcessLockHandle:
    lp = lock_path or canonical_lock_path(db_path)
    lock_handle = acquire_process_lock(lp, db_path=db_path)
    try:
        db_path = lock_handle.db_path
        if not lock_handle.is_valid_for(db_path):
            raise RuntimeError("Database ownership changed before migration")
        init_and_migrate(db_path, lock_handle=lock_handle)
        recover_with_lock(db_path, lock_handle)
        lock_handle.mark_operational()
        with get_db(db_path) as conn:
            conn.execute(
                "UPDATE app_lifecycle SET state='OPERATIONAL', updated_at=? WHERE id=1",
                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),),
            )
        return lock_handle
    except Exception:
        lock_handle.close()
        raise


def serve_application(db_path: str = DB_PATH):
    # Bind before recovery so an address conflict cannot mutate the database.
    app_state = AppState(db_path, SERVER_EXECUTION_MODE)
    with HTTPServer((HOST, PORT), make_handler(app_state)) as server:
        lock_handle = bootstrap_application(db_path)
        try:
            app_state.db_path = lock_handle.db_path
            if not is_owner_configured(app_state.db_path):
                print(f"[OWNER_SETUP_TOKEN] {app_state.setup_token}", flush=True)
            stop = threading.Event()
            worker = threading.Thread(target=scheduler_loop, args=(app_state.db_path, stop))
            worker.start()
            try:
                print(f"RelayForge (MOCK mode) running at http://{HOST}:{PORT}", flush=True)
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                stop.set()
                worker.join()
        finally:
            lock_handle.close()


if __name__ == "__main__":
    serve_application()
