import json
import os
import secrets
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timezone

from config import DB_PATH

_LOCK_SECRET = object()
_owned_locks = {}
_test_databases = {}


def canonical_database_path(db_path: str) -> str:
    path = os.path.realpath(db_path, strict=os.path.ALLOW_MISSING)
    if os.name == "nt":
        import ctypes
        drive, _ = os.path.splitdrive(path)
        if len(drive) != 2 or ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") != 3:
            raise RuntimeError("Database must be on a local fixed drive")
    elif not os.path.isabs(path) or path.startswith("//"):
        raise RuntimeError("Database requires a local absolute path")
    else:
        # Use the deepest mount that contains the resolved path.
        mounts = []
        with open("/proc/self/mountinfo", encoding="utf-8") as entries:
            for entry in entries:
                left, right = entry.split(" - ", 1)
                mount = left.split()[4].replace(r"\040", " ").replace(r"\134", "\\")
                if path == mount or path.startswith(mount.rstrip("/") + "/"):
                    mounts.append((len(mount), right.split()[0]))
        if not mounts or max(mounts)[1] not in {
            "ext2", "ext3", "ext4", "xfs", "btrfs", "tmpfs", "overlay", "zfs"
        }:
            raise RuntimeError("Database requires a supported local Linux filesystem")
    return path


def file_identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise RuntimeError("Database and lock require regular, singly linked files with stable identities")
    return info.st_dev, info.st_ino


def lock_identity(path):
    return file_identity(os.lstat(path))


def owns_operational_database(conn, db_path):
    lifecycle = conn.execute("SELECT state, lock_token FROM app_lifecycle WHERE id=1").fetchone()
    try:
        path = canonical_database_path(db_path)
        if lifecycle is None:
            return _test_databases.get(path) == file_identity(os.stat(path))
        owner = _owned_locks.get(path + ".lock")
        return bool(lifecycle and lifecycle["state"] == "OPERATIONAL" and owner
                    and owner.operational and owner.token == lifecycle["lock_token"]
                    and owner.is_valid_for(db_path))
    except (OSError, RuntimeError):
        return False


def canonical_lock_path(db_path: str) -> str:
    return canonical_database_path(db_path) + ".lock"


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
        self.lock_path = lock_path
        self.db_path = db_path
        self.db_identity = None
        self._database_file = None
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
        try:
            path = canonical_database_path(db_path)
            return (
                path == self.db_path
                and _owned_locks.get(self.lock_path) is self
                and self.lock_path == path + ".lock"
                and file_identity(os.fstat(self._file.fileno())) == lock_identity(self.lock_path)
                and self.db_identity == file_identity(os.stat(path))
                and (self._database_file is None or
                     self.db_identity == file_identity(os.fstat(self._database_file.fileno())))
            )
        except (OSError, RuntimeError):
            return False

    def mark_operational(self):
        self.operational = True

    def close(self):
        if self._database_file is not None:
            self._database_file.close()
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
        if _owned_locks.get(self.lock_path) is self:
            del _owned_locks[self.lock_path]


