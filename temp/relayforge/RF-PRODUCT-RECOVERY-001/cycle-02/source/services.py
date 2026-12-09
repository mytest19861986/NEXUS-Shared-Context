import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import struct
import zlib
from datetime import datetime, timezone

from config import (
    ALLOWED_ADAPTER_OUTCOMES,
    ALLOWED_DESTINATIONS,
    ALLOWED_EXECUTION_MODES,
    ALLOWED_MODES,
    ALLOWED_ORIGIN_RIGHTS,
    DB_PATH,
    MAX_MEDIA_BYTES,
    MAX_RULES_JSON_BYTES,
    MAX_TEXT_LENGTH,
    MAX_TITLE_LENGTH,
    MEDIA_DIR,
    SERVER_EXECUTION_MODE,
    TERMINAL_JOB_STATUSES,
)
from migrations import get_db, owns_operational_database

POLICY_VERSION = "RF-POL-2.0"
KNOWN_ERROR_TYPES = {
    "AUTH_ERROR",
    "PERMISSION_ERROR",
    "RATE_LIMIT",
    "PROVIDER_ERROR",
    "FROZEN",
    "MODE_DISABLED",
    "TRANSPORT_AMBIGUOUS",
    "MALFORMED_RESULT",
    "CONTRACT_VIOLATION",
}


def is_valid_int_id(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val > 0


def validate_origin_and_rights(origin: object, rights: object) -> tuple[bool, str]:
    if not isinstance(origin, str) or origin not in ALLOWED_ORIGIN_RIGHTS:
        return False, "Default-deny: invalid content_origin"
    if not isinstance(rights, str) or rights not in ALLOWED_ORIGIN_RIGHTS[origin]:
        return False, f"Default-deny: content_rights '{rights}' incompatible with origin '{origin}'"
    return True, ""


def permits_manual_ai(origin, rights):
    return (origin, rights) in {("CEO_ORIGINAL", "CEO_OWNED"), ("LICENSED_PARTNER", "LICENSED")}


def validate_rules_schema(rules: object) -> tuple[bool, str]:
    if rules is None:
        return True, ""
    if not isinstance(rules, dict):
        return False, "rules must be an object"
    if len(rules) > 2:
        return False, "Too many destination rule keys"
    for key, val in rules.items():
        if key not in ("telegram", "eitaa"):
            return False, f"Unsupported rules key: {key}"
        if not isinstance(val, dict):
            return False, f"rules.{key} must be an object"
        if len(val) > 6:
            return False, f"Too many rule fields in rules.{key}"
        for sk, sv in val.items():
            if sk in ("prefix", "suffix", "signature"):
                if not isinstance(sv, str) or len(sv) > 1000:
                    return False, f"rules.{key}.{sk} must be string (<= 1000 chars)"
            elif sk == "removals":
                if not isinstance(sv, list) or len(sv) > 50 or not all(isinstance(x, str) and len(x) <= 500 for x in sv):
                    return False, f"rules.{key}.removals must be list of strings (<= 50 items)"
            elif sk == "replacements":
                if (
                    not isinstance(sv, list)
                    or len(sv) > 50
                    or not all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) and len(y) <= 500 for y in x) for x in sv)
                ):
                    return False, f"rules.{key}.replacements must be list of [str, str] (<= 50 items)"
                if any(len(x[0]) == 0 for x in sv):
                    return False, "Replacement search string must be non-empty"
            else:
                return False, f"Unsupported nested rules key: {sk}"
    canonical_len = len(json.dumps(rules, ensure_ascii=False).encode("utf-8"))
    if canonical_len > MAX_RULES_JSON_BYTES:
        return False, "Rules payload exceeds maximum allowed size"
    return True, ""


def apply_rules(text: str, rules: dict, destination: str) -> str:
    cleaned = re.sub(r"[ \t]+", " ", text).strip()
    dest_rules = rules.get(destination, rules) if isinstance(rules, dict) else {}
    if not isinstance(dest_rules, dict):
        dest_rules = {}
    for rep in dest_rules.get("replacements", []):
        if isinstance(rep, list) and len(rep) == 2:
            src = str(rep[0])
            if len(src) == 0:
                raise ValueError("Replacement search string must be non-empty")
            cleaned = cleaned.replace(src, str(rep[1]))
            if len(cleaned) > MAX_TEXT_LENGTH * 2:
                raise ValueError("Processed output exceeds maximum allowed length")
    for rem in dest_rules.get("removals", []):
        if rem:
            cleaned = cleaned.replace(str(rem), "")
    prefix = str(dest_rules.get("prefix", "")).strip()
    suffix = str(dest_rules.get("suffix", "")).strip()
    signature = str(dest_rules.get("signature", "\n\n@elm_asma"))
    parts = [p for p in [prefix, cleaned, suffix] if p]
    out = "\n".join(parts)
    if signature and signature.strip() not in out:
        out = f"{out}{signature}"
    if len(out) > MAX_TEXT_LENGTH:
        raise ValueError("Processed output exceeds maximum allowed length")
    return out


