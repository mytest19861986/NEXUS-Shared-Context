import base64
import binascii
import inspect
import json
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from contextlib import closing
from http.cookiejar import CookieJar
from http.server import HTTPServer

from app import AppState, acquire_process_lock, canonical_lock_path, bootstrap_application, make_handler
from config import HOST, PORT
from auth import setup_owner
from migrations import get_db, initialize_test_database as init_and_migrate, recover_with_lock
from services import approve_preview, cancel_job, create_or_edit_draft, create_preview, dispatch_job, enqueue_publication, revoke_approval, save_media_asset


def make_valid_png(width=2, height=2, compress_level=-1) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = binascii.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = (b"\x00" + b"\xff\x00\x00" * width) * height
    idat = zlib.compress(raw_scanlines, level=compress_level)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _close_bootstrap_result(res) -> None:
    if res is None:
        return
    if isinstance(res, dict):
        items = list(res.values())
    elif isinstance(res, (tuple, list)):
        items = list(res)
    else:
        items = [res]
    for item in items:
        for attr in ("lock_handle", "lock", "_lock_handle", "_lock"):
            lh = getattr(item, attr, None)
            if lh is not None and hasattr(lh, "close"):
                try:
                    lh.close()
                except Exception:
                    pass
        if hasattr(item, "close"):
            try:
                item.close()
            except Exception:
                pass