def acquire_process_lock(lock_path: str, db_path: str | None = None) -> ProcessLockHandle:
    if db_path is None:
        raise RuntimeError("An explicit database path is required for ownership")
    db_path = canonical_database_path(db_path)
    abs_lock = db_path + ".lock"
    if os.path.normcase(os.path.abspath(lock_path)) != os.path.normcase(abs_lock):
        raise RuntimeError("Lock path must match the canonical database path")
    initial_identity = None
    if os.path.lexists(db_path):
        initial_identity = file_identity(os.stat(db_path))
    if os.path.lexists(abs_lock):
        lock_identity(abs_lock)
    f = open(abs_lock, "a+b")
    database_file = None
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if file_identity(os.fstat(f.fileno())) != lock_identity(abs_lock):
            raise RuntimeError("Lock file changed during acquisition")
        try:
            fd = os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        if os.path.normcase(canonical_database_path(db_path)) != os.path.normcase(db_path):
            raise RuntimeError("Database path changed during acquisition")
        db_path = canonical_database_path(db_path)
        identity = file_identity(os.stat(db_path))
        if initial_identity is not None and initial_identity != identity:
            raise RuntimeError("Database file was replaced during acquisition")
        if os.name != "nt":
            # Linux flock is independent of SQLite's POSIX record locks.
            database_file = open(db_path, "rb")
            fcntl.flock(database_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            if file_identity(os.fstat(database_file.fileno())) != identity:
                raise RuntimeError("Database file changed during acquisition")
        handle = ProcessLockHandle(f, db_path + ".lock", db_path=db_path, _capability=_LOCK_SECRET)
        handle.db_identity = identity
        handle._database_file = database_file
        _owned_locks[handle.lock_path] = handle
        return handle
    except Exception:
        if database_file is not None:
            database_file.close()
        f.close()
        raise


def initialize_test_database(db_path: str, recover_on_boot: bool = False):
    """Opt an unmanaged synthetic fixture into direct, in-process service tests."""
    path = canonical_database_path(db_path)
    if os.path.normcase(path) == os.path.normcase(os.path.realpath(DB_PATH)):
        raise RuntimeError("The configured operational database cannot be initialized as a test")
    init_and_migrate(path, recover_on_boot=recover_on_boot, _test_database=True)
    _test_databases[path] = file_identity(os.stat(path))


def init_and_migrate(db_path: str = DB_PATH, recover_on_boot: bool = False, *, lock_handle=None, _test_database=False):
    if recover_on_boot:
        raise RuntimeError("recover_on_boot requires explicit recover_with_lock(db_path, lock_handle)")
    if lock_handle is not None and not lock_handle.is_valid_for(db_path):
        raise RuntimeError("Valid database ownership is required before migration")
    if lock_handle is None and not _test_database:
        raise RuntimeError("Use bootstrap_application to migrate the operational database")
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

            if 4 not in applied:
                conn.execute("ALTER TABLE content_revisions ADD COLUMN legacy_unverified INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    """UPDATE content_revisions SET legacy_unverified=1
                       WHERE revision=1 AND (COALESCE(revision_digest, '')=''
                       OR EXISTS (SELECT 1 FROM legacy_audit_log
                                  WHERE source_table='drafts' AND record_id=content_revisions.draft_id))"""
                )
                conn.execute("INSERT INTO schema_migrations VALUES (4, 'quarantine_legacy_revisions', ?)", (now,))

            for dest in ("telegram", "eitaa", "bale"):
                conn.execute(
                    "INSERT OR IGNORE INTO connector_controls (destination, stopped, stop_reason, in_flight, active_claim_id, claim_pid) VALUES (?, ?, ?, 0, '', 0)",
                    (dest, 1 if dest == "bale" else 0, "FROZEN" if dest == "bale" else ""),
                )
            lifecycle = conn.execute("SELECT id FROM app_lifecycle WHERE id=1").fetchone()
            if lock_handle is None and lifecycle:
                raise RuntimeError("Use bootstrap_application to migrate an operational database")
            if lock_handle is not None:
                conn.execute(
                    """INSERT INTO app_lifecycle (id, state, owner_pid, lock_token, updated_at)
                       VALUES (1, 'STARTING', ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET state='STARTING', owner_pid=excluded.owner_pid,
                           lock_token=excluded.lock_token, updated_at=excluded.updated_at""",
                    (lock_handle.pid, lock_handle.token, now),
                )
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

def _migrate_legacy_drafts(conn: sqlite3.Connection, cols_d: set[str], now: str):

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
        conn.execute(
            """INSERT OR IGNORE INTO content_revisions
               (draft_id, revision, original_text, mode, ai_manual_text, media_asset_id, media_digest, rules_json, revision_digest, created_at)
               VALUES (?, 1, ?, ?, ?, 0, ?, '{}', ?, ?)""",
            (ld["id"], ld["original_text"], lmode, lai, lmedia, "", ld["created_at"]),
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
    abs_db = canonical_database_path(db_path)
    if abs_db in lock_handle.recovered_dbs:
        raise RuntimeError("Recovery already performed for this startup lifecycle")

    now = datetime.now(timezone.utc).isoformat()
    with get_db(abs_db) as conn:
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