def compute_revision_digest(
    draft_id: int,
    revision: int,
    original_text: str,
    ai_manual_text: str,
    mode: str,
    rules_json: str,
    ai_prompt: str,
    ai_tone: str,
    origin: str,
    rights: str,
    media_asset_id: int,
    media_digest: str,
) -> str:
    try:
        rules_obj = json.loads(rules_json or "{}")
    except Exception:
        rules_obj = {}
    canonical = json.dumps(
        {
            "draft_id": draft_id,
            "revision": revision,
            "original_text": original_text,
            "ai_manual_text": ai_manual_text,
            "mode": mode,
            "rules": rules_obj,
            "ai_prompt": ai_prompt,
            "ai_tone": ai_tone,
            "origin": origin,
            "rights": rights,
            "media_asset_id": media_asset_id,
            "media_digest": media_digest,
        },
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def compute_preview_digest(
    draft_id: int,
    revision: int,
    destination: str,
    mode: str,
    final_text: str,
    media_digest: str,
    origin: str,
    rights: str,
    revision_digest: str = "",
) -> str:
    canonical = json.dumps(
        {
            "draft_id": draft_id,
            "revision": revision,
            "destination": destination,
            "mode": mode,
            "final_text": final_text,
            "media_digest": media_digest,
            "origin": origin,
            "rights": rights,
            "revision_digest": revision_digest,
        },
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def compute_snapshot_digest(
    draft_id: int,
    revision: int,
    approval_id: int,
    destination: str,
    mode: str,
    final_text: str,
    media_digest: str,
    origin: str,
    rights: str,
    policy_version: str,
    revision_digest: str = "",
) -> str:
    canonical = json.dumps(
        {
            "draft_id": draft_id,
            "revision": revision,
            "approval_id": approval_id,
            "destination": destination,
            "mode": mode,
            "final_text": final_text,
            "media_digest": media_digest,
            "origin": origin,
            "rights": rights,
            "policy_version": policy_version,
            "revision_digest": revision_digest,
        },
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def normalize_utc_timestamp(ts: str) -> str:
    if not isinstance(ts, str):
        raise ValueError("Timestamp must be string")
    ts = ts.strip()
    if not ts:
        return ""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        raise ValueError("Timezone offset or Z required")
    return dt.astimezone(timezone.utc).isoformat()


def _parse_image_dimensions(raw: bytes) -> tuple[bool, str, int, int]:
    """Validate narrow supported PNG subset (8-bit RGB/RGBA, non-interlaced, contiguous IDAT, valid PLTE if present)."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        pos = 8
        w = h = bit_depth = color_type = interlace = 0
        idat_chunks = []
        seen_ihdr = seen_iend = seen_idat = idat_ended = seen_plte = False
        while pos + 12 <= len(raw):
            clen = struct.unpack(">I", raw[pos : pos + 4])[0]
            ctype = raw[pos + 4 : pos + 8]
            cdata = raw[pos + 8 : pos + 8 + clen]
            if pos + 12 + clen > len(raw):
                return False, "", 0, 0
            ccrc = struct.unpack(">I", raw[pos + 8 + clen : pos + 12 + clen])[0]
            if (binascii.crc32(ctype + cdata) & 0xFFFFFFFF) != ccrc:
                return False, "", 0, 0
            if ctype == b"IHDR":
                if seen_ihdr or pos != 8 or len(cdata) != 13:
                    return False, "", 0, 0
                w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", cdata)
                if bit_depth != 8 or color_type not in (2, 6) or comp != 0 or filt != 0 or interlace != 0:
                    return False, "", 0, 0
                seen_ihdr = True
            elif ctype == b"PLTE":
                if not seen_ihdr or seen_plte or seen_idat or clen == 0 or clen > 768 or (clen % 3) != 0:
                    return False, "", 0, 0
                seen_plte = True
            elif ctype == b"IDAT":
                if not seen_ihdr or idat_ended:
                    return False, "", 0, 0
                seen_idat = True
                idat_chunks.append(cdata)
            elif ctype == b"IEND":
                if not seen_ihdr or clen != 0 or (pos + 12 + clen) != len(raw):
                    return False, "", 0, 0
                if seen_idat:
                    idat_ended = True
                seen_iend = True
                break
            else:
                if seen_idat:
                    idat_ended = True
                if (ctype[0] & 0x20) == 0:
                    return False, "", 0, 0
            pos += 12 + clen
        if seen_ihdr and seen_iend and idat_chunks and 0 < w <= 4096 and 0 < h <= 4096:
            bpp = 3 if color_type == 2 else 4
            expected_len = h * (1 + w * bpp)
            if expected_len > 16 * 1024 * 1024:
                return False, "", 0, 0
            try:
                dobj = zlib.decompressobj()
                decompressed = dobj.decompress(b"".join(idat_chunks), expected_len + 1)
                if not dobj.eof or dobj.unused_data or len(decompressed) != expected_len:
                    return False, "", 0, 0
                row_stride = 1 + w * bpp
                for row_idx in range(h):
                    if decompressed[row_idx * row_stride] not in (0, 1, 2, 3, 4):
                        return False, "", 0, 0
                return True, "image/png", w, h
            except Exception:
                return False, "", 0, 0
        return False, "", 0, 0
    return False, "", 0, 0


def save_media_asset(db_path: str, filename: str, content_b64: str, media_dir: str = MEDIA_DIR) -> tuple[bool, dict]:
    if not isinstance(filename, str) or not isinstance(content_b64, str):
        return False, {"error": "filename and content_b64 must be strings"}
    try:
        raw = base64.b64decode(content_b64, validate=True)
    except Exception:
        return False, {"error": "Invalid base64 media payload"}
    if not raw or len(raw) > MAX_MEDIA_BYTES:
        return False, {"error": "Media size must be between 1 byte and 2 MiB"}
    ok_img, mime, w, h = _parse_image_dimensions(raw)
    if not ok_img:
        return False, {"error": "Invalid or unsupported PNG image structure"}

    digest = hashlib.sha256(raw).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        row = conn.execute("SELECT id, sha256, width, height FROM media_assets WHERE sha256=?", (digest,)).fetchone()
        if row:
            conn.execute("UPDATE media_assets SET image_bytes=? WHERE id=? AND (image_bytes IS NULL OR length(image_bytes)=0)", (raw, row["id"]))
            return True, {"media_asset_id": row["id"], "media_digest": row["sha256"], "mime_type": mime, "width": row["width"], "height": row["height"]}
        cur = conn.execute(
            "INSERT INTO media_assets (filename, mime_type, byte_size, width, height, sha256, image_bytes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (os.path.basename(filename)[:80] or f"{digest}.png", mime, len(raw), w, h, digest, raw, now),
        )
        return True, {"media_asset_id": cur.lastrowid, "media_digest": digest, "mime_type": mime, "width": w, "height": h}


def create_or_edit_draft(
    db_path: str,
    title: str,
    original_text: str,
    content_origin: str,
    content_rights: str,
    mode: str,
    ai_manual_text: str = "",
    media_asset_id: int = 0,
    rules: dict | None = None,
    draft_id: int | None = None,
    expected_revision: int | None = None,
    ai_tone: str = "",
    ai_prompt: str = "",
) -> tuple[bool, dict]:
    for fname, fval in (
        ("title", title),
        ("original_text", original_text),
        ("content_origin", content_origin),
        ("content_rights", content_rights),
        ("mode", mode),
        ("ai_manual_text", ai_manual_text),
        ("ai_tone", ai_tone),
        ("ai_prompt", ai_prompt),
    ):
        if not isinstance(fval, str):
            return False, {"code": 400, "error": f"{fname} must be a string"}

    if len(title) > MAX_TITLE_LENGTH:
        return False, {"code": 400, "error": "title exceeds maximum length"}
    if len(original_text) > MAX_TEXT_LENGTH or len(ai_manual_text) > MAX_TEXT_LENGTH:
        return False, {"code": 400, "error": "Text exceeds maximum length"}
    if len(ai_tone) > 1000 or len(ai_prompt) > MAX_TEXT_LENGTH:
        return False, {"code": 400, "error": "AI instructions exceed maximum length"}
    if isinstance(media_asset_id, bool) or not isinstance(media_asset_id, int) or media_asset_id < 0:
        return False, {"code": 400, "error": "media_asset_id must be a non-negative integer"}
    if draft_id is not None and not is_valid_int_id(draft_id):
        return False, {"code": 400, "error": "draft_id must be a positive integer"}
    if expected_revision is not None and not is_valid_int_id(expected_revision):
        return False, {"code": 400, "error": "expected_revision must be a positive integer"}

    ok_or, err_or = validate_origin_and_rights(content_origin, content_rights)
    if not ok_or:
        return False, {"code": 400, "error": err_or}
    if mode not in ALLOWED_MODES:
        return False, {"code": 400, "error": "Invalid processing mode"}
    ok_r, err_r = validate_rules_schema(rules)
    if not ok_r:
        return False, {"code": 400, "error": err_r}
    if not permits_manual_ai(content_origin, content_rights) and (
        mode in ("AI_REWRITE", "HYBRID") or ai_manual_text or ai_tone or ai_prompt
    ):
        return False, {"code": 400, "error": "HOLD_PENDING_COMPLIANCE: manual AI is prohibited for this origin and rights"}
    if not original_text.strip():
        return False, {"code": 400, "error": "original_text required"}
    if mode in ("AI_REWRITE", "HYBRID") and not ai_manual_text.strip():
        return False, {"code": 400, "error": "ai_manual_text required for AI_REWRITE/HYBRID"}

    media_digest = ""
    now = datetime.now(timezone.utc).isoformat()
    rules_str = json.dumps(rules or {}, sort_keys=True, ensure_ascii=False)
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if media_asset_id:
            ma = conn.execute("SELECT sha256, image_bytes FROM media_assets WHERE id=?", (media_asset_id,)).fetchone()
            if not ma or not isinstance(ma["image_bytes"], bytes) or (
                hashlib.sha256(ma["image_bytes"]).hexdigest() != ma["sha256"]
                or not _parse_image_dimensions(ma["image_bytes"])[0]
            ):
                conn.execute("ROLLBACK")
                return False, {"code": 400, "error": "Invalid or missing media asset"}
            media_digest = ma["sha256"]

        if draft_id is None:
            cur = conn.execute(
                """INSERT INTO drafts (title, original_text, content_origin, content_rights, current_revision, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 1, ?, ?)""",
                (title.strip() or "بدون عنوان", original_text, content_origin, content_rights, now, now),
            )
            did = cur.lastrowid
            rev = 1
        else:
            row = conn.execute(
                """SELECT d.current_revision, r.legacy_unverified FROM drafts d
                   LEFT JOIN content_revisions r ON r.draft_id=d.id AND r.revision=d.current_revision
                   WHERE d.id=?""",
                (draft_id,),
            ).fetchone()
            if not row:
                conn.execute("ROLLBACK")
                return False, {"code": 404, "error": "Draft not found"}
            if row["legacy_unverified"] and expected_revision is None:
                conn.execute("ROLLBACK")
                return False, {"code": 409, "error": "Expected revision required to repair a legacy draft"}
            if expected_revision is not None and row["current_revision"] != expected_revision:
                conn.execute("ROLLBACK")
                return False, {"code": 409, "error": f"Revision conflict: expected {expected_revision}, current is {row['current_revision']}"}
            did = draft_id
            rev = row["current_revision"] + 1
            conn.execute(
                """UPDATE drafts SET title=?, original_text=?, content_origin=?, content_rights=?, current_revision=?, updated_at=?
                   WHERE id=?""",
                (title.strip() or "بدون عنوان", original_text, content_origin, content_rights, rev, now, did),
            )
            conn.execute(
                "UPDATE approvals SET revoked=1 WHERE preview_id IN (SELECT id FROM destination_previews WHERE draft_id=?)",
                (did,),
            )
            conn.execute(
                "UPDATE queue_jobs SET status='BLOCKED', error_detail='SUPERSEDED_BY_NEW_REVISION' WHERE draft_id=? AND status IN ('QUEUED', 'SCHEDULED')",
                (did,),
            )

        rev_digest = compute_revision_digest(
            did, rev, original_text, ai_manual_text, mode, rules_str,
            ai_prompt, ai_tone, content_origin, content_rights, media_asset_id, media_digest
        )
        conn.execute(
            """INSERT INTO content_revisions (draft_id, revision, original_text, mode, ai_manual_text,
               media_asset_id, media_digest, rules_json, ai_prompt, ai_tone, revision_digest, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (did, rev, original_text, mode, ai_manual_text, media_asset_id, media_digest, rules_str, ai_prompt, ai_tone, rev_digest, now),
        )
        conn.execute("COMMIT")
    return True, {"draft_id": did, "revision": rev, "media_digest": media_digest, "revision_digest": rev_digest}


def compute_destination_text(rev: object, destination: str) -> str:
    mode = rev["mode"]
    if mode not in ALLOWED_MODES:
        raise ValueError(f"Unsupported processing mode: {mode}")
    rules = json.loads(rev["rules_json"] or "{}")
    ok_r, err_r = validate_rules_schema(rules)
    if not ok_r:
        raise ValueError(err_r)
    if mode == "COPY":
        return rev["original_text"]
    if mode == "RULES":
        return apply_rules(rev["original_text"], rules, destination)
    if mode == "AI_REWRITE":
        return rev["ai_manual_text"]
    return apply_rules(rev["ai_manual_text"], rules, destination)


def _authoritative_revision_digest(draft: object, rev: object) -> str:
    keys = rev.keys() if hasattr(rev, "keys") else ()
    return compute_revision_digest(
        draft["id"],
        rev["revision"],
        rev["original_text"],
        rev["ai_manual_text"] or "",
        rev["mode"],
        rev["rules_json"] or "{}",
        rev["ai_prompt"] if "ai_prompt" in keys else "",
        rev["ai_tone"] if "ai_tone" in keys else "",
        draft["content_origin"],
        draft["content_rights"],
        int(rev["media_asset_id"] or 0),
        rev["media_digest"] or "",
    )


def validate_authoritative_draft_revision(
    conn,
    draft_id: int,
    expected_revision: int,
    destination: str,
    expected_revision_digest: str = "",
) -> tuple[bool, dict]:
    if destination not in ALLOWED_DESTINATIONS:
        return False, {"code": 400, "status": "BLOCKED", "error": "Invalid destination"}
    if destination == "bale":
        return False, {"code": 400, "status": "BLOCKED", "error": "BALE_PUBLISHING_FROZEN"}

    d = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    if not d:
        return False, {"code": 404, "status": "BLOCKED", "error": "Draft not found"}
    if d["current_revision"] != expected_revision:
        return False, {"code": 409, "status": "BLOCKED", "error": "SUPERSEDED_BY_NEW_REVISION"}

    ok_or, err_or = validate_origin_and_rights(d["content_origin"], d["content_rights"])
    if not ok_or:
        return False, {"code": 400, "status": "BLOCKED", "error": err_or}

    rev = conn.execute(
        "SELECT * FROM content_revisions WHERE draft_id=? AND revision=?",
        (draft_id, expected_revision),
    ).fetchone()
    if not rev:
        return False, {"code": 404, "status": "BLOCKED", "error": "Revision not found"}
    if rev["legacy_unverified"]:
        return False, {"code": 409, "status": "BLOCKED", "error": "LEGACY_UNVERIFIED_REVISION"}
    if not permits_manual_ai(d["content_origin"], d["content_rights"]) and (
        rev["mode"] in ("AI_REWRITE", "HYBRID") or rev["ai_manual_text"] or rev["ai_tone"] or rev["ai_prompt"]
    ):
        return False, {"code": 400, "status": "BLOCKED", "error": "HOLD_PENDING_COMPLIANCE: manual AI is prohibited"}
    if rev["mode"] not in ALLOWED_MODES:
        return False, {"code": 400, "status": "BLOCKED", "error": "Invalid processing mode"}
    try:
        rules_obj = json.loads(rev["rules_json"] or "{}")
    except Exception:
        return False, {"code": 400, "status": "BLOCKED", "error": "Malformed rules_json"}
    ok_r, err_r = validate_rules_schema(rules_obj)
    if not ok_r:
        return False, {"code": 400, "status": "BLOCKED", "error": err_r}

    if d["content_origin"] == "TELEGRAM_DERIVED":
        if rev["mode"] in ("AI_REWRITE", "HYBRID") or destination != "telegram":
            return False, {"code": 400, "status": "BLOCKED", "error": "HOLD_PENDING_COMPLIANCE: cross-platform relay or AI blocked for TELEGRAM_DERIVED"}

    actual_rev_digest = _authoritative_revision_digest(d, rev)
    stored_rev_digest = rev["revision_digest"] if "revision_digest" in rev.keys() else ""
    if not stored_rev_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "LEGACY_UNVERIFIED_REVISION"}
    if stored_rev_digest != actual_rev_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "REVISION_MISMATCH"}
    if expected_revision_digest and expected_revision_digest != actual_rev_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "REVISION_MISMATCH"}

    return True, {"draft": d, "rev": rev, "revision_digest": actual_rev_digest}


