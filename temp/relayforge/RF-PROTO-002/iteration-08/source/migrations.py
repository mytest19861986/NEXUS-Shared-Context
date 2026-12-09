import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from config import DB_PATH

_LOCK_SECRET = object()


def canonical_lock_path(db_path: str) -> str:
    return os.path.abspath(db_path) + ".lock"


def get_db(db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return closing(conn)


class ProcessLockHandle:
    """OS-backed exclusive process lock handle bound to a database instance and lifecycle state."""

    def __init__(self, file_obj, lock_path: str, db_path: str | None = None, token: str = "", *, _capability: object = None):
        if _capability is not _LOCK_SECRET:
            raise RuntimeError("ProcessLockHandle must be created via acquire_process_lock")
        self._capability = _capability
        self._file = file_obj
        self.lock_path = os.path.abspath(lock_path)
        self.db_path = os.path.abspath(db_path) if db_path else None
        self.pid = os.getpid()
        self.token = token or secrets.token_hex(16)
        self._active = True
        self.operational = False
        self.recovered_dbs: set[str] = set()

    def is_valid_for(self, db_path: str) -> bool:
        if getattr(self, "_capability", None) is not _LOCK_SECRET:
            return False
        if not self._active or self._file is None or self._file.closed:
            return False
        if self.pid != os.getpid():
            return False
        abs_db = os.path.abspath(db_path)
        if self.db_path is not None and self.db_path != abs_db:
            return False
        if self.lock_path != canonical_lock_path(abs_db):
            return False
        try:
            fstat = os.fstat(self._file.fileno())
            pstat = os.stat(self.lock_path)
            if (fstat.st_dev, fstat.st_ino) != (pstat.st_dev, pstat.st_ino):
                return False
        except OSError:
            return False
        return True

    def mark_operational(self):
        self.operational = True

    def close(self):
        if self._file is not None and not self._file.closed:
            try:
                if os.name == "nt":
                    import msvcrt
                    try:
                        self._file.seek(0)
                        msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                else:
                    import fcntl
                    try:
                        fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
            finally:
                self._file.close()
        self._active = False


def acquire_process_lock(lock_path: str, db_path: str | None = None) -> ProcessLockHandle:
    abs_lock = os.path.abspath(lock_path)
    os.makedirs(os.path.dirname(abs_lock) or ".", exist_ok=True)
    f = open(abs_lock, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = secrets.token_hex(16)
        f.seek(0)
        f.truncate()
        f.write(json.dumps({"pid": os.getpid(), "token": token, "db_path": os.path.abspath(db_path) if db_path else ""}))
        f.flush()
        return ProcessLockHandle(f, abs_lock, db_path=db_path, token=token, _capability=_LOCK_SECRET)
    except Exception:
        f.close()
        raise


def init_and_migrate(db_path: str = DB_PATH, recover_on_boot: bool = False):
    now = datetime.now(timezone.utc).isoformat()
    ddl_statements = [
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS owner_credentials (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            salt_hex TEXT NOT NULL,
            pw_hash_hex TEXT NOT NULL,
            failed_attempts INTEGER DEFAULT 0,
            locked_until REAL DEFAULT 0,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            csrf_token TEXT NOT NULL,
            expires_at REAL NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            original_text TEXT NOT NULL,
            content_origin TEXT NOT NULL,
            content_rights TEXT NOT NULL,
            current_revision INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS content_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            original_text TEXT NOT NULL,
            mode TEXT NOT NULL,
            ai_manual_text TEXT DEFAULT '',
            media_asset_id INTEGER DEFAULT 0,
            media_digest TEXT DEFAULT '',
            rules_json TEXT DEFAULT '{}',
            ai_prompt TEXT DEFAULT '',
            ai_tone TEXT DEFAULT '',
            revision_digest TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(draft_id, revision)
        )""",
        """CREATE TABLE IF NOT EXISTS media_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            byte_size INTEGER NOT NULL,
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            sha256 TEXT UNIQUE NOT NULL,
            image_bytes BLOB DEFAULT X'',
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS destination_previews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            destination TEXT NOT NULL,
            mode TEXT NOT NULL,
            final_text TEXT NOT NULL,
            media_digest TEXT DEFAULT '',
            content_origin TEXT NOT NULL,
            content_rights TEXT NOT NULL,
            revision_digest TEXT DEFAULT '',
            preview_digest TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            preview_id INTEGER NOT NULL,
            preview_digest TEXT NOT NULL,
            revoked INTEGER DEFAULT 0,
            approved_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS publication_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            approval_id INTEGER NOT NULL,
            destination TEXT NOT NULL,
            mode TEXT NOT NULL,
            final_text TEXT NOT NULL,
            media_digest TEXT DEFAULT '',
            content_origin TEXT NOT NULL,
            content_rights TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            revision_digest TEXT DEFAULT '',
            snapshot_digest TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS queue_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER DEFAULT 0,
            draft_id INTEGER NOT NULL,
            destination TEXT NOT NULL,
            delivery_key TEXT UNIQUE NOT NULL,
            final_text TEXT NOT NULL,
            media_digest TEXT DEFAULT '',
            mode TEXT NOT NULL,
            execution_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            scheduled_at TEXT DEFAULT '',
            active_claim_id TEXT DEFAULT '',
            provider_msg_id TEXT DEFAULT '',
            error_detail TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS connector_controls (
            destination TEXT PRIMARY KEY,
            stopped INTEGER DEFAULT 0,
            stop_reason TEXT DEFAULT '',
            in_flight INTEGER DEFAULT 0,
            active_claim_id TEXT DEFAULT '',
            claim_pid INTEGER DEFAULT 0
        )""",
        """CREATE TABLE IF NOT EXISTS delivery_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            claim_id TEXT NOT NULL,
            destination TEXT NOT NULL,
            execution_mode TEXT NOT NULL,
            outcome_status TEXT NOT NULL,
            error_type TEXT DEFAULT '',
            provider_msg_id TEXT DEFAULT '',
            detail TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS legacy_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_table TEXT NOT NULL,
            record_id INTEGER NOT NULL,
            raw_json TEXT NOT NULL,
            migrated_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS app_lifecycle (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            state TEXT NOT NULL,
            owner_pid INTEGER DEFAULT 0,
            lock_token TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )""",
    ]

    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in ddl_statements:
                conn.execute(stmt)

            applied = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
            if 1 not in applied:
                conn.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (1, 'initial_v2_schema', ?)", (now,))
            if 2 not in applied:
                _migrate_legacy_queue_jobs(conn, now)
                conn.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (2, 'reconcile_legacy_execution_modes', ?)", (now,))

            cols_q = {r["name"] for r in conn.execute("PRAGMA table_info(queue_jobs)").fetchall()}
            if "active_claim_id" not in cols_q:
                conn.execute("ALTER TABLE queue_jobs ADD COLUMN active_claim_id TEXT DEFAULT ''")

            cols_d = {r["name"] for r in conn.execute("PRAGMA table_info(drafts)").fetchall()}
            if "current_revision" not in cols_d or "mode" in cols_d:
                _migrate_legacy_drafts(conn, cols_d, now)

            cols_c = {r["name"] for r in conn.execute("PRAGMA table_info(connector_controls)").fetchall()}
            if "claim_pid" not in cols_c:
                conn.execute("ALTER TABLE connector_controls ADD COLUMN claim_pid INTEGER DEFAULT 0")

            cols_m = {r["name"] for r in conn.execute("PRAGMA table_info(media_assets)").fetchall()}
            if "width" not in cols_m:
                conn.execute("ALTER TABLE media_assets ADD COLUMN width INTEGER DEFAULT 0")
            if "height" not in cols_m:
                conn.execute("ALTER TABLE media_assets ADD COLUMN height INTEGER DEFAULT 0")
            if "image_bytes" not in cols_m:
                conn.execute("ALTER TABLE media_assets ADD COLUMN image_bytes BLOB DEFAULT X''")

            cols_r = {r["name"] for r in conn.execute("PRAGMA table_info(content_revisions)").fetchall()}
            if "ai_prompt" not in cols_r:
                conn.execute("ALTER TABLE content_revisions ADD COLUMN ai_prompt TEXT DEFAULT ''")
            if "ai_tone" not in cols_r:
                conn.execute("ALTER TABLE content_revisions ADD COLUMN ai_tone TEXT DEFAULT ''")
            if "revision_digest" not in cols_r:
                conn.execute("ALTER TABLE content_revisions ADD COLUMN revision_digest TEXT DEFAULT ''")

            cols_p = {r["name"] for r in conn.execute("PRAGMA table_info(destination_previews)").fetchall()}
            if "revision_digest" not in cols_p:
                conn.execute("ALTER TABLE destination_previews ADD COLUMN revision_digest TEXT DEFAULT ''")

            cols_s = {r["name"] for r in conn.execute("PRAGMA table_info(publication_snapshots)").fetchall()}
            if "revision_digest" not in cols_s:
                conn.execute("ALTER TABLE publication_snapshots ADD COLUMN revision_digest TEXT DEFAULT ''")

            if 3 not in applied:
                _repair_historical_audit_v3(conn, now)
                conn.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (3, 'repair_historical_audit_and_digests', ?)", (now,))

            for dest in ("telegram", "eitaa", "bale"):
                conn.execute(
                    "INSERT OR IGNORE INTO connector_controls (destination, stopped, stop_reason, in_flight, active_claim_id, claim_pid) VALUES (?, ?, ?, 0, '', 0)",
                    (dest, 1 if dest == "bale" else 0, "FROZEN" if dest == "bale" else ""),
                )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        if recover_on_boot:
            raise RuntimeError("recover_on_boot requires explicit recover_with_lock(db_path, lock_handle)")


def _migrate_legacy_drafts(conn: sqlite3.Connection, cols_d: set[str], now: str):
    ai_col = "ai_manual_text" if "ai_manual_text" in cols_d else "''"
    med_col = "media_path" if "media_path" in cols_d else "''"
    mode_col = "mode" if "mode" in cols_d else "'COPY'"

    conn.execute(
        """CREATE TABLE drafts_v2 (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            original_text TEXT NOT NULL,
            content_origin TEXT NOT NULL,
            content_rights TEXT NOT NULL,
            current_revision INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """INSERT INTO drafts_v2 (id, title, original_text, content_origin, content_rights, current_revision, created_at, updated_at)
           SELECT id, title, original_text, content_origin, content_rights, 1, created_at, updated_at FROM drafts"""
    )

    legacy_drafts = conn.execute("SELECT * FROM drafts").fetchall()
    for ld in legacy_drafts:
        raw_dict = dict(ld)
        raw_snap = json.dumps(raw_dict, ensure_ascii=False)
        existing_audit = conn.execute(
            "SELECT id FROM legacy_audit_log WHERE source_table='drafts' AND record_id=?",
            (ld["id"],),
        ).fetchone()
        if not existing_audit:
            conn.execute(
                "INSERT INTO legacy_audit_log (source_table, record_id, raw_json, migrated_at) VALUES ('drafts', ?, ?, ?)",
                (ld["id"], raw_snap, now),
            )
        lmode = (raw_dict.get("mode") if "mode" in raw_dict else "COPY") or "COPY"
        lai = (raw_dict.get("ai_manual_text") if "ai_manual_text" in raw_dict else "") or ""
        lmedia = (raw_dict.get("media_path") if "media_path" in raw_dict else "") or ""
        rev_digest = hashlib.sha256(
            json.dumps(
                {
                    "draft_id": ld["id"],
                    "revision": 1,
                    "original_text": ld["original_text"],
                    "ai_manual_text": lai,
                    "mode": lmode,
                    "rules": {},
                    "ai_prompt": "",
                    "ai_tone": "",
                    "origin": ld["content_origin"],
                    "rights": ld["content_rights"],
                    "media_asset_id": 0,
                    "media_digest": lmedia,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        conn.execute(
            """INSERT OR IGNORE INTO content_revisions
               (draft_id, revision, original_text, mode, ai_manual_text, media_asset_id, media_digest, rules_json, revision_digest, created_at)
               VALUES (?, 1, ?, ?, ?, 0, ?, '{}', ?, ?)""",
            (ld["id"], ld["original_text"], lmode, lai, lmedia, rev_digest, ld["created_at"]),
        )
    conn.execute("DROP TABLE drafts")
    conn.execute("ALTER TABLE drafts_v2 RENAME TO drafts")


def _migrate_legacy_queue_jobs(conn: sqlite3.Connection, now: str):
    cols_q = {r["name"] for r in conn.execute("PRAGMA table_info(queue_jobs)").fetchall()}
    raw_rows = conn.execute("SELECT * FROM queue_jobs").fetchall()
    for rr in raw_rows:
        raw_dict = dict(rr)
        raw_snap = json.dumps(raw_dict, ensure_ascii=False)
        existing_audit = conn.execute(
            "SELECT id FROM legacy_audit_log WHERE source_table='queue_jobs' AND record_id=?",
            (rr["id"],),
        ).fetchone()
        if not existing_audit:
            conn.execute(
                "INSERT INTO legacy_audit_log (source_table, record_id, raw_json, migrated_at) VALUES ('queue_jobs', ?, ?, ?)",
                (rr["id"], raw_snap, now),
            )

    if "snapshot_id" not in cols_q:
        conn.execute("ALTER TABLE queue_jobs ADD COLUMN snapshot_id INTEGER DEFAULT 0")
    if "media_digest" not in cols_q:
        conn.execute("ALTER TABLE queue_jobs ADD COLUMN media_digest TEXT DEFAULT ''")
    if "execution_mode" not in cols_q:
        conn.execute("ALTER TABLE queue_jobs ADD COLUMN execution_mode TEXT DEFAULT 'LEGACY_UNVERIFIED'")

    rows = conn.execute(
        "SELECT id, destination, status, execution_mode, provider_msg_id, snapshot_id FROM queue_jobs"
    ).fetchall()
    for r in rows:
        mid = str(r["provider_msg_id"] or "")
        dest = str(r["destination"] or "")
        st = str(r["status"] or "")
        snap_id = int(r["snapshot_id"] or 0)
        if st == "SENT_CONFIRMED" and ((dest == "telegram" and mid == "1164") or (dest == "eitaa" and mid == "186271777")):
            conn.execute("UPDATE queue_jobs SET execution_mode='HISTORICAL_LIVE_CONFIRMED' WHERE id=?", (r["id"],))
        elif mid.startswith("MOCK-"):
            conn.execute("UPDATE queue_jobs SET execution_mode='HISTORICAL_MOCK_CONFIRMED' WHERE id=?", (r["id"],))
        elif r["execution_mode"] in ("MOCK", "", None) or not snap_id:
            conn.execute("UPDATE queue_jobs SET execution_mode='LEGACY_UNVERIFIED' WHERE id=?", (r["id"],))

        if st in ("QUEUED", "SCHEDULED") and not snap_id:
            conn.execute(
                "UPDATE queue_jobs SET status='BLOCKED', error_detail='QUARANTINED_LEGACY_JOB' WHERE id=?",
                (r["id"],),
            )


def _repair_historical_audit_v3(conn: sqlite3.Connection, now: str):
    """Repair incomplete historical audit records from previous migrations without fabricating lost fields."""
    q_rows = conn.execute("SELECT * FROM queue_jobs WHERE snapshot_id=0 OR execution_mode LIKE 'HISTORICAL_%' OR execution_mode='LEGACY_UNVERIFIED'").fetchall()
    for qr in q_rows:
        existing_audit = conn.execute(
            "SELECT id FROM legacy_audit_log WHERE source_table='queue_jobs' AND record_id=?",
            (qr["id"],),
        ).fetchone()
        if not existing_audit:
            payload = dict(qr)
            payload["_audit_note"] = "Captured during v3 repair; pre-v3 unrecorded legacy fields marked irrecoverable"
            conn.execute(
                "INSERT INTO legacy_audit_log (source_table, record_id, raw_json, migrated_at) VALUES ('queue_jobs', ?, ?, ?)",
                (qr["id"], json.dumps(payload, ensure_ascii=False), now),
            )


def recover_with_lock(db_path: str, lock_handle):
    if not isinstance(lock_handle, ProcessLockHandle):
        raise RuntimeError("Verified OS-backed ProcessLockHandle is required for operational recovery")
    if not lock_handle.is_valid_for(db_path):
        raise RuntimeError("Invalid, closed, or unowned ProcessLockHandle for target database")
    if lock_handle.operational:
        raise RuntimeError("Recovery is unavailable once application is in OPERATIONAL state")
    abs_db = os.path.abspath(db_path)
    if abs_db in lock_handle.recovered_dbs:
        raise RuntimeError("Recovery already performed for this startup lifecycle")

    now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            affected_rows = conn.execute(
                "SELECT DISTINCT destination FROM queue_jobs WHERE status='SENDING' "
                "UNION "
                "SELECT destination FROM connector_controls WHERE in_flight=1"
            ).fetchall()
            affected_dests = [row["destination"] for row in affected_rows if row["destination"]]

            conn.execute(
                "UPDATE queue_jobs SET status='UNCERTAIN_DELIVERY', error_detail='Interrupted while SENDING', active_claim_id='' WHERE status='SENDING'"
            )
            for dest in affected_dests:
                conn.execute(
                    "UPDATE connector_controls SET stopped=1, stop_reason='INTERRUPTED_SENDING_HOLD', in_flight=0, active_claim_id='', claim_pid=0 WHERE destination=?",
                    (dest,),
                )
            conn.execute(
                """INSERT INTO app_lifecycle (id, state, owner_pid, lock_token, updated_at)
                   VALUES (1, 'RECOVERED_STARTUP', ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET state='RECOVERED_STARTUP', owner_pid=excluded.owner_pid, lock_token=excluded.lock_token, updated_at=excluded.updated_at""",
                (lock_handle.pid, lock_handle.token, now),
            )
            conn.execute("COMMIT")
            lock_handle.recovered_dbs.add(abs_db)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
