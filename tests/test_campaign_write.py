import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from direct_module.campaign_draft import DraftRejected, PreviewPolicy, load_package
from direct_module.campaign_write import check_target, execute_synthetic, stage

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "examples/campaign-draft-synthetic.json"
SUPPLEMENT = ROOT / "examples/campaign-draft-supplement-synthetic.json"


@pytest.fixture
def inputs():
    package = load_package(PACKAGE.read_bytes())
    policy = PreviewPolicy(900001, 900002, frozenset({900003, 900004}), "example.invalid", 2200,
                           date(2026, 12, 31))
    supplement = json.loads(SUPPLEMENT.read_bytes())
    return package, policy, 900005, supplement["image_hashes"], supplement["negative_phrases"]


class FakeAdapter:
    synthetic = True
    client_id = 900005

    def __init__(self):
        self.calls = []
        self.active = False
        self.timeout = False
        self.warning = False

    def add(self, service, body):
        self.calls.append((service, body))
        assert body["method"] == "add"
        assert "$unresolved" not in str(body)
        if self.timeout:
            raise TimeoutError
        return len(self.calls), self.warning

    def verify(self, service, remote_id, body):
        return not self.active


def run(inputs, tmp_path, adapter, confirm=None):
    plan = stage(*inputs)
    return execute_synthetic(*inputs, confirm_sha=confirm or plan["plan_sha256"],
                             journal_path=tmp_path / "journal.sqlite", adapter=adapter)


def test_stage_and_entrypoint(inputs):
    plan = stage(*inputs)
    assert plan["live_write_enabled"] is False
    assert plan["manual_autotargeting_review"]["search-intent"]["Categories"]["Exact"] == "YES"
    assert plan["manual_autotargeting_review"]["network-builders"]["must_be_disabled"]
    assert "---autotargeting" not in str(plan["operations"])
    args = [sys.executable, "-m", "direct_module.campaign_write", "review", str(PACKAGE),
            "--supplement", str(SUPPLEMENT), "--account-id", "900002", "--organization-id", "900001",
            "--client-id", "900005", "--region-id", "900003", "--region-id", "900004",
            "--landing-host", "example.invalid", "--vat-bps", "2200"]
    result = subprocess.run(args, cwd=ROOT, capture_output=True, check=True)
    assert json.loads(result.stdout)["remote_calls"] == 0


def test_no_replay(inputs, tmp_path):
    fake = FakeAdapter()
    first = run(inputs, tmp_path, fake)
    count = len(fake.calls)
    assert count > 0
    assert run(inputs, tmp_path, fake) == first
    assert len(fake.calls) == count


@pytest.mark.parametrize("problem", ["timeout", "active", "warning"])
def test_uncertain_or_unverified_call_never_replayed(inputs, tmp_path, problem):
    fake = FakeAdapter()
    setattr(fake, problem, True)
    with pytest.raises((DraftRejected, TimeoutError)):
        run(inputs, tmp_path, fake)
    assert len(fake.calls) == 1
    setattr(fake, problem, False)
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path, fake)
    assert len(fake.calls) == 1
    with sqlite3.connect(tmp_path / "journal.sqlite") as db:
        assert db.execute("SELECT state FROM operations").fetchone()[0] in {"reserved", "created"}


def test_wrong_hash_and_wrong_account_and_live_blocked(inputs, tmp_path):
    fake = FakeAdapter()
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path, fake, confirm="wrong")
    fake.client_id = 900006
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path, fake)
    fake.client_id = 900005
    fake.synthetic = False
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path, fake)
    assert fake.calls == []


def test_held_date_and_images(inputs):
    pack, policy, client, images, negatives = inputs
    with pytest.raises(DraftRejected):
        stage(pack.model_copy(update={"start_date": policy.as_of}), policy, client, images, negatives)
    with pytest.raises(DraftRejected):
        stage(pack, policy, client, {}, negatives)


def test_check_target_redacted_and_fail_closed():
    data = {"ClientId": 123, "Login": "fictional", "Currency": "RUB", "Archived": "NO",
            "Grants": [{"Privilege": "EDIT_CAMPAIGNS", "Value": "YES"}],
            "Representatives": [{"Login": "fictional", "Role": "CHIEF"}]}
    result = check_target(data, 123, "fictional", own_route=True)
    assert result["edit_grant"] == "YES" and result["role"] == "CHIEF"
    assert result["write_verified"] is False
    assert "fictional" not in str(result) and "123" not in str(result)
    assert check_target(data, 123, "fictional")["role"] == "UNCONFIRMED"
    with pytest.raises(DraftRejected):
        check_target(data, 124, "fictional")


def test_exact_ecositi_discovery(tmp_path):
    from sqlalchemy.orm import Session

    from direct_module.campaign_write import discover_account
    from direct_module.db import open_engine
    from direct_module.models import Account, Base, Connection, Organization, Permission

    path = tmp_path / "synthetic.sqlite"
    engine = open_engine(path)
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        session.add_all([Organization(id=1, name="ЭкоСити Био", aliases=[]),
                         Organization(id=2, name="Не Экосити", aliases=["Экосити"]),
                         Connection(id=1, name="synthetic", kind="own", token_ciphertext=b"synthetic"),
                         Permission(principal="local", operation="list_accounts", target_id=0),
                         Permission(principal="local", operation="list_organizations", target_id=0)])
        session.flush()
        session.add(Account(id=1, organization_id=1, connection_id=1, login="fictional",
                            route="own", yandex_client_id=678))
    engine.dispose()
    readonly = open_engine(path, read_only=True)
    with Session(readonly) as session:
        assert discover_account(session) == (1, 1, 678)
    readonly.dispose()
    with Session(open_engine(path)) as session, session.begin():
        session.add(Organization(id=3, name="ЭКОСИТИ", aliases=[]))
    with Session(open_engine(path, read_only=True)) as session:
        assert discover_account(session) == {"status": "organization_ambiguous", "matches": 2,
                                             "write_verified": False}