def validate_preview_and_approval_chain(
    conn,
    preview_id: int,
    preview_digest: str = "",
    approval_id: int | None = None,
    require_approval_for_mode: bool = True,
) -> tuple[bool, dict]:
    p = conn.execute("SELECT * FROM destination_previews WHERE id=?", (preview_id,)).fetchone()
    if not p:
        return False, {"code": 404, "status": "BLOCKED", "error": "Preview not found"}
    if p["mode"] not in ALLOWED_MODES:
        return False, {"code": 400, "status": "BLOCKED", "error": "Invalid processing mode"}
    if preview_digest and p["preview_digest"] != preview_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "Preview digest mismatch"}

    p_rev_digest = p["revision_digest"] if "revision_digest" in p.keys() else ""
    ok_dr, dr_res = validate_authoritative_draft_revision(
        conn, p["draft_id"], p["revision"], p["destination"], expected_revision_digest=p_rev_digest
    )
    if not ok_dr:
        return False, dr_res
    if not p_rev_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "LEGACY_UNVERIFIED_REVISION"}

    d = dr_res["draft"]
    rev = dr_res["rev"]
    rev_digest = dr_res["revision_digest"]
    try:
        recomputed_text = compute_destination_text(rev, p["destination"])
    except ValueError as exc:
        return False, {"code": 400, "status": "BLOCKED", "error": str(exc)}
    if (
        rev["mode"] != p["mode"]
        or rev["media_digest"] != p["media_digest"]
        or d["content_origin"] != p["content_origin"]
        or d["content_rights"] != p["content_rights"]
        or recomputed_text != p["final_text"]
    ):
        return False, {"code": 409, "status": "BLOCKED", "error": "REVISION_MISMATCH"}

    expected_p_digest = compute_preview_digest(
        p["draft_id"], p["revision"], p["destination"], p["mode"], p["final_text"],
        p["media_digest"], p["content_origin"], p["content_rights"], p_rev_digest
    )
    if p["preview_digest"] != expected_p_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "Preview integrity mismatch"}

    aid = 0
    if p["mode"] in ("AI_REWRITE", "HYBRID") or (approval_id is not None and approval_id > 0):
        if require_approval_for_mode and not approval_id:
            return False, {"code": 400, "status": "APPROVAL_REQUIRED", "error": "Human approval required"}
        if approval_id:
            appr = conn.execute(
                "SELECT * FROM approvals WHERE id=? AND preview_id=? AND preview_digest=?",
                (approval_id, p["id"], p["preview_digest"]),
            ).fetchone()
            if not appr or appr["revoked"]:
                return False, {"code": 400, "status": "APPROVAL_REQUIRED", "error": "Approval revoked or invalid"}
            aid = appr["id"]

    return True, {"preview": p, "draft": d, "rev": rev, "revision_digest": rev_digest, "approval_id": aid}


