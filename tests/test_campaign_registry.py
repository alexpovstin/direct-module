import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from direct_module.campaign_draft import DraftRejected, PreviewPolicy, load_package
from direct_module.campaign_registry import FILENAME, MatrixSupplement, entity_rows, register

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "examples/campaign-draft-synthetic.json"
MATRIX = ROOT / "examples/campaign-matrix-synthetic.json"


@pytest.fixture
def fixtures():
    return (load_package(PACKAGE.read_bytes()),
            PreviewPolicy(900001, 900002, frozenset({900003, 900004}), "example.invalid", 2200,
                          date(2026, 12, 31)),
            MatrixSupplement.model_validate_json(MATRIX.read_bytes()))


def run(fixtures, path, *, client=900005, project="uran-synthetic"):
    return register(*fixtures, project_id=project, client_id=client, registry_path=path)


def test_import_exact_repeat_and_links(fixtures, tmp_path):
    path = tmp_path / FILENAME
    first = run(fixtures, path)
    second = run(fixtures, path)
    assert first["status"] == "registered" and second["status"] == "unchanged"
    assert first["sha256"] == second["sha256"]
    assert first["remote_calls"] == first["remote_ids"] == 0
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM revisions").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM entities WHERE kind='keyword'").fetchone() == (4,)
        assert db.execute("SELECT COUNT(*) FROM hypothesis_links").fetchone() == (4,)
        assert db.execute("SELECT COUNT(*) FROM remote_links").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_changed_version_and_identity(fixtures, tmp_path):
    path = tmp_path / FILENAME
    package, policy, matrix = fixtures
    run(fixtures, path)
    with pytest.raises(DraftRejected):
        run((package, policy, matrix.model_copy(update={"source": "changed"})), path)
    with pytest.raises(DraftRejected):
        run(fixtures, path, client=123)
    with pytest.raises(DraftRejected):
        run(fixtures, path, project="other")
    version2 = matrix.model_copy(update={"revision": 2, "source": "changed"})
    assert run((package, policy, version2), path)["status"] == "registered"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM revisions").fetchone() == (2,)


def test_missing_link_rejected_without_db(fixtures, tmp_path):
    pack, policy, matrix = fixtures
    hypotheses = [matrix.hypotheses[0].model_copy(update={"entity_keys": ["group:nonexistent"]})]
    path = tmp_path / FILENAME
    with pytest.raises(DraftRejected):
        run((pack, policy, matrix.model_copy(update={"hypotheses": hypotheses})), path)
    assert not path.exists()


def test_foreign_db_not_modified(fixtures, tmp_path):
    path = tmp_path / FILENAME
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE production (data TEXT)")
        db.commit()
    original = path.read_bytes()
    with pytest.raises(DraftRejected):
        run(fixtures, path)
    assert path.read_bytes() == original
    with pytest.raises(DraftRejected):
        run(fixtures, tmp_path / "direct-module.sqlite3")


def test_keyword_identity_independent_of_order(fixtures):
    pack, _, _ = fixtures
    before = {key for key, kind, _, _ in entity_rows(pack) if kind == "keyword"}
    pack.campaigns[0].groups[0].keywords.reverse()
    assert {key for key, kind, _, _ in entity_rows(pack) if kind == "keyword"} == before


def test_cli_exact_entrypoint(tmp_path):
    args = [sys.executable, "-m", "direct_module.campaign_registry", str(PACKAGE), "--matrix", str(MATRIX),
            "--registry", str(tmp_path / FILENAME), "--project-id", "uran-synthetic", "--organization-id", "900001",
            "--account-id", "900002", "--client-id", "900005", "--region-id", "900003", "--region-id", "900004",
            "--landing-host", "example.invalid", "--vat-bps", "2200"]
    result = subprocess.run(args, cwd=ROOT, capture_output=True, check=True)
    assert json.loads(result.stdout)["status"] == "registered"
    again = subprocess.run(args, cwd=ROOT, capture_output=True, check=True)
    assert json.loads(again.stdout)["status"] == "unchanged"
