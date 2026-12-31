"""Local-only versioned campaign matrix; separate staging SQLite, never working DB."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, StringConstraints, ValidationError, model_validator

from .campaign_draft import (
    MAX_PACKAGE_BYTES,
    DraftRejected,
    Key,
    PreviewPolicy,
    StrictInput,
    _canonical,
    _reject_duplicate_json_keys,
    load_package,
    preview,
)

APP_ID = 0x444D4452  # DMDR; distinguishes staging from all Direct Module working databases.
SCHEMA_VERSION = 1
FILENAME = "campaign-draft-registry.sqlite3"
EntityKey = Annotated[str, StringConstraints(min_length=1, max_length=130)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Hypothesis(StrictInput):
    hypothesis_id: Key
    statement: Description
    factor: Literal["intent", "audience", "geography", "creative", "weather", "landing", "other"]
    variant: Description
    metric: Description
    source: Description
    entity_keys: list[EntityKey] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_keys(self):
        if len(set(self.entity_keys)) != len(self.entity_keys):
            raise ValueError("duplicate linked entities")
        return self


class MatrixSupplement(StrictInput):
    project_id: Key
    revision: Annotated[int, Field(gt=0, le=1_000_000)]
    source: Description
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=100)


def require(condition, reason):
    if not condition:
        raise DraftRejected(reason)


def keyword_key(group_id, phrase):
    normalized = " ".join(phrase.casefold().split())
    return f"keyword:{group_id}:{hashlib.sha256(normalized.encode()).hexdigest()}"


def entity_rows(package):
    """Stable IDs independent of phrase order; payload retains original display text."""
    rows = []
    for campaign in package.campaigns:
        campaign_key = f"campaign:{campaign.campaign_id}"
        rows.append((campaign_key, "campaign", None, campaign.model_dump(mode="json", exclude={"groups"})))
        for group in campaign.groups:
            group_key = f"group:{group.group_id}"
            rows.append((group_key, "group", campaign_key, group.model_dump(mode="json", exclude={"ads", "keywords"})))
            for phrase in group.keywords:
                rows.append((keyword_key(group.group_id, phrase), "keyword", group_key, {"phrase": phrase}))
            for ad in group.ads:
                rows.append((f"ad:{ad.ad_id}", "ad", group_key, ad.model_dump(mode="json")))
    return rows


def _connect(path):
    """Only a dedicated sidecar file, never initialize/upgrade an existing foreign DB."""
    require(path.name == FILENAME and not path.is_symlink(), "use dedicated registry filename")
    if path.exists():
        require(path.is_file(), "registry path must be a file")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as check:
            require(check.execute("PRAGMA application_id").fetchone()[0] == APP_ID and
                    check.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION,
                    "foreign or unsupported SQLite; not modified")
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=5)
        # Recheck on writable handle before any SQL mutations.
        try:
            require(conn.execute("PRAGMA application_id").fetchone()[0] == APP_ID and
                    conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION,
                    "registry identity changed")
        except Exception:
            conn.close()
            raise
    else:
        # Exclusive empty file: a simultaneous importer must not initialize an existing file.
        with path.open("xb"):
            pass
        conn = sqlite3.connect(path, timeout=5)
        try:
            conn.executescript(f"""
                BEGIN IMMEDIATE;
                PRAGMA application_id={APP_ID};
                PRAGMA user_version={SCHEMA_VERSION};
                CREATE TABLE targets (
                    project_id TEXT PRIMARY KEY, organization_id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL, client_id INTEGER NOT NULL);
                CREATE TABLE revisions (
                    id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES targets(project_id),
                    package_id TEXT NOT NULL, revision INTEGER NOT NULL, sha256 TEXT NOT NULL,
                    source TEXT NOT NULL, snapshot TEXT NOT NULL, state TEXT NOT NULL CHECK(state='draft_local'),
                    UNIQUE(project_id, package_id, revision));
                CREATE TABLE entities (
                    revision_id INTEGER NOT NULL REFERENCES revisions(id), entity_key TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('campaign','group','keyword','ad')),
                    parent_key TEXT, payload TEXT NOT NULL,
                    PRIMARY KEY(revision_id, entity_key),
                    FOREIGN KEY(revision_id, parent_key) REFERENCES entities(revision_id, entity_key));
                CREATE TABLE hypotheses (
                    revision_id INTEGER NOT NULL REFERENCES revisions(id), hypothesis_id TEXT NOT NULL,
                    statement TEXT NOT NULL, factor TEXT NOT NULL, variant TEXT NOT NULL,
                    metric TEXT NOT NULL, source TEXT NOT NULL,
                    PRIMARY KEY(revision_id, hypothesis_id));
                CREATE TABLE hypothesis_links (
                    revision_id INTEGER NOT NULL, hypothesis_id TEXT NOT NULL, entity_key TEXT NOT NULL,
                    PRIMARY KEY(revision_id,hypothesis_id,entity_key),
                    FOREIGN KEY(revision_id,hypothesis_id) REFERENCES hypotheses(revision_id,hypothesis_id),
                    FOREIGN KEY(revision_id,entity_key) REFERENCES entities(revision_id,entity_key));
                -- Future verified mapping only. No write command in this release.
                CREATE TABLE remote_links (
                    revision_id INTEGER NOT NULL, entity_key TEXT NOT NULL,
                    remote_id INTEGER NOT NULL CHECK(remote_id>0), evidence_sha256 TEXT NOT NULL,
                    PRIMARY KEY(revision_id,entity_key),
                    FOREIGN KEY(revision_id,entity_key) REFERENCES entities(revision_id,entity_key));
                COMMIT;
            """)
        except Exception:
            conn.close()
            raise
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def register(package, policy, supplement, *, project_id, client_id, registry_path):
    """Validate complete package before opening registry; import exact version atomically."""
    result = preview(package, policy)
    require(project_id == supplement.project_id and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", project_id),
            "independent project ID does not match")
    require(type(client_id) is int and 0 < client_id < 2**63, "explicit target client ID required")
    rows = entity_rows(package)
    keys = {row[0] for row in rows}
    require(len(keys) == len(rows), "duplicate matrix entity")
    hypothesis_ids = {h.hypothesis_id for h in supplement.hypotheses}
    require(len(hypothesis_ids) == len(supplement.hypotheses), "duplicate hypothesis ID")
    for h in supplement.hypotheses:
        require(set(h.entity_keys) <= keys, "hypothesis refers to missing matrix entity")
    snapshot = {"package": package.model_dump(mode="json"), "matrix": supplement.model_dump(mode="json"),
                "target": {"project_id": project_id, "organization_id": policy.organization_id,
                           "account_id": policy.account_id, "client_id": client_id,
                           "region_ids": sorted(policy.region_ids), "landing_host": policy.landing_host,
                           "vat_bps": policy.vat_bps}, "preview_sha256": result["plan_sha256"]}
    raw = _canonical(snapshot)
    digest = hashlib.sha256(raw).hexdigest()
    target = (policy.organization_id, policy.account_id, client_id)
    with closing(_connect(registry_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing_target = db.execute("SELECT organization_id,account_id,client_id FROM targets WHERE project_id=?",
                                     (project_id,)).fetchone()
        require(existing_target is None or existing_target == target, "project target identity changed")
        if existing_target is None:
            db.execute("INSERT INTO targets VALUES(?,?,?,?)", (project_id, *target))
        existing = db.execute("SELECT id,sha256 FROM revisions WHERE project_id=? AND package_id=? AND revision=?",
                              (project_id, package.package_id, supplement.revision)).fetchone()
        if existing:
            require(existing[1] == digest, "same revision changed; new revision required")
            revision_id = existing[0]
            status = "unchanged"
        else:
            last = db.execute("SELECT MAX(revision) FROM revisions WHERE project_id=? AND package_id=?",
                              (project_id, package.package_id)).fetchone()[0]
            require(supplement.revision == (last or 0) + 1, "revision must advance by one")
            revision_id = db.execute("INSERT INTO revisions(project_id,package_id,revision,sha256,source,snapshot,state) "
                                     "VALUES(?,?,?,?,?,?,'draft_local')", (project_id, package.package_id,
                                     supplement.revision, digest, supplement.source, raw.decode())).lastrowid
            db.executemany("INSERT INTO entities VALUES(?,?,?,?,?)",
                           [(revision_id, key, kind, parent, _canonical(payload).decode())
                            for key, kind, parent, payload in rows])
            for h in supplement.hypotheses:
                db.execute("INSERT INTO hypotheses VALUES(?,?,?,?,?,?,?)",
                           (revision_id, h.hypothesis_id, h.statement, h.factor, h.variant, h.metric, h.source))
                db.executemany("INSERT INTO hypothesis_links VALUES(?,?,?)",
                               [(revision_id, h.hypothesis_id, key) for key in h.entity_keys])
            status = "registered"
    return {"status": status, "state": "draft_local", "revision": supplement.revision,
            "sha256": digest, "entities": len(rows), "hypotheses": len(hypothesis_ids),
            "remote_calls": 0, "remote_ids": 0}


def _read(path):
    with path.open("rb") as handle:
        return handle.read(MAX_PACKAGE_BYTES + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Register local-only campaign matrix in isolated SQLite")
    parser.add_argument("package", type=Path)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--organization-id", type=int, required=True)
    parser.add_argument("--account-id", type=int, required=True)
    parser.add_argument("--client-id", type=int, required=True)
    parser.add_argument("--region-id", action="append", type=int, required=True)
    parser.add_argument("--landing-host", required=True)
    parser.add_argument("--vat-bps", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        package = load_package(_read(args.package))
        raw = _read(args.matrix)
        require(len(raw) <= MAX_PACKAGE_BYTES, "matrix too large")
        json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
        supplement = MatrixSupplement.model_validate_json(raw)
        policy = PreviewPolicy(args.organization_id, args.account_id, frozenset(args.region_id),
                               args.landing_host, args.vat_bps, datetime.now(ZoneInfo("Europe/Moscow")).date())
        print(json.dumps(register(package, policy, supplement, project_id=args.project_id,
                                  client_id=args.client_id, registry_path=args.registry)))
        return 0
    except (DraftRejected, ValidationError, ValueError, OSError, sqlite3.Error):
        # Avoid leaking local payload, paths, or database details through dispatch logs.
        print(json.dumps({"status": "blocked", "remote_calls": 0}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