def validate_job_authorization(
    conn,
    job: object,
    server_exec_mode: str = SERVER_EXECUTION_MODE,
) -> tuple[bool, dict]:
    if server_exec_mode not in ("MOCK", "DRY_RUN") or job["execution_mode"] not in ("MOCK", "DRY_RUN") or job["execution_mode"] != server_exec_mode:
        return False, {"code": 403, "status": "BLOCKED", "error": "EXECUTION_MODE_MISMATCH_OR_DISABLED"}
    if job["mode"] not in ALLOWED_MODES:
        return False, {"code": 400, "status": "BLOCKED", "error": "Invalid processing mode"}
    if not job["snapshot_id"]:
        return False, {"code": 409, "status": "BLOCKED", "error": "QUARANTINED_LEGACY_JOB"}

    snap = conn.execute("SELECT * FROM publication_snapshots WHERE id=?", (job["snapshot_id"],)).fetchone()
    if not snap:
        return False, {"code": 409, "status": "BLOCKED", "error": "Snapshot missing"}
    if snap["mode"] not in ALLOWED_MODES:
        return False, {"code": 400, "status": "BLOCKED", "error": "Invalid processing mode"}

    if (
        job["destination"] != snap["destination"]
        or job["mode"] != snap["mode"]
        or job["media_digest"] != snap["media_digest"]
        or job["draft_id"] != snap["draft_id"]
        or job["final_text"] != snap["final_text"]
    ):
        return False, {"code": 409, "status": "BLOCKED", "error": "JOB_SNAPSHOT_MISMATCH"}

    s_rev_digest = snap["revision_digest"] if "revision_digest" in snap.keys() else ""
    if not s_rev_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "LEGACY_UNVERIFIED_REVISION"}
    expected_s_digest = compute_snapshot_digest(
        snap["draft_id"], snap["revision"], snap["approval_id"], snap["destination"],
        snap["mode"], snap["final_text"], snap["media_digest"], snap["content_origin"],
        snap["content_rights"], snap["policy_version"], s_rev_digest
    )
    if snap["snapshot_digest"] != expected_s_digest:
        return False, {"code": 409, "status": "BLOCKED", "error": "Snapshot integrity failed"}
    if snap["policy_version"] != POLICY_VERSION:
        return False, {"code": 409, "status": "BLOCKED", "error": "POLICY_VERSION_MISMATCH"}

    ok_dr, dr_res = validate_authoritative_draft_revision(
        conn, snap["draft_id"], snap["revision"], snap["destination"], expected_revision_digest=s_rev_digest
    )
    if not ok_dr:
        return False, dr_res

    d = dr_res["draft"]
    rev = dr_res["rev"]
    if d["content_origin"] != snap["content_origin"] or d["content_rights"] != snap["content_rights"]:
        return False, {"code": 409, "status": "BLOCKED", "error": "PROVENANCE_OR_RIGHTS_CHANGED"}
    try:
        recomputed_text = compute_destination_text(rev, snap["destination"])
    except ValueError as exc:
        return False, {"code": 400, "status": "BLOCKED", "error": str(exc)}
    if rev["mode"] != snap["mode"] or rev["media_digest"] != snap["media_digest"] or recomputed_text != snap["final_text"]:
        return False, {"code": 409, "status": "BLOCKED", "error": "REVISION_MISMATCH"}

    if snap["mode"] in ("AI_REWRITE", "HYBRID") or snap["approval_id"] > 0:
        appr = conn.execute("SELECT preview_id, preview_digest, revoked FROM approvals WHERE id=?", (snap["approval_id"],)).fetchone()
        if not appr or appr["revoked"]:
            return False, {"code": 409, "status": "APPROVAL_REQUIRED", "error": "Approval revoked"}
        ok_pa, pa_res = validate_preview_and_approval_chain(
            conn, appr["preview_id"], preview_digest=appr["preview_digest"], approval_id=snap["approval_id"], require_approval_for_mode=True
        )
        if not ok_pa:
            return False, {"code": 409, "status": "BLOCKED", "error": "APPROVAL_PREVIEW_MISMATCH"}
        prev = pa_res["preview"]
        if (
            prev["destination"] != snap["destination"]
            or prev["draft_id"] != snap["draft_id"]
            or prev["revision"] != snap["revision"]
            or prev["final_text"] != snap["final_text"]
            or prev["media_digest"] != snap["media_digest"]
            or prev["content_origin"] != snap["content_origin"]
            or prev["content_rights"] != snap["content_rights"]
        ):
            return False, {"code": 409, "status": "BLOCKED", "error": "APPROVAL_PREVIEW_MISMATCH"}

    return True, {"snap": snap, "draft": d, "rev": rev}


