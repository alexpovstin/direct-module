"""Fresh, bounded native Windows Direct snapshot; no writer or upload."""
import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .campaign_readonly_capture import (
    API_BASE,
    EXPECTED_CORE_COUNTS,
    MAX_BYTES,
    MAX_CALLS,
    MAX_RAW_TOTAL,
    SERVICES,
    DraftRejected,
    RawJournal,
    RawJournalFailure,
    ReadApi,
    capture,
    discover_account,
    encode,
    require,
    result_shape,
)
from .capture_private_files import make_private_dir, write_private

IDS = [718237232, 718238255, 718240593]
NAMES = {"capture-raw.json", "capture-report.json", "partial-index.json"}
FILE_PATTERN = re.compile(r"api-raw/(\d{3})-([a-z]+)\.(response\.bin|meta\.json)")
MAX_PACKAGE = MAX_RAW_TOTAL + 2 * MAX_BYTES + 2_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


class FreshJournal(RawJournal):
    def __init__(self, path):
        self.path = Path(path)
        require(not self.path.exists() and not self.path.is_symlink() and self.path.parent.is_dir(),
                "fresh raw journal directory required")
        make_private_dir(self.path)
        self.calls = 0
        self.total = 0

    @staticmethod
    def write(path, data):
        write_private(path, data)

    def interrupted(self, service, params, status, saved, reason):
        require(service in SERVICES and self.calls < MAX_CALLS
                and reason in {"size_limit", "transport_error", "encoding_unknown"}
                and len(saved) <= min(MAX_BYTES, MAX_RAW_TOTAL-self.total), "raw partial invalid")
        self.calls += 1
        stem = f"{self.calls:03d}-{service}"
        self.write(self.path / (stem + ".response.bin"), saved)
        self.total += len(saved)
        meta = {"schema_version": 1, "sequence": self.calls, "service": service,
                "method": "get", "requested_at_capture_utc": datetime.now(UTC).isoformat(),
                "params": params, "http_status": status, "content_bytes": None,
                "saved_bytes": len(saved), "response_sha256": None, "saved_sha256": digest(saved),
                "truncated": True, "complete": False, "reason": reason}
        self.write(self.path / (stem + ".meta.json"), encode(meta))


class BoundedClient:
    """Only RPC get to allowlisted services. No retry; cap retained body before parse."""

    def __init__(self, client, journal):
        self.client, self.journal = client, journal

    def post(self, url, *, headers, json):
        service = url.rsplit("/", 1)[-1]
        require(service in SERVICES and url == API_BASE + service
                and set(json) == {"method", "params"} and json["method"] == "get",
                "unapproved read endpoint")
        cap = min(MAX_BYTES, MAX_RAW_TOTAL-self.journal.total)
        require(self.journal.calls < MAX_CALLS and cap > 0, "raw call cap reached")
        data = bytearray()
        status, reason = 0, None
        try:
            with self.client.stream("POST", url, headers={**headers, "Accept-Encoding": "identity"},
                                    json=json) as response:
                status = response.status_code
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    reason = "encoding_unknown"
                for part in response.iter_raw(chunk_size=65536):
                    remaining = cap-len(data)
                    data.extend(part[:remaining])
                    if len(part) > remaining:
                        reason = "size_limit"
                        break
        except httpx.RequestError:
            reason = "transport_error"
        if reason is not None:
            self.journal.interrupted(service, json["params"], status, bytes(data), reason)
            raise RawJournalFailure("bounded response incomplete")
        # Existing reviewed ReadApi journals this immutable complete body before JSON parsing.
        return httpx.Response(status, content=bytes(data))


def native_capture(journal):
    from sqlalchemy.orm import Session

    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets

    require(sys.platform == "win32", "local Windows required")
    settings = Settings.from_env()
    require(settings.database.is_absolute() and settings.database.is_file()
            and not settings.database.is_symlink(), "explicit database required")
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session, httpx.Client(timeout=12, follow_redirects=False) as http:
            match = discover_account(session)
            require(not isinstance(match, dict), "unique local client required")
            org_id, account_id, client_id = match
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            require(account.organization_id == org_id and account.yandex_client_id == client_id
                    and account.route in {"own", "agency"}, "local target mismatch")
            connection = require_row(session, Connection, account.connection_id)
            # Existing user's DPAPI only. Never return credentials or put them in environment/argument.
            require(connection.token_ciphertext.startswith(b"dpapi:"), "existing dpapi required")
            value = EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            api = ReadApi(BoundedClient(http, journal), value,
                          None if account.route == "own" else account.login,
                          journal=journal, campaign_ids=IDS)
            target = dict(organization_id=org_id, account_id=account_id, client_id=client_id)
            return capture(api, IDS, target, account.login, expected_counts=EXPECTED_CORE_COUNTS)
    finally:
        engine.dispose()


def read_file(path, limit=MAX_BYTES):
    require(path.is_file() and not path.is_symlink(), "evidence path invalid")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, "evidence size exceeded")
    return data