class TestRFProto002(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test2.db")
        self.media_dir = os.path.join(self.tmp.name, "media")
        init_and_migrate(self.db_path)
        self.state = AppState(self.db_path, "MOCK", setup_token="BOOT-SECRET-99")
        self.server = HTTPServer(("127.0.0.1", 0), make_handler(self.state))
        self.port = self.server.server_port
        self.t = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.t.start()
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _req(self, method, path, body=None, headers=None, use_auth=True):
        hdrs = {"Host": f"{HOST}:{PORT}"}
        if use_auth and self.csrf:
            hdrs["X-CSRF-Token"] = self.csrf
        if body is not None:
            hdrs["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=5) as r:
                raw = r.read().decode("utf-8")
                return r.status, (json.loads(raw) if path != "/" else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def _login(self, pw="SecretOwner#123"):
        setup_owner(self.db_path, pw)
        code, res = self._req("POST", "/api/auth/login", {"password": pw}, use_auth=False)
        self.assertEqual(code, 200)
        self.csrf = res["csrf_token"]

    def test_01_p2_001_unauth_setup_and_logout_and_throttling(self):
        c_no_tok, _ = self._req("POST", "/api/auth/setup", {"password": "HijackPass#123"}, use_auth=False)
        self.assertEqual(c_no_tok, 403)
        self._login()
        c3, st = self._req("GET", "/api/state")
        self.assertEqual(c3, 200)
        self._req("POST", "/api/auth/logout", {})
        c4, _ = self._req("GET", "/api/state")
        self.assertEqual(c4, 401)
        for _ in range(5):
            self._req("POST", "/api/auth/login", {"password": "wrong"}, use_auth=False)
        c_locked, _ = self._req("POST", "/api/auth/login", {"password": "SecretOwner#123"}, use_auth=False)
        self.assertEqual(c_locked, 429)

    def test_02_p2_002_edit_invalidates_approvals_and_blocks_old_jobs(self):
        _, d = create_or_edit_draft(self.db_path, "t", "v1", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai_v1")
        _, p1 = create_preview(self.db_path, d["draft_id"], "telegram")
        _, a1 = approve_preview(self.db_path, p1["preview_id"], p1["preview_digest"])
        _, j1 = enqueue_publication(self.db_path, p1["preview_id"], p1["preview_digest"], a1["approval_id"])
        create_or_edit_draft(self.db_path, "t", "v2", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai_v2", draft_id=d["draft_id"])
        res = dispatch_job(self.db_path, j1["job_id"])
        self.assertEqual(res["status"], "BLOCKED")

    def test_03_p2_i2_004_no_orphan_snapshots_and_no_dup_reschedule(self):
        _, d = create_or_edit_draft(self.db_path, "t", "v1", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai_v1")
        _, p1 = create_preview(self.db_path, d["draft_id"], "telegram")
        _, a1 = approve_preview(self.db_path, p1["preview_id"], p1["preview_digest"])
        _, a2 = approve_preview(self.db_path, p1["preview_id"], p1["preview_digest"])
        ok1, _ = enqueue_publication(self.db_path, p1["preview_id"], p1["preview_digest"], a1["approval_id"], scheduled_at="2099-01-01T00:00:00Z")
        ok2, res2 = enqueue_publication(self.db_path, p1["preview_id"], p1["preview_digest"], a2["approval_id"], scheduled_at="2099-02-01T00:00:00Z")
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertEqual(res2["code"], 409)
        with get_db(self.db_path) as conn:
            snaps = conn.execute("SELECT COUNT(*) FROM publication_snapshots").fetchone()[0]
            jobs = conn.execute("SELECT COUNT(*) FROM queue_jobs").fetchone()[0]
            self.assertEqual(snaps, jobs)

    def test_04_p2_i2_001_typeerror_adapter_not_reinvoked(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        calls = []
        def bad_adapter(dest, txt, mode, mdigest):
            calls.append(1)
            raise TypeError("internal adapter bug")
        res = dispatch_job(self.db_path, j["job_id"], adapter=bad_adapter)
        self.assertEqual(len(calls), 1)
        self.assertEqual(res["status"], "UNCERTAIN_DELIVERY")

    def test_05_p2_i2_002_claim_fencing_and_independent_connectors(self):
        _, d1 = create_or_edit_draft(self.db_path, "t1", "m1", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p1 = create_preview(self.db_path, d1["draft_id"], "telegram")
        _, j1 = enqueue_publication(self.db_path, p1["preview_id"], p1["preview_digest"])
        _, d2 = create_or_edit_draft(self.db_path, "t2", "m2", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p2 = create_preview(self.db_path, d2["draft_id"], "telegram")
        _, j2 = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])

        started, release = threading.Event(), threading.Event()
        def slow_adapter(dest, txt, mode, mdigest):
            if dest == "telegram":
                started.set(); release.wait(timeout=2)
            return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "MOCK-OK", "detail": ""}

        r1 = []
        t1 = threading.Thread(target=lambda: r1.append(dispatch_job(self.db_path, j1["job_id"], adapter=slow_adapter)))
        t1.start(); started.wait(timeout=2)
        self.assertEqual(dispatch_job(self.db_path, j2["job_id"], adapter=slow_adapter)["status"], "CONNECTOR_BUSY")
        _, p_ei = create_preview(self.db_path, d1["draft_id"], "eitaa")
        _, j_ei = enqueue_publication(self.db_path, p_ei["preview_id"], p_ei["preview_digest"])
        self.assertEqual(dispatch_job(self.db_path, j_ei["job_id"], adapter=slow_adapter)["status"], "MOCK_COMPLETED")
        init_and_migrate(self.db_path, recover_on_boot=False)
        self.assertEqual(dispatch_job(self.db_path, j2["job_id"], adapter=slow_adapter)["status"], "CONNECTOR_BUSY")
        release.set(); t1.join()
        self.assertEqual(r1[0]["status"], "MOCK_COMPLETED")

    def test_06_p2_i2_003_real_png_decode_and_fake_png_rejected(self):
        ok_bad, _ = save_media_asset(self.db_path, "fake.png", base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode(), media_dir=self.media_dir)
        self.assertFalse(ok_bad)
        ok_good, m = save_media_asset(self.db_path, "real.png", base64.b64encode(make_valid_png()).decode(), media_dir=self.media_dir)
        self.assertTrue(ok_good)
        self.assertEqual(m["width"], 2)

    def test_07_p2_i2_005_006_strict_adapter_contract_and_mode_tamper(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        res_bad = dispatch_job(self.db_path, j["job_id"], adapter=lambda *_: {"status": "DRY_RUN_COMPLETED", "msg_id": "X"})
        self.assertEqual(res_bad["status"], "UNCERTAIN_DELIVERY")

        _, p2 = create_preview(self.db_path, d["draft_id"], "eitaa")
        _, j2 = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE queue_jobs SET execution_mode='LIVE_PRIVATE_TEST' WHERE id=?", (j2["job_id"],))
        self.assertEqual(dispatch_job(self.db_path, j2["job_id"])["status"], "BLOCKED")

    def test_08_p2_i2_007_copy_revoked_approval_blocked(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, a = approve_preview(self.db_path, p["preview_id"], p["preview_digest"])
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"], a["approval_id"])
        revoke_approval(self.db_path, a["approval_id"])
        self.assertEqual(dispatch_job(self.db_path, j["job_id"])["status"], "APPROVAL_REQUIRED")

    def test_09_p2_i2_008_009_legacy_draft_migration_and_bad_rules(self):
        leg_db = os.path.join(self.tmp.name, "legacy_proto1.db")
        with closing(sqlite3.connect(leg_db)) as c:
            c.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT, original_text TEXT, content_origin TEXT, content_rights TEXT, created_at TEXT, updated_at TEXT)")
            c.execute("INSERT INTO drafts VALUES (1, 'old', 'hello', 'CEO_ORIGINAL', 'CEO_OWNED', '2026-12-09', '2026-12-09')")
            c.commit()
        init_and_migrate(leg_db)
        ok_p, prev = create_preview(leg_db, 1, "telegram")
        self.assertFalse(ok_p)
        self.assertEqual(prev["error"], "LEGACY_UNVERIFIED_REVISION")
        saved, _ = create_or_edit_draft(leg_db, "old", "hello", "CEO_ORIGINAL", "CEO_OWNED",
                                        "COPY", draft_id=1, expected_revision=1)
        self.assertTrue(saved)
        ok_p, prev = create_preview(leg_db, 1, "telegram")
        self.assertTrue(ok_p)
        self.assertEqual(prev["final_text"], "hello")
        ok_bad, _ = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "RULES", rules={"telegram": "not_a_dict"})
        self.assertFalse(ok_bad)

    def test_10_p2_i3_002_recovery_stops_connector_on_uncertain(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j1 = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE queue_jobs SET status='SENDING' WHERE id=?", (j1["job_id"],))
        lh = bootstrap_application(self.db_path)
        try:
            _, d2 = create_or_edit_draft(self.db_path, "t2", "hi2", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
            _, p2 = create_preview(self.db_path, d2["draft_id"], "telegram")
            _, j2 = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])
            self.assertEqual(dispatch_job(self.db_path, j2["job_id"])["status"], "BLOCKED")
        finally:
            lh.close()

    def test_11_p2_i3_003_approval_link_mismatch_and_policy_change_blocked(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai")
        _, p_tg = create_preview(self.db_path, d["draft_id"], "telegram")
        _, p_ei = create_preview(self.db_path, d["draft_id"], "eitaa")
        _, a = approve_preview(self.db_path, p_tg["preview_id"], p_tg["preview_digest"])
        _, j = enqueue_publication(self.db_path, p_tg["preview_id"], p_tg["preview_digest"], a["approval_id"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE approvals SET preview_id=? WHERE id=?", (p_ei["preview_id"], a["approval_id"]))
        self.assertEqual(dispatch_job(self.db_path, j["job_id"])["status"], "BLOCKED")

    def test_12_p2_i3_004_006_007_008_corrupt_png_bad_adapter_full_legacy_drafts(self):
        # Corrupt PNG with valid CRC but mismatched scanline length
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
        idat = zlib.compress(b"\x00\xff")
        def ch(t, b):
            return struct.pack(">I", len(b)) + t + b + struct.pack(">I", binascii.crc32(t + b) & 0xFFFFFFFF)
        bad_png = b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr) + ch(b"IDAT", idat) + ch(b"IEND", b"")
        ok_bad_png, _ = save_media_asset(self.db_path, "bad.png", base64.b64encode(bad_png).decode(), media_dir=self.media_dir)
        self.assertFalse(ok_bad_png)

        # FAILED_CONFIRMED with msg_id rejected -> UNCERTAIN_DELIVERY
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        self.assertEqual(dispatch_job(self.db_path, j["job_id"], adapter=lambda *_: {"status": "FAILED_CONFIRMED", "error_type": "RATE_LIMIT", "msg_id": "123"})["status"], "UNCERTAIN_DELIVERY")

        # Full RF-PROTO-001 drafts table migration with NOT NULL mode
        leg_db = os.path.join(self.tmp.name, "full_legacy_proto1.db")
        with closing(sqlite3.connect(leg_db)) as c:
            c.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT NOT NULL, original_text TEXT NOT NULL, media_path TEXT DEFAULT '', content_origin TEXT NOT NULL, content_rights TEXT NOT NULL, mode TEXT NOT NULL, processed_text TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            c.execute("INSERT INTO drafts VALUES (1, 'old', 'hello', '', 'CEO_ORIGINAL', 'CEO_OWNED', 'COPY', 'hello', '2026-12-09', '2026-12-09')")
            c.commit()
        init_and_migrate(leg_db)
        ok_new, _ = create_or_edit_draft(leg_db, "new", "world", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        self.assertTrue(ok_new)

    def test_13_p2_i4_005_006_008_png_trailing_media_payload_and_blocked_adapter(self):
        good_png = make_valid_png()
        trailing_png = good_png + b"EXTRA"
        ok_tr, _ = save_media_asset(self.db_path, "tr.png", base64.b64encode(trailing_png).decode(), media_dir=self.media_dir)
        self.assertFalse(ok_tr)
        ok_g, m = save_media_asset(self.db_path, "g.png", base64.b64encode(good_png).decode(), media_dir=self.media_dir)
        self.assertTrue(ok_g)
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY", media_asset_id=m["media_asset_id"])
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        seen = []
        def cap_adapter(dest, txt, mode, media_payload):
            seen.append(media_payload)
            return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "M1", "detail": ""}
        res = dispatch_job(self.db_path, j["job_id"], adapter=cap_adapter, media_dir=self.media_dir)
        self.assertEqual(res["status"], "MOCK_COMPLETED")
        self.assertIsInstance(seen[0], dict)
        self.assertEqual(seen[0]["bytes"], good_png)

        # BLOCKED with unknown error_type -> UNCERTAIN_DELIVERY
        _, d2 = create_or_edit_draft(self.db_path, "t2", "hi2", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p2 = create_preview(self.db_path, d2["draft_id"], "eitaa")
        _, j2 = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])
        self.assertEqual(dispatch_job(self.db_path, j2["job_id"], adapter=lambda *_: {"status": "BLOCKED", "error_type": "MYSTERY"})["status"], "UNCERTAIN_DELIVERY")

    def test_14_p2_i4_004_007_unknown_exec_mode_and_lossless_legacy_migration(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE queue_jobs SET execution_mode='UNKNOWN_MODE' WHERE id=?", (j["job_id"],))
        self.assertEqual(dispatch_job(self.db_path, j["job_id"], server_exec_mode="UNKNOWN_MODE")["status"], "BLOCKED")

        leg_db = os.path.join(self.tmp.name, "lossless_legacy.db")
        with closing(sqlite3.connect(leg_db)) as c:
            c.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT NOT NULL, original_text TEXT NOT NULL, media_path TEXT DEFAULT '', content_origin TEXT NOT NULL, content_rights TEXT NOT NULL, mode TEXT NOT NULL, ai_manual_text TEXT DEFAULT '', processed_text TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            c.execute("INSERT INTO drafts VALUES (1, 'old', 'hello', 'old.png', 'CEO_ORIGINAL', 'CEO_OWNED', 'AI_REWRITE', 'candidate', 'candidate', '2026-12-09', '2026-12-09')")
            c.commit()
        init_and_migrate(leg_db)
        with get_db(leg_db) as conn:
            rev = conn.execute("SELECT mode, ai_manual_text FROM content_revisions WHERE draft_id=1").fetchone()
            self.assertEqual(rev["mode"], "AI_REWRITE")
            self.assertEqual(rev["ai_manual_text"], "candidate")

    def test_15_p2_i4_010_011_http_cancel_reschedule_revoke_and_bad_rules(self):
        self._login()
        c_bad, _ = self._req("POST", "/api/drafts", {"title": "t", "original_text": "hi", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "RULES", "rules": []})
        self.assertEqual(c_bad, 400)
        _, d = self._req("POST", "/api/drafts", {"title": "t", "original_text": "hi", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "AI_REWRITE", "ai_manual_text": "ai"})
        _, p = self._req("POST", "/api/preview", {"draft_id": d["draft_id"], "destination": "telegram"})
        _, a = self._req("POST", "/api/approve", {"preview_id": p["preview_id"], "preview_digest": p["preview_digest"]})
        _, pub = self._req("POST", "/api/publish", {"preview_id": p["preview_id"], "preview_digest": p["preview_digest"], "approval_id": a["approval_id"], "scheduled_at": "2099-01-01T00:00:00Z"})
        c_res, r_res = self._req("POST", "/api/jobs/reschedule", {"job_id": pub["job_id"], "scheduled_at": "2099-02-01T00:00:00Z"})
        self.assertEqual(c_res, 200)
        c_can, _ = self._req("POST", "/api/jobs/cancel", {"job_id": pub["job_id"]})
        self.assertEqual(c_can, 200)
        c_rev, _ = self._req("POST", "/api/approvals/revoke", {"approval_id": a["approval_id"]})
        self.assertEqual(c_rev, 200)

    def test_16_cmd050_changed_ai_candidate_and_noncontiguous_idat(self):
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai_v1")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, a = approve_preview(self.db_path, p["preview_id"], p["preview_digest"])
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"], a["approval_id"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE content_revisions SET ai_manual_text='ai_tampered' WHERE draft_id=?", (d["draft_id"],))
        self.assertEqual(dispatch_job(self.db_path, j["job_id"])["status"], "BLOCKED")

        # Noncontiguous IDAT PNG rejected
        def ch(t: bytes, b: bytes) -> bytes:
            return struct.pack(">I", len(b)) + t + b + struct.pack(">I", binascii.crc32(t + b) & 0xFFFFFFFF)
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
        row = b"\x00" + b"\xff\x00\x00" * 2
        idat1 = zlib.compress(row)
        idat2 = zlib.compress(row)
        noncontig_png = b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr) + ch(b"IDAT", idat1) + ch(b"tEXt", b"k\x00v") + ch(b"IDAT", idat2) + ch(b"IEND", b"")
        ok_nc, _ = save_media_asset(self.db_path, "nc.png", base64.b64encode(noncontig_png).decode())
        self.assertFalse(ok_nc)

    def test_17_i7_neg_01_02_recovery_ownership_and_active_worker(self):
        # I7-NEG-01: Invalid recovery ownership rejected
        for bad in (None, object()):
            with self.assertRaises(RuntimeError):
                recover_with_lock(self.db_path, bad)
        lh = acquire_process_lock(canonical_lock_path(self.db_path), db_path=self.db_path)
        lh.close()
        with self.assertRaises(RuntimeError):
            recover_with_lock(self.db_path, lh)

        # I7-NEG-02: Active worker / operational state cannot be recovered
        lh2 = acquire_process_lock(canonical_lock_path(self.db_path), db_path=self.db_path)
        try:
            lh2.mark_operational()
            with self.assertRaises(RuntimeError):
                recover_with_lock(self.db_path, lh2)
        finally:
            lh2.close()

        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE queue_jobs SET status='SENDING', active_claim_id='c1' WHERE id=?", (j["job_id"],))
            conn.execute("UPDATE connector_controls SET in_flight=1, active_claim_id='c1', claim_pid=99999 WHERE destination='telegram'")
        # Alternate lock paths are rejected at acquisition, before recovery can run.
        with self.assertRaises(RuntimeError):
            acquire_process_lock(os.path.join(self.tmp.name, "test3.lock"), db_path=self.db_path)
        with get_db(self.db_path) as conn:
            self.assertEqual(conn.execute("SELECT status FROM queue_jobs WHERE id=?", (j["job_id"],)).fetchone()[0], "SENDING")

    def test_18_i7_neg_03_04_05_digest_finalization_and_revocation(self):
        # I7-NEG-03: Changed revision candidate with identical output blocks dispatch
        rules = {"telegram": {"replacements": [["old", "same"], ["new", "same"]], "signature": "@elm_asma"}}
        _, d = create_or_edit_draft(self.db_path, "t", "orig", "CEO_ORIGINAL", "CEO_OWNED", "HYBRID", "old", rules=rules)
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, a = approve_preview(self.db_path, p["preview_id"], p["preview_digest"])
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"], a["approval_id"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE content_revisions SET ai_manual_text='new' WHERE draft_id=?", (d["draft_id"],))
        self.assertEqual(dispatch_job(self.db_path, j["job_id"])["status"], "BLOCKED")

        # I7-NEG-04: Connector claim mismatch rolls back finalization
        _, d2 = create_or_edit_draft(self.db_path, "t2", "hi2", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p2 = create_preview(self.db_path, d2["draft_id"], "telegram")
        _, j2 = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])

        def tamper_claim_adapter(dest, text, mode, media=None):
            with get_db(self.db_path) as c:
                c.execute("UPDATE connector_controls SET active_claim_id='different' WHERE destination='telegram'")
            return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "MOCK-TG", "detail": ""}

        res = dispatch_job(self.db_path, j2["job_id"], adapter=tamper_claim_adapter)
        self.assertEqual(res["status"], "STALE_CLAIM_REJECTED")
        with get_db(self.db_path) as conn:
            jr = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (j2["job_id"],)).fetchone()
            cr = conn.execute("SELECT in_flight, active_claim_id FROM connector_controls WHERE destination='telegram'").fetchone()
            att = conn.execute("SELECT COUNT(*) AS cnt FROM delivery_attempts WHERE job_id=?", (j2["job_id"],)).fetchone()
            self.assertEqual(jr["status"], "SENDING")
            self.assertEqual(cr["in_flight"], 1)
            self.assertEqual(cr["active_claim_id"], "different")
            self.assertEqual(att["cnt"], 0)
            conn.execute("UPDATE connector_controls SET in_flight=0, active_claim_id='' WHERE destination='telegram'")

        # I7-NEG-05: Revoked approval prevents rescheduling
        from services import reschedule_job
        _, d3 = create_or_edit_draft(self.db_path, "t3", "hi3", "CEO_ORIGINAL", "CEO_OWNED", "AI_REWRITE", "ai3")
        _, p3 = create_preview(self.db_path, d3["draft_id"], "telegram")
        _, a3 = approve_preview(self.db_path, p3["preview_id"], p3["preview_digest"])
        _, j3 = enqueue_publication(self.db_path, p3["preview_id"], p3["preview_digest"], a3["approval_id"], scheduled_at="2099-01-01T00:00:00Z")
        self.assertTrue(revoke_approval(self.db_path, a3["approval_id"]))
        ok_rs, _ = reschedule_job(self.db_path, j3["job_id"], "2099-02-01T00:00:00Z")
        self.assertFalse(ok_rs)

    def test_19_i7_neg_06_07_08_media_plte_size_and_zero_adapter(self):
        # I7-NEG-06: Malformed PNG palette rejected
        def ch(t: bytes, b: bytes) -> bytes:
            return struct.pack(">I", len(b)) + t + b + struct.pack(">I", binascii.crc32(t + b) & 0xFFFFFFFF)
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
        idat = zlib.compress(b"".join(b"\x00" + b"\xff\x00\x00" * 2 for _ in range(2)))
        bad_plte_png = b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr) + ch(b"PLTE", b"\x01\x02") + ch(b"IDAT", idat) + ch(b"IEND", b"")
        ok_plte, _ = save_media_asset(self.db_path, "bad_plte.png", base64.b64encode(bad_plte_png).decode())
        self.assertFalse(ok_plte)

        # I7-NEG-07: Deterministic large supported media payload (<= 2 MiB raw, > 2.62 MB JSON) works via HTTP /api/media
        self._login()
        big_png = make_valid_png(800, 872, compress_level=0)
        self.assertTrue(2_090_000 <= len(big_png) <= 2 * 1024 * 1024, f"unexpected big_png size: {len(big_png)}")
        payload_dict = {"filename": "big.png", "content_b64": base64.b64encode(big_png).decode("ascii")}
        json_payload = json.dumps(payload_dict).encode("utf-8")
        self.assertGreater(len(json_payload), 2_621_440)
        c_m, _ = self._req("POST", "/api/media", payload_dict)
        self.assertEqual(c_m, 200)

        # Oversize PNG (> 2 MiB raw) must be rejected with HTTP 400
        oversize_png = make_valid_png(800, 874, compress_level=0)
        self.assertGreater(len(oversize_png), 2 * 1024 * 1024)
        c_ov, _ = self._req(
            "POST",
            "/api/media",
            {"filename": "oversize.png", "content_b64": base64.b64encode(oversize_png).decode("ascii")},
        )
        self.assertEqual(c_ov, 400)

        # Ordinary non-media endpoint still enforces 64 KiB body limit
        c_big_draft, _ = self._req("POST", "/api/drafts", {"title": "t", "original_text": "x" * 70000, "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"})
        self.assertEqual(c_big_draft, 413)

        # I7-NEG-08: Missing or corrupt approved media produces zero adapter calls
        png_ok = make_valid_png()
        _, m = save_media_asset(self.db_path, "ok.png", base64.b64encode(png_ok).decode())
        _, d = create_or_edit_draft(self.db_path, "t", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY", media_asset_id=m["media_asset_id"])
        _, p = create_preview(self.db_path, d["draft_id"], "telegram")
        _, j = enqueue_publication(self.db_path, p["preview_id"], p["preview_digest"])
        with get_db(self.db_path) as conn:
            conn.execute("UPDATE media_assets SET image_bytes=X'001122' WHERE id=?", (m["media_asset_id"],))
        called = {"n": 0}

        def spy_adapter(dest, text, mode, media=None):
            called["n"] += 1
            return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "M1", "detail": ""}

        res_m = dispatch_job(self.db_path, j["job_id"], adapter=spy_adapter)
        self.assertEqual(res_m["status"], "BLOCKED")
        self.assertEqual(called["n"], 0)

    def test_20_i7_neg_09_10_lossless_migration_and_rollback(self):
        # I7-NEG-09: Complete historical draft and queue records survive migration
        leg_db = os.path.join(self.tmp.name, "legacy_full.db")
        with closing(sqlite3.connect(leg_db)) as c:
            c.executescript(
                """
                CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT, original_text TEXT, content_origin TEXT, content_rights TEXT, mode TEXT, ai_manual_text TEXT, processed_text TEXT, media_path TEXT, approved INTEGER, approval_hash TEXT, created_at TEXT, updated_at TEXT);
                INSERT INTO drafts VALUES (1, 'old', 'orig', 'CEO_ORIGINAL', 'CEO_OWNED', 'RULES', '', 'proc_old', '', 1, 'ahash_1', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z');
                CREATE TABLE queue_jobs (id INTEGER PRIMARY KEY, draft_id INTEGER, destination TEXT, delivery_key TEXT UNIQUE, final_text TEXT, mode TEXT, status TEXT, scheduled_at TEXT, provider_msg_id TEXT, error_detail TEXT, created_at TEXT);
                INSERT INTO queue_jobs VALUES (1, 1, 'telegram', 'k1', 'proc_old', 'RULES', 'QUEUED', '', '', '', '2026-01-02T00:00:00Z');
                """
            )
        init_and_migrate(leg_db)
        with get_db(leg_db) as c:
            da = c.execute("SELECT raw_json FROM legacy_audit_log WHERE source_table='drafts' AND record_id=1").fetchone()
            qa = c.execute("SELECT raw_json FROM legacy_audit_log WHERE source_table='queue_jobs' AND record_id=1").fetchone()
            self.assertIsNotNone(da)
            self.assertIsNotNone(qa)
            d_raw = json.loads(da["raw_json"])
            self.assertEqual(d_raw["content_origin"], "CEO_ORIGINAL")
            self.assertEqual(d_raw["updated_at"], "2026-01-02T00:00:00Z")
            self.assertEqual(d_raw["processed_text"], "proc_old")
            q_raw = json.loads(qa["raw_json"])
            self.assertEqual(q_raw["status"], "QUEUED")

        # I7-NEG-10: Interrupted migration safely rolls back without partial state
        bad_db = os.path.join(self.tmp.name, "bad_mig.db")
        with closing(sqlite3.connect(bad_db)) as c:
            c.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, title TEXT)")
        with self.assertRaises(sqlite3.OperationalError):
            init_and_migrate(bad_db)
        with closing(sqlite3.connect(bad_db)) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertNotIn("drafts_v2", tables)

    def test_21_i7_neg_11_12_13_strict_http_and_expected_revision(self):
        self._login()
        # I7-NEG-11: Boolean identifiers rejected
        c1, _ = self._req("POST", "/api/preview", {"draft_id": True, "destination": "telegram"})
        self.assertEqual(c1, 400)
        c2, _ = self._req("POST", "/api/approve", {"preview_id": True, "preview_digest": "abc"})
        self.assertEqual(c2, 400)
        c3, _ = self._req("POST", "/api/jobs/cancel", {"job_id": True})
        self.assertEqual(c3, 400)

        # I7-NEG-12: Non-string content rejected
        c4, _ = self._req("POST", "/api/drafts", {"title": "t", "original_text": ["bad", "list"], "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"})
        self.assertEqual(c4, 400)
        c5, _ = self._req("POST", "/api/auth/login", {"password": ["not", "str"]}, use_auth=False)
        self.assertEqual(c5, 400)

        # I7-NEG-13: Stale expected_revision rejected with 409
        c_ok, d1 = self._req("POST", "/api/drafts", {"title": "t", "original_text": "v1", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"})
        self.assertEqual(c_ok, 200)
        c_ed, d2 = self._req("POST", "/api/drafts", {"draft_id": d1["draft_id"], "expected_revision": 1, "title": "t", "original_text": "v2", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"})
        self.assertEqual(c_ed, 200)
        c_stale, _ = self._req("POST", "/api/drafts", {"draft_id": d1["draft_id"], "expected_revision": 1, "title": "t", "original_text": "v3", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"})
        self.assertEqual(c_stale, 409)

    def test_22_i7_neg_14_15_16_frontend_state_contracts(self):
        html_path = os.path.join(os.path.dirname(__file__), "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        # I7-NEG-14: Media selection invalidates old approval immediately
        self.assertIn("async function uploadMedia()", html)
        self.assertIn("invalidateLocalState();", html.split("async function uploadMedia()", 1)[1].split("async function loadState()", 1)[0])
        # I7-NEG-15: Stale async responses cannot restore approval
        self.assertIn("if (seq !== reqSeq || isDirty || !currentPreview) return;", html)
        # I7-NEG-16: Blank draft resets all fields and does not preselect ownership
        blank_fn = html.split("function newBlankDraft()", 1)[1].split("function buildAiPrompt()", 1)[0]
        self.assertIn("document.getElementById('origin').value = '';", blank_fn)
        self.assertIn("document.getElementById('rights').value = '';", blank_fn)
        self.assertIn("document.getElementById('aiTone').value = '';", blank_fn)

    def test_23_cmd053_fix01_fix02_real_subprocess_crash_and_cross_process_lock(self):
        import app as app_mod
        import migrations as mig_mod

        bootstrap_application = getattr(app_mod, "bootstrap_application", None)
        if bootstrap_application is None:
            self.fail("bootstrap_application is not implemented in app")
        ProcessLockHandle = getattr(app_mod, "ProcessLockHandle", None) or getattr(mig_mod, "ProcessLockHandle", None)
        if ProcessLockHandle is None:
            self.fail("ProcessLockHandle is not implemented in app or migrations")

        proto_dir = os.path.dirname(os.path.abspath(__file__))

        # Part 1 (FIX-01): Real subprocess crashes via os._exit(1) right after setting SENDING + in_flight=1
        crash_db = os.path.join(self.tmp.name, "crash_fix01.db")
        init_and_migrate(crash_db)
        _, d_prev = create_or_edit_draft(crash_db, "prev", "before crash", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p_prev = create_preview(crash_db, d_prev["draft_id"], "eitaa")
        _, j_prev = enqueue_publication(crash_db, p_prev["preview_id"], p_prev["preview_digest"])

        _, d_tg = create_or_edit_draft(crash_db, "tg", "crash target", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p_tg = create_preview(crash_db, d_tg["draft_id"], "telegram")
        _, j_tg = enqueue_publication(crash_db, p_tg["preview_id"], p_tg["preview_digest"])

        _, d_ei = create_or_edit_draft(crash_db, "ei", "unaffected dest", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p_ei = create_preview(crash_db, d_ei["draft_id"], "eitaa")
        _, j_ei = enqueue_publication(crash_db, p_ei["preview_id"], p_ei["preview_digest"])

        crash_script = """
import os, sys
sys.path.insert(0, sys.argv[1])
db_path = sys.argv[2]
prev_job_id = int(sys.argv[3])
tg_job_id = int(sys.argv[4])
from app import bootstrap_application
from migrations import get_db
from services import dispatch_job

_boot = bootstrap_application(db_path)
res0 = dispatch_job(db_path, prev_job_id)
if res0.get("status") != "MOCK_COMPLETED":
    os._exit(3)

def crash_adapter(dest, txt, mode, media=None):
    with get_db(db_path) as conn:
        jr = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (tg_job_id,)).fetchone()
        cr = conn.execute("SELECT in_flight FROM connector_controls WHERE destination='telegram'").fetchone()
        if not jr or jr["status"] != "SENDING" or not cr or cr["in_flight"] != 1:
            os._exit(4)
    os.write(1, b"ADAPTER_CRASH_ARMED\\n")
    os._exit(1)

dispatch_job(db_path, tg_job_id, adapter=crash_adapter)
os._exit(5)
"""
        proc = subprocess.run(
            [sys.executable, "-c", crash_script, proto_dir, crash_db, str(j_prev["job_id"]), str(j_tg["job_id"])],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 1, msg=f"stdout={proc.stdout!r}, stderr={proc.stderr!r}")
        self.assertIn("ADAPTER_CRASH_ARMED", proc.stdout)

        # Fresh bootstrap_application in parent process recovers interrupted job and holds affected connector
        boot_parent = bootstrap_application(crash_db)
        try:
            with get_db(crash_db) as conn:
                j_tg_row = conn.execute("SELECT status, destination, final_text FROM queue_jobs WHERE id=?", (j_tg["job_id"],)).fetchone()
                j_prev_row = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (j_prev["job_id"],)).fetchone()
                prev_attempts = conn.execute("SELECT outcome_status FROM delivery_attempts WHERE job_id=?", (j_prev["job_id"],)).fetchall()
                tg_attempts = conn.execute("SELECT outcome_status FROM delivery_attempts WHERE job_id=?", (j_tg["job_id"],)).fetchall()

            self.assertEqual(j_tg_row["status"], "UNCERTAIN_DELIVERY")
            self.assertEqual(j_tg_row["destination"], "telegram")
            self.assertEqual(j_tg_row["final_text"], "crash target")
            self.assertEqual(j_prev_row["status"], "MOCK_COMPLETED")
            self.assertGreaterEqual(len(prev_attempts), 1)
            self.assertEqual(prev_attempts[0]["outcome_status"], "MOCK_COMPLETED")
            for att in tg_attempts:
                self.assertNotEqual(att["outcome_status"], "MOCK_COMPLETED")

            # Affected connector (telegram) is held; new dispatch must be BLOCKED with 0 adapter calls
            _, d_tg2 = create_or_edit_draft(crash_db, "tg2", "blocked after crash", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
            _, p_tg2 = create_preview(crash_db, d_tg2["draft_id"], "telegram")
            _, j_tg2 = enqueue_publication(crash_db, p_tg2["preview_id"], p_tg2["preview_digest"])
            tg2_calls = []

            def spy_tg(dest, txt, mode, media=None):
                tg2_calls.append(dest)
                return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "X", "detail": ""}

            self.assertEqual(dispatch_job(crash_db, j_tg2["job_id"], adapter=spy_tg)["status"], "BLOCKED")
            self.assertEqual(len(tg2_calls), 0)

            # Unaffected connector (eitaa) remains usable
            res_ei = dispatch_job(crash_db, j_ei["job_id"])
            self.assertEqual(res_ei["status"], "MOCK_COMPLETED")
        finally:
            _close_bootstrap_result(boot_parent)

        # Part 2 (FIX-02): Forged/unlocked ProcessLockHandle rejected and cross-process canonical lock enforced
        lock_db = os.path.join(self.tmp.name, "lock_fix02.db")
        init_and_migrate(lock_db)
        canonical_lock = lock_db + ".lock"

        sig = inspect.signature(ProcessLockHandle)
        with open(canonical_lock, "a+b") as unlocked_f:
            pos_args = []
            kwargs = {}
            for idx, (pname, param) in enumerate(sig.parameters.items()):
                if pname == "self":
                    continue
                if idx == 0 or pname in ("fh", "fp", "file", "file_obj", "handle", "stream"):
                    val = unlocked_f
                elif pname in ("lock_path", "path", "filepath", "lock_file"):
                    val = canonical_lock
                elif pname == "db_path":
                    val = lock_db
                elif pname in ("pid", "owner_pid"):
                    val = os.getpid()
                elif pname in ("locked", "is_locked", "acquired", "closed", "operational", "is_operational"):
                    val = False
                elif param.default is not inspect.Parameter.empty:
                    continue
                else:
                    val = None
                if param.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
                    pos_args.append(val)
                elif param.kind == inspect.Parameter.KEYWORD_ONLY:
                    kwargs[pname] = val

            with self.assertRaises(RuntimeError):
                fake_lh = ProcessLockHandle(*pos_args, **kwargs)
                recover_with_lock(lock_db, fake_lh)

        _, d_hold = create_or_edit_draft(lock_db, "hold", "hold text", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
        _, p_hold = create_preview(lock_db, d_hold["draft_id"], "telegram")
        _, j_hold = enqueue_publication(lock_db, p_hold["preview_id"], p_hold["preview_digest"])

        hold_script = """
import os, sys
sys.path.insert(0, sys.argv[1])
db_path = sys.argv[2]
job_id = int(sys.argv[3])
from app import bootstrap_application
from migrations import get_db
from services import dispatch_job

boot = bootstrap_application(db_path)

def wait_adapter(dest, txt, mode, media=None):
    with get_db(db_path) as conn:
        jr = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (job_id,)).fetchone()
        cr = conn.execute("SELECT in_flight FROM connector_controls WHERE destination='telegram'").fetchone()
        if not jr or jr["status"] != "SENDING" or not cr or cr["in_flight"] != 1:
            os.write(1, b"BAD_STATE\\n")
            return {"status": "FAILED_CONFIRMED", "error_type": "INTERNAL", "msg_id": "", "detail": "bad state"}
    os.write(1, b"HOLDING_LOCK_AND_SENDING\\n")
    sys.stdin.readline()
    return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "MOCK-HOLD", "detail": ""}

try:
    res = dispatch_job(db_path, job_id, adapter=wait_adapter)
    if res.get("status") != "MOCK_COMPLETED":
        sys.exit(2)
finally:
    items = list(boot.values()) if isinstance(boot, dict) else (list(boot) if isinstance(boot, (tuple, list)) else [boot])
    for item in items:
        for attr in ("lock_handle", "lock", "_lock_handle", "_lock"):
            lh = getattr(item, attr, None)
            if lh is not None and hasattr(lh, "close"):
                try:
                    lh.close()
                except Exception:
                    pass
        if hasattr(item, "close"):
            try:
                item.close()
            except Exception:
                pass
"""
        try_lock_script = """
import sys
sys.path.insert(0, sys.argv[1])
from app import acquire_process_lock
try:
    lh = acquire_process_lock(sys.argv[2], db_path=sys.argv[3])
    lh.close()
    sys.stdout.write("UNEXPECTED_ACQUIRE\\n")
    sys.exit(2)
except (RuntimeError, OSError) as exc:
    sys.stdout.write(f"LOCK_REJECTED:{type(exc).__name__}\\n")
    sys.exit(0)
"""
        proc_a = subprocess.Popen(
            [sys.executable, "-c", hold_script, proto_dir, lock_db, str(j_hold["job_id"])],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready_line = proc_a.stdout.readline().strip()
            if ready_line != "HOLDING_LOCK_AND_SENDING":
                proc_a.kill()
                proc_a.wait(timeout=5)
                self.fail(f"proc_a failed: ready_line={ready_line!r}, stderr={proc_a.stderr.read()!r}")

            proc_b = subprocess.run(
                [sys.executable, "-c", try_lock_script, proto_dir, canonical_lock, lock_db],
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc_b.returncode, 0, msg=f"stdout={proc_b.stdout!r}, stderr={proc_b.stderr!r}")
            self.assertIn("LOCK_REJECTED:", proc_b.stdout)

            with get_db(lock_db) as conn:
                jr_mid = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (j_hold["job_id"],)).fetchone()
                cr_mid = conn.execute("SELECT in_flight FROM connector_controls WHERE destination='telegram'").fetchone()
                self.assertEqual(jr_mid["status"], "SENDING")
                self.assertEqual(cr_mid["in_flight"], 1)

            proc_a.stdin.write("go\n")
            proc_a.stdin.flush()
            proc_a.wait(timeout=10)
            self.assertEqual(proc_a.returncode, 0, msg=f"proc_a stderr={proc_a.stderr.read()!r}")
            with get_db(lock_db) as conn:
                jr_done = conn.execute("SELECT status FROM queue_jobs WHERE id=?", (j_hold["job_id"],)).fetchone()
                self.assertEqual(jr_done["status"], "MOCK_COMPLETED")
        finally:
            if proc_a.poll() is None:
                proc_a.kill()
                proc_a.wait(timeout=5)
            for stream in (proc_a.stdin, proc_a.stdout, proc_a.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def test_24_cmd053_fix03_fail_closed_unknown_mode_and_blank_digest(self):
        self._login()
        adapter_calls = []

        def spy_adapter(dest, txt, mode, media=None):
            adapter_calls.append((dest, txt, mode))
            return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": "M1", "detail": ""}

        # 1. Tampered revision before create_preview (unknown mode + blank digest, and each individually)
        for label, sql_set in (
            ("both", "mode='UNKNOWN_MODE', revision_digest=''"),
            ("unknown_mode", "mode='UNKNOWN_MODE'"),
            ("blank_digest", "revision_digest=''"),
        ):
            _, d = create_or_edit_draft(self.db_path, f"t_{label}", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
            with get_db(self.db_path) as conn:
                conn.execute(f"UPDATE content_revisions SET {sql_set} WHERE draft_id=?", (d["draft_id"],))
            ok_p, res_p = create_preview(self.db_path, d["draft_id"], "telegram")
            self.assertFalse(ok_p, msg=f"create_preview unexpectedly succeeded for {label}")
            if isinstance(res_p, dict) and "code" in res_p:
                self.assertIn(res_p["code"], (400, 409))
            c_hp, _ = self._req("POST", "/api/preview", {"draft_id": d["draft_id"], "destination": "telegram"})
            self.assertIn(c_hp, (400, 409))

        # 2. Tampered revision before enqueue_publication (after valid preview)
        for label, sql_set in (
            ("both", "mode='UNKNOWN_MODE', revision_digest=''"),
            ("unknown_mode", "mode='UNKNOWN_MODE'"),
            ("blank_digest", "revision_digest=''"),
        ):
            _, d2 = create_or_edit_draft(self.db_path, f"e_{label}", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
            ok_p2, p2 = create_preview(self.db_path, d2["draft_id"], "telegram")
            self.assertTrue(ok_p2)
            with get_db(self.db_path) as conn:
                conn.execute(f"UPDATE content_revisions SET {sql_set} WHERE draft_id=?", (d2["draft_id"],))
            ok_e, res_e = enqueue_publication(self.db_path, p2["preview_id"], p2["preview_digest"])
            self.assertFalse(ok_e, msg=f"enqueue_publication unexpectedly succeeded for {label}")
            if isinstance(res_e, dict) and "code" in res_e:
                self.assertIn(res_e["code"], (400, 409))
            c_he, _ = self._req("POST", "/api/publish", {"preview_id": p2["preview_id"], "preview_digest": p2["preview_digest"]})
            self.assertIn(c_he, (400, 409))

        # 3. Tampered revision before dispatch_job (after valid preview & enqueue)
        for label, sql_set in (
            ("both", "mode='UNKNOWN_MODE', revision_digest=''"),
            ("unknown_mode", "mode='UNKNOWN_MODE'"),
            ("blank_digest", "revision_digest=''"),
        ):
            _, d3 = create_or_edit_draft(self.db_path, f"j_{label}", "hi", "CEO_ORIGINAL", "CEO_OWNED", "COPY")
            _, p3 = create_preview(self.db_path, d3["draft_id"], "telegram")
            _, j3 = enqueue_publication(self.db_path, p3["preview_id"], p3["preview_digest"])
            with get_db(self.db_path) as conn:
                conn.execute(f"UPDATE content_revisions SET {sql_set} WHERE draft_id=?", (d3["draft_id"],))
            res_d = dispatch_job(self.db_path, j3["job_id"], adapter=spy_adapter)
            self.assertEqual(res_d["status"], "BLOCKED", msg=f"dispatch_job did not BLOCK for {label}: {res_d}")

        self.assertEqual(len(adapter_calls), 0)

    def test_25_cmd053_fix04_session_refresh_csrf_and_fix06_bounded_rules(self):
        # FIX-04: /api/auth/status exposes csrf_token only when authenticated, never session_id
        c_unauth, r_unauth = self._req("GET", "/api/auth/status", use_auth=False)
        self.assertEqual(c_unauth, 200)
        self.assertNotIn("csrf_token", r_unauth)
        self.assertNotIn("session_id", r_unauth)

        self._login()
        c_auth, r_auth = self._req("GET", "/api/auth/status", use_auth=False)
        self.assertEqual(c_auth, 200)
        self.assertIn("csrf_token", r_auth)
        self.assertIsInstance(r_auth["csrf_token"], str)
        self.assertTrue(len(r_auth["csrf_token"]) > 0)
        self.assertNotIn("session_id", r_auth)

        # Returned CSRF token from /api/auth/status works for subsequent mutating requests (e.g., after refresh)
        c_mut, _ = self._req(
            "POST",
            "/api/drafts",
            {"title": "csrf_refresh", "original_text": "hello", "content_origin": "CEO_ORIGINAL", "content_rights": "CEO_OWNED", "mode": "COPY"},
            headers={"X-CSRF-Token": r_auth["csrf_token"]},
            use_auth=False,
        )
        self.assertEqual(c_mut, 200)

        c_out, _ = self._req("POST", "/api/auth/logout", {})
        self.assertEqual(c_out, 200)
        c_after_out, r_after_out = self._req("GET", "/api/auth/status", use_auth=False)
        self.assertEqual(c_after_out, 200)
        self.assertNotIn("csrf_token", r_after_out)
        self.assertNotIn("session_id", r_after_out)

        # Re-login for FIX-06 tests
        self._login()

        # FIX-06a: Empty replacement search string ["", "x"] rejected with 400
        bad_rules = {"telegram": {"replacements": [["", "x"]], "signature": ""}}
        c_empty, _ = self._req(
            "POST",
            "/api/drafts",
            {
                "title": "bad_rule",
                "original_text": "hello",
                "content_origin": "CEO_ORIGINAL",
                "content_rights": "CEO_OWNED",
                "mode": "RULES",
                "rules": bad_rules,
            },
        )
        self.assertEqual(c_empty, 400)
        ok_empty_svc, _ = create_or_edit_draft(self.db_path, "bad_rule_svc", "hello", "CEO_ORIGINAL", "CEO_OWNED", "RULES", rules=bad_rules)
        self.assertFalse(ok_empty_svc)

        # FIX-06b: Oversized rule output (> 20,000 chars) rejected cleanly (400 at draft or preview, never 200 preview / 500)
        oversize_rules = {"telegram": {"replacements": [["a", "b" * 50]], "signature": ""}}
        c_ov_d, r_ov_d = self._req(
            "POST",
            "/api/drafts",
            {
                "title": "ov_rule",
                "original_text": "a" * 500,
                "content_origin": "CEO_ORIGINAL",
                "content_rights": "CEO_OWNED",
                "mode": "RULES",
                "rules": oversize_rules,
            },
        )
        if c_ov_d == 200:
            c_ov_p, _ = self._req("POST", "/api/preview", {"draft_id": r_ov_d["draft_id"], "destination": "telegram"})
            self.assertEqual(c_ov_p, 400)
        else:
            self.assertEqual(c_ov_d, 400)

        ok_ov_svc, r_ov_svc = create_or_edit_draft(self.db_path, "ov_svc", "a" * 500, "CEO_ORIGINAL", "CEO_OWNED", "RULES", rules=oversize_rules)
        if ok_ov_svc:
            ok_ov_prev, _ = create_preview(self.db_path, r_ov_svc["draft_id"], "telegram")
            self.assertFalse(ok_ov_prev)

    def test_26_cmd053_fix05_multi_destination_and_js_contracts(self):
        self._login()
        rules = {
            "telegram": {"replacements": [["hello", "tg_hello"]], "signature": "@tg_chan"},
            "eitaa": {"replacements": [["hello", "eitaa_hello"]], "signature": "@eitaa_chan"},
        }
        c_d, d = self._req(
            "POST",
            "/api/drafts",
            {
                "title": "multi_dest",
                "original_text": "hello world",
                "content_origin": "CEO_ORIGINAL",
                "content_rights": "CEO_OWNED",
                "mode": "RULES",
                "rules": rules,
            },
        )
        self.assertEqual(c_d, 200)

        c_ptg, p_tg = self._req("POST", "/api/preview", {"draft_id": d["draft_id"], "destination": "telegram"})
        c_pei, p_ei = self._req("POST", "/api/preview", {"draft_id": d["draft_id"], "destination": "eitaa"})
        self.assertEqual(c_ptg, 200)
        self.assertEqual(c_pei, 200)
        self.assertNotEqual(p_tg["preview_id"], p_ei["preview_id"])
        self.assertNotEqual(p_tg["preview_digest"], p_ei["preview_digest"])
        self.assertIn("tg_hello", p_tg["final_text"])
        self.assertIn("eitaa_hello", p_ei["final_text"])

        if "revision_id" in p_tg and "revision_id" in p_ei:
            self.assertEqual(p_tg["revision_id"], p_ei["revision_id"])
        with get_db(self.db_path) as conn:
            rev_cnt = conn.execute(
                "SELECT COUNT(*) FROM content_revisions WHERE draft_id=?",
                (d["draft_id"],),
            ).fetchone()[0]
            self.assertEqual(rev_cnt, 1)

        c_atg, a_tg = self._req("POST", "/api/approve", {"preview_id": p_tg["preview_id"], "preview_digest": p_tg["preview_digest"]})
        c_aei, a_ei = self._req("POST", "/api/approve", {"preview_id": p_ei["preview_id"], "preview_digest": p_ei["preview_digest"]})
        self.assertEqual(c_atg, 200)
        self.assertEqual(c_aei, 200)
        self.assertNotEqual(a_tg["approval_id"], a_ei["approval_id"])
        with get_db(self.db_path) as conn:
            app_rows = conn.execute(
                "SELECT preview_id FROM approvals WHERE id IN (?, ?)",
                (a_tg["approval_id"], a_ei["approval_id"]),
            ).fetchall()
            self.assertEqual({r["preview_id"] for r in app_rows}, {p_tg["preview_id"], p_ei["preview_id"]})

        c_jtg, j_tg = self._req(
            "POST",
            "/api/publish",
            {
                "preview_id": p_tg["preview_id"],
                "preview_digest": p_tg["preview_digest"],
                "approval_id": a_tg["approval_id"],
                "scheduled_at": "2099-01-01T00:00:00Z",
            },
        )
        c_jei, j_ei = self._req(
            "POST",
            "/api/publish",
            {
                "preview_id": p_ei["preview_id"],
                "preview_digest": p_ei["preview_digest"],
                "approval_id": a_ei["approval_id"],
                "scheduled_at": "2099-01-02T00:00:00Z",
            },
        )
        self.assertEqual(c_jtg, 200)
        self.assertEqual(c_jei, 200)
        self.assertNotEqual(j_tg["job_id"], j_ei["job_id"])

        c_root, html_root = self._req("GET", "/", use_auth=False)
        self.assertEqual(c_root, 200)
        self.assertIn("<script", html_root.lower())

        c_st, state = self._req("GET", "/api/state")
        self.assertEqual(c_st, 200)
        job_ids = {job["id"] for job in state.get("jobs", state.get("queue_jobs", []))}
        if job_ids:
            self.assertIn(j_tg["job_id"], job_ids)
            self.assertIn(j_ei["job_id"], job_ids)

        with get_db(self.db_path) as conn:
            q_rows = conn.execute(
                "SELECT id, destination, status, scheduled_at FROM queue_jobs WHERE id IN (?, ?)",
                (j_tg["job_id"], j_ei["job_id"]),
            ).fetchall()
            self.assertEqual(len(q_rows), 2)
            by_dest = {r["destination"]: r for r in q_rows}
            self.assertEqual(by_dest["telegram"]["status"], "SCHEDULED")
            self.assertIn(by_dest["telegram"]["scheduled_at"], ("2099-01-01T00:00:00+00:00", "2099-01-01T00:00:00Z"))
            self.assertEqual(by_dest["eitaa"]["status"], "SCHEDULED")
            self.assertIn(by_dest["eitaa"]["scheduled_at"], ("2099-01-02T00:00:00+00:00", "2099-01-02T00:00:00Z"))

        self.assertEqual(dispatch_job(self.db_path, j_tg["job_id"])["status"], "NOT_DUE")
        self.assertEqual(dispatch_job(self.db_path, j_ei["job_id"])["status"], "NOT_DUE")


if __name__ == "__main__":
    unittest.main()