def create_preview(db_path: str, draft_id: int, destination: str) -> tuple[bool, dict]:
    if not is_valid_int_id(draft_id):
        return False, {"code": 400, "error": "Valid integer draft_id required"}
    if not isinstance(destination, str):
        return False, {"code": 400, "error": "destination must be string"}
    now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        d = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not d:
            return False, {"code": 404, "error": "Draft not found"}
        ok_dr, dr_res = validate_authoritative_draft_revision(conn, draft_id, d["current_revision"], destination)
        if not ok_dr:
            return False, {"code": dr_res["code"], "error": dr_res["error"]}

        rev = dr_res["rev"]
        rev_digest = dr_res["revision_digest"]
        try:
            final_text = compute_destination_text(rev, destination)
        except ValueError as exc:
            return False, {"code": 400, "error": str(exc)}
        digest = compute_preview_digest(
            d["id"], rev["revision"], destination, rev["mode"], final_text,
            rev["media_digest"], d["content_origin"], d["content_rights"], rev_digest
        )
        cur = conn.execute(
            """INSERT INTO destination_previews (draft_id, revision, destination, mode, final_text,
               media_digest, content_origin, content_rights, revision_digest, preview_digest, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (d["id"], rev["revision"], destination, rev["mode"], final_text, rev["media_digest"],
             d["content_origin"], d["content_rights"], rev_digest, digest, now),
        )
        return True, {
            "preview_id": cur.lastrowid,
            "draft_id": d["id"],
            "revision": rev["revision"],
            "destination": destination,
            "mode": rev["mode"],
            "final_text": final_text,
            "media_digest": rev["media_digest"],
            "revision_digest": rev_digest,
            "preview_digest": digest,
        }


def approve_preview(db_path: str, preview_id: int, preview_digest: str) -> tuple[bool, dict]:
    if not is_valid_int_id(preview_id) or not isinstance(preview_digest, str) or not preview_digest:
        return False, {"code": 400, "error": "Valid preview_id and preview_digest are required"}
    now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        ok_pa, pa_res = validate_preview_and_approval_chain(
            conn, preview_id, preview_digest=preview_digest, approval_id=None, require_approval_for_mode=False
        )
        if not ok_pa:
            return False, {"code": pa_res["code"], "error": pa_res["error"]}
        p = pa_res["preview"]
        cur = conn.execute(
            "INSERT INTO approvals (preview_id, preview_digest, revoked, approved_at) VALUES (?, ?, 0, ?)",
            (p["id"], p["preview_digest"], now),
        )
        return True, {"approval_id": cur.lastrowid, "preview_id": p["id"], "preview_digest": p["preview_digest"]}


def revoke_approval(db_path: str, approval_id: int) -> bool:
    if not is_valid_int_id(approval_id):
        return False
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute("UPDATE approvals SET revoked=1 WHERE id=?", (approval_id,))
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            return False
        # Dispatch-claim cutoff: SENDING jobs are already claimed and handled by delivery/recovery;
        # pending QUEUED/SCHEDULED jobs are atomically invalidated.
        conn.execute(
            """UPDATE queue_jobs SET status='APPROVAL_REQUIRED', error_detail='Approval revoked'
               WHERE status IN ('QUEUED', 'SCHEDULED')
               AND snapshot_id IN (SELECT id FROM publication_snapshots WHERE approval_id=?)""",
            (approval_id,),
        )
        conn.execute("COMMIT")
        return True


def cancel_job(db_path: str, job_id: int) -> tuple[bool, str]:
    if not is_valid_int_id(job_id):
        return False, "Valid job_id required"
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE queue_jobs SET status='BLOCKED', error_detail='CANCELED_BY_OWNER' WHERE id=? AND status IN ('QUEUED', 'SCHEDULED')",
            (job_id,),
        )
        conn.execute("COMMIT")
        if cur.rowcount == 1:
            return True, "BLOCKED"
        return False, "Cannot cancel job (already claimed or terminal)"


def reschedule_job(db_path: str, job_id: int, scheduled_at: str) -> tuple[bool, dict]:
    if not is_valid_int_id(job_id):
        return False, {"code": 400, "error": "Valid job_id required"}
    try:
        sched_utc = normalize_utc_timestamp(scheduled_at)
    except ValueError:
        return False, {"code": 400, "error": "Invalid scheduled_at timestamp (ISO-8601 UTC required)"}
    new_status = "SCHEDULED" if sched_utc else "QUEUED"
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM queue_jobs WHERE id=?", (job_id,)).fetchone()
        if not job or job["status"] not in ("QUEUED", "SCHEDULED"):
            conn.execute("ROLLBACK")
            return False, {"code": 409, "error": "Cannot reschedule job (already claimed or terminal)"}
        ok_auth, auth_res = validate_job_authorization(conn, job, server_exec_mode=SERVER_EXECUTION_MODE)
        if not ok_auth:
            conn.execute(
                "UPDATE queue_jobs SET status=?, error_detail=? WHERE id=?",
                (auth_res["status"], auth_res["error"], job_id),
            )
            conn.execute("COMMIT")
            return False, {"code": 409, "status": auth_res["status"], "error": auth_res["error"]}

        cur = conn.execute(
            "UPDATE queue_jobs SET status=?, scheduled_at=? WHERE id=? AND status IN ('QUEUED', 'SCHEDULED')",
            (new_status, sched_utc, job_id),
        )
        conn.execute("COMMIT")
        if cur.rowcount == 1:
            return True, {"job_id": job_id, "status": new_status, "scheduled_at": sched_utc}
        return False, {"code": 409, "error": "Cannot reschedule job"}


def enqueue_publication(
    db_path: str,
    preview_id: int,
    preview_digest: str,
    approval_id: int | None = None,
    scheduled_at: str = "",
    exec_mode: str = SERVER_EXECUTION_MODE,
) -> tuple[bool, dict]:
    if exec_mode not in ALLOWED_EXECUTION_MODES or exec_mode in ("LIVE_PRIVATE_TEST", "DISABLED"):
        return False, {"code": 403, "error": f"Execution mode {exec_mode} is disabled"}
    if not is_valid_int_id(preview_id) or not isinstance(preview_digest, str) or not preview_digest:
        return False, {"code": 400, "error": "Valid preview_id and preview_digest required"}
    if approval_id is not None and not is_valid_int_id(approval_id):
        return False, {"code": 400, "error": "Valid approval_id required"}
    try:
        sched_utc = normalize_utc_timestamp(scheduled_at)
    except ValueError:
        return False, {"code": 400, "error": "Invalid scheduled_at timestamp (ISO-8601 UTC required)"}

    now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        ok_pa, pa_res = validate_preview_and_approval_chain(
            conn, preview_id, preview_digest=preview_digest, approval_id=approval_id, require_approval_for_mode=True
        )
        if not ok_pa:
            conn.execute("ROLLBACK")
            return False, pa_res

        p = pa_res["preview"]
        aid = pa_res["approval_id"]
        rev_digest = pa_res["revision_digest"]

        dkey = hashlib.sha256(
            f"{p['draft_id']}|{p['revision']}|{p['destination']}|{p['mode']}|{p['final_text']}|{p['media_digest']}".encode()
        ).hexdigest()[:16]
        existing = conn.execute("SELECT id FROM queue_jobs WHERE delivery_key=?", (dkey,)).fetchone()
        if existing:
            conn.execute("ROLLBACK")
            return False, {"code": 409, "error": "Duplicate delivery prevented", "delivery_key": dkey}

        snap_digest = compute_snapshot_digest(
            p["draft_id"], p["revision"], aid, p["destination"], p["mode"],
            p["final_text"], p["media_digest"], p["content_origin"], p["content_rights"], POLICY_VERSION, rev_digest
        )
        cur_s = conn.execute(
            """INSERT INTO publication_snapshots (draft_id, revision, approval_id, destination, mode,
               final_text, media_digest, content_origin, content_rights, policy_version, revision_digest, snapshot_digest, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (p["draft_id"], p["revision"], aid, p["destination"], p["mode"], p["final_text"],
             p["media_digest"], p["content_origin"], p["content_rights"], POLICY_VERSION, rev_digest, snap_digest, now),
        )
        snap_id = cur_s.lastrowid

        job_status = "SCHEDULED" if sched_utc else "QUEUED"
        cur_j = conn.execute(
            """INSERT INTO queue_jobs (snapshot_id, draft_id, destination, delivery_key, final_text,
               media_digest, mode, execution_mode, status, scheduled_at, active_claim_id, provider_msg_id, error_detail, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?)""",
            (snap_id, p["draft_id"], p["destination"], dkey, p["final_text"],
             p["media_digest"], p["mode"], exec_mode, job_status, sched_utc, now),
        )
        conn.execute("COMMIT")
        return True, {"job_id": cur_j.lastrowid, "snapshot_id": snap_id, "status": job_status, "execution_mode": exec_mode, "delivery_key": dkey}


def default_mock_adapter(destination: str, text: str, exec_mode: str, media_digest: str = "") -> dict:
    if destination == "bale":
        return {"status": "BLOCKED", "error_type": "FROZEN", "msg_id": "", "detail": "Bale is FROZEN"}
    if exec_mode == "DRY_RUN":
        return {"status": "DRY_RUN_COMPLETED", "error_type": "", "msg_id": f"DRY-{destination.upper()}", "detail": ""}
    if exec_mode == "MOCK":
        return {"status": "MOCK_COMPLETED", "error_type": "", "msg_id": f"MOCK-{destination.upper()}", "detail": ""}
    return {"status": "BLOCKED", "error_type": "MODE_DISABLED", "msg_id": "", "detail": "Live mode disabled"}


def validate_adapter_result(res: object, exec_mode: str) -> tuple[bool, dict]:
    if not isinstance(res, dict):
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "MALFORMED_RESULT", "msg_id": "", "detail": "Non-dict adapter result"}
    status = res.get("status")
    err_type = res.get("error_type", "")
    msg_id = res.get("msg_id", "")
    detail = res.get("detail", "")
    if not isinstance(err_type, str) or not isinstance(msg_id, str) or not isinstance(detail, str):
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "MALFORMED_RESULT", "msg_id": "", "detail": "Invalid field types"}
    if status not in ALLOWED_ADAPTER_OUTCOMES:
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "MALFORMED_RESULT", "msg_id": "", "detail": "Invalid outcome status"}
    if status in ("MOCK_COMPLETED", "DRY_RUN_COMPLETED"):
        if err_type or not msg_id.strip():
            return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": "Success requires msg_id and empty error_type"}
        if exec_mode == "MOCK" and status != "MOCK_COMPLETED":
            return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": "Non-MOCK status in MOCK mode"}
        if exec_mode == "DRY_RUN" and status != "DRY_RUN_COMPLETED":
            return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": "Non-DRY_RUN status in DRY_RUN mode"}
    if exec_mode in ("MOCK", "DRY_RUN") and status in ("API_ACKNOWLEDGED", "SENT_CONFIRMED"):
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": "Live outcome disallowed in MOCK/DRY_RUN"}
    if status == "FAILED_CONFIRMED" and (err_type not in KNOWN_ERROR_TYPES or msg_id.strip()):
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": "FAILED_CONFIRMED requires known error_type and empty msg_id"}
    if status in ("BLOCKED", "UNCERTAIN_DELIVERY") and (err_type not in KNOWN_ERROR_TYPES or msg_id.strip()):
        return False, {"status": "UNCERTAIN_DELIVERY", "error_type": "CONTRACT_VIOLATION", "msg_id": "", "detail": f"{status} requires known error_type and empty msg_id"}
    return True, {
        "status": status,
        "error_type": err_type,
        "msg_id": msg_id,
        "detail": detail[:200],
    }


