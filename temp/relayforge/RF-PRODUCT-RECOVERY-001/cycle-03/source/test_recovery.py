import base64
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from app import AppState, bootstrap_application, make_handler, serve_application
from config import HOST, PORT
from migrations import acquire_process_lock, canonical_lock_path, get_db, recover_with_lock
from migrations import initialize_test_database as init_and_migrate
from services import (
    approve_preview, create_or_edit_draft, create_preview, dispatch_job,
    enqueue_publication, reschedule_job, save_media_asset,
)
from test_proto2 import make_valid_png


ROOT = Path(__file__).parent.resolve()
SCHEDULE = "2099-01-01T00:00:00Z"


class TestRecovery(unittest.TestCase):
    def setUp(self):
        private_dir = tempfile.TemporaryDirectory()
        self.addCleanup(private_dir.cleanup)
        self.root = Path(private_dir.name)
        self.db = str(self.root / "actual.db")

    def saved(self, mode="COPY", **fields):
        ok, draft = create_or_edit_draft(
            self.db, "synthetic", "original", "CEO_ORIGINAL", "CEO_OWNED", mode, **fields
        )
        self.assertTrue(ok, draft)
        return draft["draft_id"]

    def assert_second_start_rejected(self, path):
        result = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; sys.path.insert(0, sys.argv[1]); from app import bootstrap_application\n"
             "try: bootstrap_application(sys.argv[2]).close()\n"
             "except (RuntimeError, OSError): sys.exit(23)\n",
             str(ROOT), str(path)],
            cwd=self.root, timeout=10, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 23, result.stderr)

    def delivery_state(self):
        with get_db(self.db) as conn:
            return [
                [tuple(row) for row in conn.execute("SELECT * FROM " + table)]
                for table in ("queue_jobs", "connector_controls", "delivery_attempts")
            ]

    def test_r01_duplicate_and_aliases_leave_sending_claim_intact(self):
        owner = bootstrap_application(self.db)
        self.addCleanup(owner.close)
        draft = self.saved()
        ok, preview = create_preview(self.db, draft, "telegram")
        self.assertTrue(ok, preview)
        ok, job = enqueue_publication(self.db, preview["preview_id"], preview["preview_digest"])
        self.assertTrue(ok, job)
        entered, release = threading.Event(), threading.Event()
        calls, outcomes = [], []

        def adapter(*args):
            calls.append(args)
            entered.set()
            if not release.wait(25):
                raise TimeoutError("test release timed out")
            return {"status": "MOCK_COMPLETED", "msg_id": "M1", "error_type": "", "detail": ""}

        worker = threading.Thread(target=lambda: outcomes.append(dispatch_job(self.db, job["job_id"], adapter)))
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            before = self.delivery_state()
            self.assert_second_start_rejected(self.db)
            self.assert_second_start_rejected("./actual.db")
            if os.name == "nt":
                self.assert_second_start_rejected("ACTUAL.DB")
            alias = self.root / "alias.db"
            os.link(self.db, alias)
            try:
                self.assert_second_start_rejected(alias)
            finally:
                alias.unlink()
            self.assertEqual(self.delivery_state(), before)
            with self.assertRaises(RuntimeError):
                recover_with_lock(str(self.root / "other.db"), owner)
            with self.assertRaises(RuntimeError):
                acquire_process_lock(str(self.root / "alternate.lock"), self.db)
        finally:
            release.set()
            worker.join(8)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes, [{"ok": True, "status": "MOCK_COMPLETED"}])
        self.assertEqual(len(calls), 1)
        owner.close()
        with self.assertRaises(RuntimeError):
            recover_with_lock(self.db, owner)
        self.assertEqual(dispatch_job(self.db, job["job_id"])["status"], "DATABASE_OWNERSHIP_REQUIRED")
        bootstrap_application(self.db).close()

    def test_r01_parent_directory_alias_is_excluded(self):
        actual = self.root / "actual"
        actual.mkdir()
        alias = self.root / "alias"
        if os.name == "nt":
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(actual)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.addCleanup(os.rmdir, alias)
        else:
            alias.symlink_to(actual, target_is_directory=True)
        db = str(actual / "db")
        owner = bootstrap_application(db)
        self.addCleanup(owner.close)
        self.assertEqual(canonical_lock_path(db), canonical_lock_path(str(alias / "db")))
        self.assert_second_start_rejected(alias / "db")

    def test_r02_fresh_migration_preserves_raw_rules_and_requires_explicit_save(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute(
                """CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT, original_text TEXT,
                   content_origin TEXT, content_rights TEXT, created_at TEXT, updated_at TEXT,
                   mode TEXT, rules_json TEXT, ai_tone TEXT, ai_prompt TEXT, media_path TEXT)"""
            )
            raw_rules = '{"telegram":{"prefix":"required prefix","signature":""}}'
            conn.execute("INSERT INTO drafts VALUES (1,?,?,?,?,?,?,?,?,?,?,?)", (
                "legacy", "original", "CEO_ORIGINAL", "CEO_OWNED", "2026-01-01", "2026-01-01",
                "RULES", raw_rules, "tone", "prompt", "missing.png",
            ))
            conn.commit()
        init_and_migrate(self.db)
        init_and_migrate(self.db)
        with get_db(self.db) as conn:
            records = conn.execute("SELECT raw_json FROM legacy_audit_log WHERE source_table='drafts'").fetchall()
            self.assertEqual(len(records), 1)
            audit = json.loads(records[0]["raw_json"])
            self.assertEqual((audit["rules_json"], audit["ai_tone"], audit["ai_prompt"], audit["media_path"]),
                             (raw_rules, "tone", "prompt", "missing.png"))
        self.assertEqual(create_preview(self.db, 1, "telegram")[1]["error"], "LEGACY_UNVERIFIED_REVISION")
        self.assertFalse(create_or_edit_draft(self.db, "review", "original", "CEO_ORIGINAL", "CEO_OWNED",
                                             "RULES", draft_id=1, rules=json.loads(raw_rules))[0])
        self.assertTrue(create_or_edit_draft(self.db, "review", "original", "CEO_ORIGINAL", "CEO_OWNED",
                                            "RULES", draft_id=1, expected_revision=1, rules=json.loads(raw_rules))[0])
        ok, preview = create_preview(self.db, 1, "telegram")
        self.assertTrue(ok, preview)
        self.assertEqual(preview["final_text"], "required prefix\noriginal")

    def test_r02_existing_digest_approval_and_snapshot_do_not_override_quarantine(self):
        init_and_migrate(self.db)
        draft = self.saved("HYBRID", ai_manual_text="candidate")
        _, preview = create_preview(self.db, draft, "telegram")
        pid, digest = preview["preview_id"], preview["preview_digest"]
        _, approval = approve_preview(self.db, pid, digest)
        aid = approval["approval_id"]
        _, job = enqueue_publication(self.db, pid, digest, aid)
        history_draft = self.saved()
        _, history_preview = create_preview(self.db, history_draft, "eitaa")
        _, history_job = enqueue_publication(self.db, history_preview["preview_id"], history_preview["preview_digest"])
        self.assertEqual(dispatch_job(self.db, history_job["job_id"])["status"], "MOCK_COMPLETED")
        with get_db(self.db) as conn:
            # Reconstruct the v3 schema and its audit metadata without changing the saved digest or chain.
            conn.execute("ALTER TABLE content_revisions DROP COLUMN legacy_unverified")
            conn.execute("DELETE FROM schema_migrations WHERE version=4")
            conn.execute("INSERT INTO legacy_audit_log (source_table, record_id, raw_json, migrated_at) VALUES ('drafts', ?, '{}', 'synthetic')", (draft,))
        history = self.delivery_state()[2]
        for _ in range(2):
            init_and_migrate(self.db)
        self.assertFalse(create_preview(self.db, draft, "telegram")[0])
        self.assertFalse(approve_preview(self.db, pid, digest)[0])
        self.assertFalse(enqueue_publication(self.db, pid, digest, aid)[0])
        self.assertFalse(reschedule_job(self.db, job["job_id"], SCHEDULE)[0])
        calls = []
        self.assertEqual(dispatch_job(self.db, job["job_id"], lambda *args: calls.append(args))["status"], "BLOCKED")
        self.assertEqual(calls, [])
        self.assertEqual(self.delivery_state()[2][:len(history)], history)
        with get_db(self.db) as conn:
            terminal = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (history_job["job_id"],)).fetchone()
            self.assertEqual(terminal["status"], "MOCK_COMPLETED")
        png = make_valid_png()
        _, media = save_media_asset(self.db, "selected.png", base64.b64encode(png).decode())
        ok, _ = create_or_edit_draft(
            self.db, "reviewed", "original", "CEO_ORIGINAL", "CEO_OWNED", "HYBRID",
            "approved candidate", rules={"telegram": {"signature": "", "prefix": "prefix"}},
            media_asset_id=media["media_asset_id"], draft_id=draft, expected_revision=1,
        )
        self.assertTrue(ok)
        init_and_migrate(self.db)
        ok, preview = create_preview(self.db, draft, "telegram")
        self.assertTrue(ok, preview)
        self.assertEqual(preview["final_text"], "prefix\napproved candidate")
        pid, digest = preview["preview_id"], preview["preview_digest"]
        self.assertFalse(enqueue_publication(self.db, pid, digest)[0])
        _, approval = approve_preview(self.db, pid, digest)
        _, job = enqueue_publication(self.db, pid, digest, approval["approval_id"])

        def check_delivery(destination, body, mode, payload):
            calls.append((body, payload["media_digest"], payload["bytes"]))
            return {"status": "MOCK_COMPLETED", "msg_id": "M2", "error_type": "", "detail": ""}

        self.assertEqual(dispatch_job(self.db, job["job_id"], check_delivery)["status"], "MOCK_COMPLETED")
        self.assertEqual(calls, [(preview["final_text"], media["media_digest"], png)])

    def test_r02_quarantine_schema_and_records_roll_back_together(self):
        init_and_migrate(self.db)
        draft = self.saved()
        with get_db(self.db) as conn:
            conn.execute("ALTER TABLE content_revisions DROP COLUMN legacy_unverified")
            conn.execute("DELETE FROM schema_migrations WHERE version=4")
            conn.execute("INSERT INTO legacy_audit_log (source_table, record_id, raw_json, migrated_at) VALUES ('drafts', ?, '{}', 'synthetic')", (draft,))
            conn.execute(
                """CREATE TRIGGER simulate_migration_fault BEFORE UPDATE ON content_revisions
                   BEGIN SELECT RAISE(ABORT, 'synthetic fault'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "synthetic fault"):
            init_and_migrate(self.db)
        with get_db(self.db) as conn:
            self.assertNotIn("legacy_unverified", {row["name"] for row in conn.execute("PRAGMA table_info(content_revisions)")})
            self.assertIsNone(conn.execute("SELECT version FROM schema_migrations WHERE version=4").fetchone())
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM legacy_audit_log").fetchone()[0], 1)
            conn.execute("DROP TRIGGER simulate_migration_fault")
        init_and_migrate(self.db)
        self.assertEqual(create_preview(self.db, draft, "telegram")[1]["error"], "LEGACY_UNVERIFIED_REVISION")

    def test_r03_restricted_fields_and_modes_fail_closed(self):
        init_and_migrate(self.db)
        for mode, fields in [
            ("COPY", {"ai_prompt": "prohibited"}), ("RULES", {"ai_manual_text": "prohibited"}),
            ("COPY", {"ai_tone": "prohibited"}), ("AI_REWRITE", {}), ("HYBRID", {}),
        ]:
            ok, reason = create_or_edit_draft(self.db, "test", "text", "TELEGRAM_DERIVED", "LICENSED", mode, **fields)
            self.assertFalse(ok)
            self.assertIn("HOLD_PENDING_COMPLIANCE", reason["error"])
        ok, draft = create_or_edit_draft(self.db, "test", "text", "TELEGRAM_DERIVED", "LICENSED", "COPY")
        self.assertTrue(ok)
        did = draft["draft_id"]
        self.assertTrue(create_preview(self.db, did, "telegram")[0])
        self.assertFalse(create_preview(self.db, did, "eitaa")[0])
        with get_db(self.db) as conn:
            conn.execute("UPDATE content_revisions SET ai_prompt='old restricted prompt' WHERE draft_id=?", (did,))
        self.assertIn("HOLD_PENDING_COMPLIANCE", create_preview(self.db, did, "telegram")[1]["error"])

    def test_r05_startup_fault_releases_ownership_and_bind_conflict_leaves_no_database(self):
        with patch("app.init_and_migrate", side_effect=RuntimeError("test startup fault")):
            with self.assertRaisesRegex(RuntimeError, "test startup fault"):
                bootstrap_application(self.db)
        bootstrap_application(self.db).close()
        unused_db = str(self.root / "must_not_create.db")
        with socket.socket() as listener:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind((HOST, 0))
            listener.listen()
            with patch("app.PORT", listener.getsockname()[1]), self.assertRaises(OSError):
                serve_application(unused_db)
        self.assertFalse(Path(unused_db).exists())
        self.assertFalse(Path(unused_db + ".lock").exists())

    def test_r05_http_setup_login_restart_and_restricted_save(self):
        setup_token = "synthetic-token"
        password = "synthetic-test-password"
        cookie = ""
        csrf = ""

        def request(route, payload=None):
            headers = {"Origin": f"http://{HOST}:{PORT}", "Cookie": cookie, "X-CSRF-Token": csrf}
            with closing(HTTPConnection(HOST, PORT, timeout=5)) as client:
                body = None
                if payload is not None:
                    headers["Content-Type"] = "application/json"
                    body = json.dumps(payload)
                client.request("GET" if payload is None else "POST", route, body, headers)
                response = client.getresponse()
                content = response.read()
                if route != "/":
                    content = json.loads(content)
                return response.status, content, response.getheader("Set-Cookie", "")

        def start():
            ready = threading.Event()
            started = []
            failures = []
            real_serve = HTTPServer.serve_forever

            def observed_serve(server):
                started.append(server)
                ready.set()
                real_serve(server, poll_interval=0.05)

            def run():
                try:
                    serve_application(self.db)
                except Exception as error:
                    failures.append(error)
                    ready.set()

            with patch.object(HTTPServer, "serve_forever", observed_serve), patch(
                "app.secrets.token_urlsafe", return_value=setup_token
            ), patch("builtins.print"):
                thread = threading.Thread(target=run, daemon=True)
                thread.start()
                self.assertTrue(ready.wait(8))
                self.assertEqual(failures, [])
            return started[0], thread

        server, thread = start()
        try:
            status, html, _ = request("/")
            self.assertEqual(status, 200)
            self.assertIn(b'dir="rtl"', html)
            self.assertEqual(request("/api/state")[0], 401)
            self.assertEqual(request("/api/auth/setup", {"setup_token": setup_token, "password": password})[0], 200)
            status, login, cookie = request("/api/auth/login", {"password": password})
            self.assertEqual(status, 200)
            self.assertIn("HttpOnly", cookie)
            cookie = cookie.split(";", 1)[0]
            csrf = login["csrf_token"]
            rejected = {
                "title": "test", "original_text": "text", "content_origin": "TELEGRAM_DERIVED",
                "content_rights": "LICENSED", "mode": "COPY", "ai_prompt": "prohibited",
            }
            self.assertEqual(request("/api/drafts", rejected)[0], 400)
            owned = dict(rejected, content_origin="CEO_ORIGINAL", content_rights="CEO_OWNED", ai_prompt="manual")
            self.assertEqual(request("/api/drafts", owned)[0], 200)
        finally:
            server.shutdown()
            thread.join(8)
        self.assertFalse(thread.is_alive())
        server, thread = start()
        try:
            status, auth, _ = request("/api/auth/status")
            self.assertEqual(status, 200)
            self.assertTrue(auth["authenticated"])
            self.assertEqual(auth["csrf_token"], csrf)
            status, state, _ = request("/api/state")
            self.assertEqual(status, 200)
            self.assertEqual(len(state["drafts"]), 1)
            self.assertEqual(state["revisions"][0]["ai_prompt"], "manual")
            self.assertEqual(request("/api/auth/logout", {})[0], 200)
            self.assertEqual(request("/api/state")[0], 401)
        finally:
            server.shutdown()
            thread.join(8)
        self.assertFalse(thread.is_alive())

    @staticmethod
    def _resolve_css_display(style_text: str, tag: str, elem_id: str, classes: set[str], attrs: dict[str, str]) -> str | None:
        clean = re.sub(r"/\*[\s\S]*?\*/", "", style_text)
        rules: list[tuple[str, str]] = []
        i, n = 0, len(clean)
        while i < n:
            while i < n and clean[i].isspace():
                i += 1
            if i >= n:
                break
            start_h = i
            quote = ""
            while i < n:
                ch = clean[i]
                if quote:
                    if ch == quote and clean[i - 1] != "\\":
                        quote = ""
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == "{":
                    break
                i += 1
            if i >= n:
                break
            header = clean[start_h:i].strip()
            i += 1
            start_b = i
            depth = 1
            quote = ""
            while i < n and depth > 0:
                ch = clean[i]
                if quote:
                    if ch == quote and clean[i - 1] != "\\":
                        quote = ""
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                i += 1
            body = clean[start_b : i - 1]
            if header and not header.startswith("@"):
                rules.append((header, body))

        def split_top(text: str, sep: str) -> list[str]:
            out, buf, p, b, q = [], [], 0, 0, ""
            for idx, ch in enumerate(text):
                if q:
                    buf.append(ch)
                    if ch == q and (idx == 0 or text[idx - 1] != "\\"):
                        q = ""
                elif ch in ('"', "'"):
                    q = ch
                    buf.append(ch)
                elif ch == "(":
                    p += 1
                    buf.append(ch)
                elif ch == ")":
                    p = max(0, p - 1)
                    buf.append(ch)
                elif ch == "[":
                    b += 1
                    buf.append(ch)
                elif ch == "]":
                    b = max(0, b - 1)
                    buf.append(ch)
                elif ch == sep and p == 0 and b == 0:
                    out.append("".join(buf))
                    buf = []
                else:
                    buf.append(ch)
            out.append("".join(buf))
            return out

        def match_compound(comp: str) -> tuple[bool, tuple[int, int, int]]:
            pos, length = 0, len(comp)
            matched = True
            spec = [0, 0, 0]
            if pos < length and comp[pos] == "*":
                pos += 1
            elif pos < length and comp[pos].isalpha():
                s = pos
                while pos < length and (comp[pos].isalnum() or comp[pos] in "_-"):
                    pos += 1
                spec[2] += 1
                if comp[s:pos].lower() != tag:
                    matched = False
            while pos < length:
                ch = comp[pos]
                if ch == "#":
                    pos += 1
                    s = pos
                    while pos < length and (comp[pos].isalnum() or comp[pos] in "_-"):
                        pos += 1
                    spec[0] += 1
                    if comp[s:pos] != elem_id:
                        matched = False
                elif ch == ".":
                    pos += 1
                    s = pos
                    while pos < length and (comp[pos].isalnum() or comp[pos] in "_-"):
                        pos += 1
                    spec[1] += 1
                    if comp[s:pos] not in classes:
                        matched = False
                elif ch == "[":
                    end = comp.find("]", pos)
                    if end < 0:
                        return False, (0, 0, 0)
                    expr = comp[pos + 1 : end].strip()
                    pos = end + 1
                    spec[1] += 1
                    if "=" not in expr:
                        if expr.lower() not in attrs:
                            matched = False
                    else:
                        k, v = expr.split("=", 1)
                        k = k.strip().lower()
                        v = v.strip().strip("\"'")
                        if attrs.get(k) != v:
                            matched = False
                elif ch == ":":
                    if comp.startswith(":not(", pos):
                        pos += 5
                        d = 1
                        s = pos
                        while pos < length and d > 0:
                            if comp[pos] == "(":
                                d += 1
                            elif comp[pos] == ")":
                                d -= 1
                            pos += 1
                        inner = comp[s : pos - 1]
                        best = (0, 0, 0)
                        any_ok = False
                        for opt in (o.strip() for o in split_top(inner, ",") if o.strip()):
                            ok_opt, sp_opt = match_compound(opt)
                            if sp_opt > best:
                                best = sp_opt
                            if ok_opt:
                                any_ok = True
                        spec[0] += best[0]
                        spec[1] += best[1]
                        spec[2] += best[2]
                        if any_ok:
                            matched = False
                    else:
                        pos += 1
                        while pos < length and (comp[pos].isalnum() or comp[pos] in "_-"):
                            pos += 1
                        if pos < length and comp[pos] == "(":
                            d = 1
                            pos += 1
                            while pos < length and d > 0:
                                if comp[pos] == "(":
                                    d += 1
                                elif comp[pos] == ")":
                                    d -= 1
                                pos += 1
                        spec[1] += 1
                        matched = False
                else:
                    return False, (0, 0, 0)
            return matched, (spec[0], spec[1], spec[2])

        winner: tuple[bool, tuple[int, int, int], int, str] | None = None
        order = 0
        for header, body in rules:
            for sel in (s.strip() for s in split_top(header, ",") if s.strip()):
                if any(c in sel for c in (" ", ">", "+", "~")):
                    tokens = sel.split()
                    if len(tokens) != 1:
                        continue
                    sel_tail = tokens[0]
                else:
                    sel_tail = sel
                ok_sel, spec = match_compound(sel_tail)
                if not ok_sel:
                    continue
                for decl in split_top(body, ";"):
                    if ":" not in decl:
                        continue
                    prop, val = decl.split(":", 1)
                    prop = prop.strip().lower()
                    val = val.strip()
                    imp_match = re.search(r"!\s*important\s*$", val, re.IGNORECASE)
                    important = imp_match is not None
                    if imp_match:
                        val = val[: imp_match.start()].strip()
                    order += 1
                    if prop != "display":
                        continue
                    candidate = (important, spec, order, val.lower())
                    if winner is None or candidate[:3] > winner[:3]:
                        winner = candidate
        return winner[3] if winner else None

    def test_rf_rec_c1_001_media_endpoint_and_empty_preview_visibility(self):
        init_and_migrate(self.db)
        setup_token = "synthetic-media-token"
        password = "synthetic-test-password"
        state = AppState(self.db, "MOCK", setup_token=setup_token)
        server = HTTPServer((HOST, 0), make_handler(state))
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop_server():
            server.shutdown()
            server.server_close()
            thread.join(8)

        self.addCleanup(stop_server)

        def http_req(method, route, payload=None, cookie="", csrf=""):
            headers = {"Host": f"{HOST}:{PORT}", "Origin": f"http://{HOST}:{PORT}"}
            if cookie:
                headers["Cookie"] = cookie
            if csrf:
                headers["X-CSRF-Token"] = csrf
            body = None
            if payload is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(payload)
            with closing(HTTPConnection(HOST, port, timeout=5)) as client:
                client.request(method, route, body, headers)
                response = client.getresponse()
                raw = response.read()
                resp_headers = {k.lower(): v for k, v in response.getheaders()}
                return response.status, resp_headers, raw

        st_setup, _, _ = http_req(
            "POST", "/api/auth/setup", {"setup_token": setup_token, "password": password}
        )
        self.assertEqual(st_setup, 200)
        st_login, h_login, raw_login = http_req("POST", "/api/auth/login", {"password": password})
        self.assertEqual(st_login, 200)
        cookie = h_login["set-cookie"].split(";", 1)[0]
        csrf = json.loads(raw_login)["csrf_token"]

        png = make_valid_png(3, 4)
        st_up, _, raw_up = http_req(
            "POST",
            "/api/media",
            {"filename": "preview.png", "content_b64": base64.b64encode(png).decode("ascii")},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(st_up, 200)
        uploaded = json.loads(raw_up)
        self.assertTrue(uploaded["ok"])
        digest = uploaded["media_digest"]

        # Unauthenticated GET /api/media/<digest> must fail closed with 401
        st_unauth, _, _ = http_req("GET", f"/api/media/{digest}")
        self.assertEqual(st_unauth, 401)

        # Authenticated GET /api/media/<digest> (no CSRF header needed for <img>) returns exact PNG bytes
        st_get, h_get, raw_get = http_req("GET", f"/api/media/{digest}", cookie=cookie)
        self.assertEqual(st_get, 200)
        self.assertEqual(h_get.get("content-type"), "image/png")
        self.assertEqual(h_get.get("cache-control"), "no-store")
        self.assertEqual(h_get.get("x-content-type-options"), "nosniff")
        self.assertEqual(raw_get, png)

        # Missing / invalid digests return 404
        for missing_route in (f"/api/media/{'0' * 64}", "/api/media/nonexistent", "/api/media/"):
            st_miss, _, raw_miss = http_req("GET", missing_route, cookie=cookie)
            self.assertEqual(st_miss, 404, missing_route)
            self.assertEqual(json.loads(raw_miss)["error"], "Media not found")

        # Corrupted DB bytes must not be served -> 404
        with get_db(self.db) as conn:
            conn.execute("UPDATE media_assets SET image_bytes=X'001122' WHERE sha256=?", (digest,))
        st_corrupt, _, _ = http_req("GET", f"/api/media/{digest}", cookie=cookie)
        self.assertEqual(st_corrupt, 404)

        # Verify served index.html matches disk and contains empty-media visibility & decoding fix
        st_root, _, raw_root = http_req("GET", "/")
        self.assertEqual(st_root, 200)
        html_text = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(raw_root.decode("utf-8"), html_text)

        img_match = re.search(r"<img\b[^>]*\bid\s*=\s*['\"]mediaPreview['\"][^>]*>", html_text, re.IGNORECASE)
        self.assertIsNotNone(img_match)
        img_tag = img_match.group(0)
        cls_match = re.search(r"\bclass\s*=\s*['\"]([^'\"]*)['\"]", img_tag, re.IGNORECASE)
        self.assertIsNotNone(cls_match)
        img_classes = set(cls_match.group(1).split())
        self.assertIn("thumb", img_classes)
        self.assertIn("hidden", img_classes)
        self.assertIsNone(re.search(r"\bsrc\s*=", img_tag, re.IGNORECASE))

        style_text = html_text.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertEqual(
            self._resolve_css_display(style_text, "img", "mediaPreview", {"thumb", "hidden"}, {"class": "thumb hidden"}),
            "none",
        )
        self.assertEqual(
            self._resolve_css_display(style_text, "div", "", {"hidden"}, {"class": "hidden"}),
            "none",
        )
        self.assertNotEqual(
            self._resolve_css_display(
                style_text, "img", "mediaPreview", {"thumb"}, {"class": "thumb", "src": f"/api/media/{digest}"}
            ),
            "none",
        )

        script_text = html_text.split("<script>", 1)[1].split("</script>", 1)[0]
        self.assertRegex(script_text, r"removeAttribute\(\s*['\"]src['\"]\s*\)")
        has_error_handler = bool(
            re.search(r"\bonerror\s*=", img_tag, re.IGNORECASE)
            or re.search(r"mediaPreview['\"][^;\n]*\bonerror\b", script_text)
            or re.search(r"addEventListener\(\s*['\"]error['\"]", script_text)
        )
        self.assertTrue(has_error_handler, "index.html must attach an onerror handler for mediaPreview")

    def test_rf_rec_c2_001_preview_error_blocking_and_retry_contract(self):
        init_and_migrate(self.db)
        state = AppState(self.db, "MOCK", setup_token="synthetic-c2-token")
        server = HTTPServer((HOST, 0), make_handler(state))
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop_server():
            server.shutdown()
            server.server_close()
            thread.join(8)

        self.addCleanup(stop_server)

        headers = {"Host": f"{HOST}:{PORT}", "Origin": f"http://{HOST}:{PORT}"}
        with closing(HTTPConnection(HOST, port, timeout=5)) as client:
            client.request("GET", "/", None, headers)
            response = client.getresponse()
            raw_root = response.read()
        self.assertEqual(response.status, 200)
        html_text = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(raw_root.decode("utf-8"), html_text)

        retry_match = re.search(r"<button\b[^>]*\bid\s*=\s*['\"]retryMediaBtn['\"][^>]*>", html_text, re.IGNORECASE)
        self.assertIsNotNone(retry_match, "index.html must serve #retryMediaBtn")
        retry_tag = retry_match.group(0)
        retry_cls = re.search(r"\bclass\s*=\s*['\"]([^'\"]*)['\"]", retry_tag, re.IGNORECASE)
        self.assertIsNotNone(retry_cls)
        self.assertIn("hidden", set(retry_cls.group(1).split()))
        self.assertRegex(retry_tag, r"\bonclick\s*=\s*['\"]retryMediaPreview\(\)['\"]")

        img_match = re.search(r"<img\b[^>]*\bid\s*=\s*['\"]mediaPreview['\"][^>]*>", html_text, re.IGNORECASE)
        self.assertIsNotNone(img_match)
        img_tag = img_match.group(0)
        self.assertRegex(img_tag, r"\bonload\s*=\s*['\"]handleMediaPreviewLoad\(\)['\"]")
        self.assertRegex(img_tag, r"\bonerror\s*=\s*['\"]handleMediaPreviewError\(\)['\"]")

        style_text = html_text.split("<style>", 1)[1].split("</style>", 1)[0]
        self.assertEqual(
            self._resolve_css_display(style_text, "button", "retryMediaBtn", {"secondary", "hidden"}, {"class": "secondary hidden"}),
            "none",
        )
        self.assertNotEqual(
            self._resolve_css_display(style_text, "button", "retryMediaBtn", {"secondary"}, {"class": "secondary"}),
            "none",
        )

        script_text = html_text.split("<script>", 1)[1].split("</script>", 1)[0]
        for symbol in (
            "function mediaUnresolved(",
            "function handleMediaPreviewLoad(",
            "function handleMediaPreviewError(",
            "function showMediaThumb(",
            "function retryMediaPreview(",
        ):
            self.assertIn(symbol, script_text)

        load_fn = script_text.split("function handleMediaPreviewLoad(", 1)[1].split("function handleMediaPreviewError(", 1)[0]
        self.assertIn("mediaState = 'ready'", load_fn)
        self.assertIn("naturalWidth", load_fn)
        self.assertIn("naturalHeight", load_fn)
        self.assertIn("handleMediaPreviewError(", load_fn)

        err_fn = script_text.split("function handleMediaPreviewError(", 1)[1].split("function showMediaThumb(", 1)[0]
        self.assertIn("mediaState = 'error'", err_fn)
        self.assertIn("clearMediaPreview()", err_fn)
        self.assertIn("currentPreview = null", err_fn)
        self.assertIn("currentApprovalId = null", err_fn)
        self.assertIn("updateUiButtons()", err_fn)
        self.assertNotIn("currentMediaId =", err_fn)
        self.assertNotIn("currentMediaDigest =", err_fn)

        show_fn = script_text.split("function showMediaThumb(", 1)[1].split("function retryMediaPreview(", 1)[0]
        self.assertIn("mediaState = 'pending'", show_fn)
        self.assertNotIn("mediaState = 'ready'", show_fn)
        self.assertIn("handleMediaPreviewLoad(", show_fn)
        self.assertIn("handleMediaPreviewError(", show_fn)
        self.assertIn("?retry=", show_fn)

        retry_fn = script_text.split("function retryMediaPreview(", 1)[1].split("function handleUnauthorized(", 1)[0]
        self.assertIn("showMediaThumb(currentMediaDigest, true)", retry_fn)

        ui_fn = script_text.split("function updateUiButtons(", 1)[1].split("function invalidateLocalState(", 1)[0]
        self.assertIn("retryMediaBtn", ui_fn)
        self.assertIn("mediaState === 'error' && Boolean(currentMediaDigest)", ui_fn)
        for btn_id in ("saveBtn", "previewBtn", "approveBtn", "publishBtn"):
            self.assertRegex(ui_fn, rf"getElementById\('{btn_id}'\)\.disabled\s*=\s*[^;\n]*(?:mediaUnresolved\(\)|unavailable)")

        save_fn = script_text.split("async function saveDraft()", 1)[1].split("async function genPreview()", 1)[0]
        preview_fn = script_text.split("async function genPreview()", 1)[1].split("async function approvePreview()", 1)[0]
        approve_fn = script_text.split("async function approvePreview()", 1)[1].split("async function revokeCurrentApproval()", 1)[0]
        publish_fn = script_text.split("async function publishSnapshot()", 1)[1].split("checkAuth()", 1)[0]
        for name, body in (
            ("saveDraft", save_fn),
            ("genPreview", preview_fn),
            ("approvePreview", approve_fn),
            ("publishSnapshot", publish_fn),
        ):
            fetch_idx = body.find("await fetch(")
            self.assertGreater(fetch_idx, 0, f"{name} must invoke fetch")
            pre_fetch = body[:fetch_idx]
            post_fetch = body[fetch_idx:]
            self.assertIn("mediaUnresolved()", pre_fetch, f"{name} must guard with mediaUnresolved() before fetch")
            self.assertIn("mediaUnresolved()", post_fetch, f"{name} must re-check mediaUnresolved() after fetch")