def partial_index(journal):
    rows = []
    for path in sorted(journal.path.glob("*.meta.json")):
        meta = json.loads(read_file(path, 100000))
        service = meta.get("service")
        require(service in SERVICES and meta.get("method") == "get", "evidence metadata invalid")
        raw_path = path.with_name(path.name.replace(".meta.json", ".response.bin"))
        raw = read_file(raw_path)
        require(digest(raw) == meta.get("saved_sha256") and len(raw) == meta.get("saved_bytes"),
                "raw hash mismatch")
        item = {k: meta[k] for k in ("sequence", "service", "http_status", "saved_bytes",
                                    "saved_sha256", "truncated")}
        item["parse_state"] = "incomplete" if meta["truncated"] else "invalid_json"
        if not meta["truncated"]:
            try:
                payload = json.loads(raw)
                if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                    item["parse_state"] = "api_error"
                    code = payload["error"].get("error_code")
                    item["api_code"] = code if type(code) is int else None
                elif isinstance(payload, dict) and isinstance(payload.get("result"), dict):
                    item.update(result_shape(service, payload["result"]))
                    item["parse_state"] = "result"
                else:
                    item["parse_state"] = "unknown_shape"
            except (ValueError, UnicodeError, RecursionError):
                pass
        rows.append(item)
    return rows


def manifest(root, result, raw_count):
    items = []
    journal = root / "api-raw"
    require(journal.is_dir() and not journal.is_symlink(), "journal missing")
    for path in sorted(journal.iterdir()):
        name = path.relative_to(root).as_posix()
        match = FILE_PATTERN.fullmatch(name)
        require(match is not None and 1 <= int(match.group(1)) <= MAX_CALLS
                and match.group(2) in SERVICES, "unapproved evidence name")
        data = read_file(path, MAX_BYTES if name.endswith(".bin") else 100000)
        items.append({"name": name, "bytes": len(data), "sha256": digest(data)})
    for name in sorted(NAMES):
        path = root / name
        if path.exists() or path.is_symlink():
            data = read_file(path, MAX_BYTES)
            items.append({"name": name, "bytes": len(data), "sha256": digest(data)})
    require(len(items) <= 43 and sum(i["bytes"] for i in items) <= MAX_PACKAGE,
            "package cap reached")
    return {"schema_version": 1, "source": "direct_readonly_local_evidence", "result": result,
            "raw_responses": raw_count, "files": items, "transfer_authorized": False}


def safe_reason(exc):
    if isinstance(exc, RawJournalFailure):
        return "raw_incomplete"
    if isinstance(exc, DraftRejected):
        message = str(exc)
        for prefix, code in (
            ("remote client mismatch", "client_mismatch"),
            ("observed core counts changed", "counts_changed"),
            ("campaign not inactive", "state_changed"),
            ("invalid response page", "invalid_response_page"),
            ("invalid pagination offset", "pagination_invalid"),
            ("missing/foreign campaign", "scope_mismatch"),
            ("raw call cap", "call_cap"),
            ("API read failed", "api_rejected"),
            ("HTTP read failed", "http_failed"),
            ("unique local client", "client_unverified"),
            ("existing dpapi required", "storage_unverified"),
        ):
            if message.startswith(prefix):
                return code
    return "capture_blocked"


def run(root, acquire=native_capture):
    require(root.is_dir() and not root.is_symlink() and not list(root.iterdir()),
            "fresh empty private output directory required")
    journal = FreshJournal(root / "api-raw")
    r = {"operation": "direct_fresh_capture", "result": "blocked", "reason": "capture_blocked",
         "calls": 0, "http": 0, "campaigns": -1, "groups": -1, "keywords": -1, "ads": -1,
         "manifest": False, "raw_files": 0, "unknown": 0}
    try:
        raw, report = acquire(journal)
        contents, cover = json.loads(raw), json.loads(report)
        require(cover["source"] in {"actual_api_readonly", "actual_api_readonly_partial"}
                and cover["raw_sha256"] == digest(raw)
                and {c["Id"] for c in contents["campaigns"]} == set(IDS), "capture scope invalid")
        for name, value in (("capture-raw.json", raw), ("capture-report.json", report)):
            journal.write(root / name, value)
        r.update(campaigns=len(contents["campaigns"]), groups=len(contents["adgroups"]),
                 keywords=len(contents["keywords"]), ads=len(contents["ads"]),
                 result="complete" if cover["source"] == "actual_api_readonly" else "partial",
                 reason="ok")
    except Exception as exc:
        r["reason"] = safe_reason(exc)
    finally:
        r["calls"] = journal.calls
        try:
            index = partial_index(journal)
            r["raw_files"] = len(index)
            r["http"] = index[-1]["http_status"] if index else 0
            r["unknown"] = sum(i["parse_state"] != "result" or i.get("array_state") != "list"
                               for i in index)
            # Diagnostic-only index survives a blocked core without implying empty/complete arrays.
            journal.write(root / "partial-index.json", encode({"source": "diagnostic_only",
                          "result": r["result"], "reason": r["reason"], "responses": index}))
            journal.write(root / "manifest.json", encode(manifest(root, r["result"], len(index))))
            r["manifest"] = True
        except Exception:
            r.update(result="blocked", reason="manifest_blocked")
    return r


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        summary = run(args.out)
    except Exception:
        summary = {"operation": "direct_fresh_capture", "result": "blocked",
                   "reason": "output_invalid"}
    print("REPORT " + json.dumps(summary, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