def load_verified_media(media_digest: str, media_dir: str = MEDIA_DIR, db_path: str = DB_PATH) -> bytes | None:
    if not media_digest or len(media_digest) != 64 or not all(c in "0123456789abcdef" for c in media_digest):
        return None
    with get_db(db_path) as conn:
        row = conn.execute("SELECT image_bytes FROM media_assets WHERE sha256=?", (media_digest,)).fetchone()
        if row and row["image_bytes"]:
            raw = bytes(row["image_bytes"])
            if hashlib.sha256(raw).hexdigest() == media_digest:
                ok_img, _, _, _ = _parse_image_dimensions(raw)
                if ok_img:
                    return raw
            return None
    return None


def _verify_media_on_disk(media_digest: str, media_dir: str = MEDIA_DIR, db_path: str = DB_PATH) -> bool:
    if not media_digest:
        return True
    return load_verified_media(media_digest, media_dir=media_dir, db_path=db_path) is not None


def dispatch_job(
    db_path: str,
    job_id: int,
    adapter=default_mock_adapter,
    now_utc: str = "",
    media_dir: str = MEDIA_DIR,
    server_exec_mode: str = SERVER_EXECUTION_MODE,
) -> dict:
    now_iso = now_utc or datetime.now(timezone.utc).isoformat()
    claim_id = secrets.token_hex(8)
    with get_db(db_path) as conn:
        if not owns_operational_database(conn, db_path):
            return {"ok": False, "status": "DATABASE_OWNERSHIP_REQUIRED"}
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT * FROM queue_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "NOT_FOUND"}
        if job["status"] in TERMINAL_JOB_STATUSES:
            conn.execute("ROLLBACK")
            return {"ok": False, "status": job["status"]}
        if job["status"] == "APPROVAL_REQUIRED":
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "APPROVAL_REQUIRED"}
        if job["status"] not in ("QUEUED", "SCHEDULED"):
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "ALREADY_CLAIMED"}
        if job["status"] == "SCHEDULED" and (not job["scheduled_at"] or job["scheduled_at"] > now_iso):
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "NOT_DUE"}

        ok_auth, auth_res = validate_job_authorization(conn, job, server_exec_mode=server_exec_mode)
        if not ok_auth:
            conn.execute(
                "UPDATE queue_jobs SET status=?, error_detail=? WHERE id=?",
                (auth_res["status"], auth_res["error"], job_id),
            )
            conn.execute("COMMIT")
            return {"ok": False, "status": auth_res["status"]}

        snap = auth_res["snap"]
        if snap["media_digest"] and not _verify_media_on_disk(snap["media_digest"], media_dir=media_dir, db_path=db_path):
            conn.execute("UPDATE queue_jobs SET status='BLOCKED', error_detail='MISSING_OR_CORRUPT_MEDIA' WHERE id=?", (job_id,))
            conn.execute("COMMIT")
            return {"ok": False, "status": "BLOCKED"}

        ctrl = conn.execute("SELECT stopped, stop_reason, in_flight FROM connector_controls WHERE destination=?", (job["destination"],)).fetchone()
        if ctrl and ctrl["stopped"]:
            conn.execute("UPDATE queue_jobs SET status='BLOCKED', error_detail=? WHERE id=?", (ctrl["stop_reason"], job_id))
            conn.execute("COMMIT")
            return {"ok": False, "status": "BLOCKED"}
        if ctrl and ctrl["in_flight"]:
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "CONNECTOR_BUSY"}

        c_upd = conn.execute(
            "UPDATE connector_controls SET in_flight=1, active_claim_id=?, claim_pid=? WHERE destination=? AND in_flight=0 AND stopped=0",
            (claim_id, os.getpid(), job["destination"]),
        )
        if c_upd.rowcount != 1:
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "CONNECTOR_BUSY"}

        j_upd = conn.execute(
            "UPDATE queue_jobs SET status='SENDING', active_claim_id=? WHERE id=? AND status IN ('QUEUED', 'SCHEDULED')",
            (claim_id, job_id),
        )
        if j_upd.rowcount != 1:
            conn.execute("UPDATE connector_controls SET in_flight=0, active_claim_id='', claim_pid=0 WHERE destination=? AND active_claim_id=?", (job["destination"], claim_id))
            conn.execute("ROLLBACK")
            return {"ok": False, "status": "ALREADY_CLAIMED"}
        conn.execute("COMMIT")

    media_payload = None
    if snap["media_digest"]:
        media_bytes = load_verified_media(snap["media_digest"], media_dir=media_dir, db_path=db_path)
        if media_bytes is None:
            with get_db(db_path) as conn_err:
                conn_err.execute("BEGIN IMMEDIATE")
                conn_err.execute(
                    "UPDATE queue_jobs SET status='BLOCKED', error_detail='MISSING_OR_CORRUPT_MEDIA', active_claim_id='' WHERE id=? AND status='SENDING' AND active_claim_id=?",
                    (job_id, claim_id),
                )
                conn_err.execute(
                    "UPDATE connector_controls SET in_flight=0, active_claim_id='', claim_pid=0 WHERE destination=? AND active_claim_id=?",
                    (job["destination"], claim_id),
                )
                conn_err.execute("COMMIT")
            return {"ok": False, "status": "BLOCKED"}
        media_payload = {"media_digest": snap["media_digest"], "bytes": media_bytes, "mime_type": "image/png"}

    try:
        raw_res = adapter(job["destination"], snap["final_text"], job["execution_mode"], media_payload)
        _, validated = validate_adapter_result(raw_res, job["execution_mode"])
    except Exception:
        validated = {"status": "UNCERTAIN_DELIVERY", "error_type": "TRANSPORT_AMBIGUOUS", "msg_id": "", "detail": "Ambiguous transport error"}

    end_now = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn2:
        if not owns_operational_database(conn2, db_path):
            return {"ok": False, "status": "DATABASE_OWNERSHIP_REQUIRED"}
        conn2.execute("BEGIN IMMEDIATE")
        j_fin = conn2.execute(
            "UPDATE queue_jobs SET status=?, provider_msg_id=?, error_detail=?, active_claim_id='' WHERE id=? AND status='SENDING' AND active_claim_id=?",
            (validated["status"], validated["msg_id"], validated["detail"], job_id, claim_id),
        )
        if j_fin.rowcount != 1:
            conn2.execute("ROLLBACK")
            return {"ok": False, "status": "STALE_CLAIM_REJECTED"}

        a_ins = conn2.execute(
            """INSERT INTO delivery_attempts (job_id, claim_id, destination, execution_mode,
               outcome_status, error_type, provider_msg_id, detail, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (job_id, claim_id, job["destination"], job["execution_mode"], validated["status"],
             validated["error_type"], validated["msg_id"], validated["detail"], end_now),
        )
        if a_ins.rowcount != 1:
            conn2.execute("ROLLBACK")
            return {"ok": False, "status": "FINALIZATION_FAILED"}

        should_stop = (
            validated["error_type"] in ("AUTH_ERROR", "PERMISSION_ERROR", "RATE_LIMIT")
            or validated["status"] == "UNCERTAIN_DELIVERY"
        )
        stop_reason = validated["error_type"] or "UNCERTAIN_DELIVERY_HOLD"
        c_fin = conn2.execute(
            "UPDATE connector_controls SET in_flight=0, active_claim_id='', claim_pid=0, stopped=CASE WHEN ? THEN 1 ELSE stopped END, stop_reason=CASE WHEN ? THEN ? ELSE stop_reason END WHERE destination=? AND in_flight=1 AND active_claim_id=?",
            (1 if should_stop else 0, 1 if should_stop else 0, stop_reason, job["destination"], claim_id),
        )
        if c_fin.rowcount != 1:
            conn2.execute("ROLLBACK")
            return {"ok": False, "status": "STALE_CLAIM_REJECTED"}

        conn2.execute("COMMIT")
    return {"ok": validated["status"] in ("MOCK_COMPLETED", "DRY_RUN_COMPLETED"), "status": validated["status"]}


def run_scheduler_tick(db_path: str = DB_PATH, adapter=default_mock_adapter, now_utc: str = "") -> int:
    now_iso = now_utc or datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        if not owns_operational_database(conn, db_path):
            return 0
        due = conn.execute(
            """SELECT id FROM queue_jobs
               WHERE status='QUEUED' OR (status='SCHEDULED' AND scheduled_at != '' AND scheduled_at <= ?)
               ORDER BY id ASC""",
            (now_iso,),
        ).fetchall()
    dispatched = 0
    for row in due:
        res = dispatch_job(db_path, row["id"], adapter=adapter, now_utc=now_iso)
        if res.get("status") not in ("ALREADY_CLAIMED", "NOT_FOUND", "NOT_DUE", "CONNECTOR_BUSY", "STALE_CLAIM_REJECTED"):
            dispatched += 1
    return dispatched
