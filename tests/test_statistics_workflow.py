import json
import sys
from datetime import date

import httpx
import pytest
from cryptography.fernet import Fernet

from direct_module.db import open_engine, transaction
from direct_module.models import Account, Base, Connection, Permission
from direct_module.secrets import EncryptedSecrets
from direct_module.statistics import verify_statistics
from direct_module.test_reporting import initial_applied, pending_acceptance

TOKEN = "synthetic-token"
LOGIN = "synthetic-advertiser"
TODAY = date(2026, 12, 8)


def save_account(db, master_key, route, *, permitted=True):
    engine = open_engine(db)
    try:
        Base.metadata.create_all(engine)
        with transaction(engine) as session:
            connection = Connection(
                name="Synthetic connection",
                kind=route,
                token_ciphertext=EncryptedSecrets(master_key).encrypt(TOKEN),
            )
            session.add(connection)
            session.flush()
            account = Account(
                connection_id=connection.id, login=LOGIN, route=route, yandex_client_id=21,
            )
            session.add(account)
            session.flush()
            if permitted:
                session.add(Permission(principal="local", operation="get_spending", target_id=account.id))
    finally:
        engine.dispose()


@pytest.mark.parametrize(("route", "use_dpapi"), [
    ("own", False),
    ("agency", False),
    pytest.param(
        "own", True,
        marks=pytest.mark.skipif(sys.platform != "win32", reason="DPAPI requires Windows"),
    ),
])
def test_review_reuses_saved_token_and_keeps_database_unchanged(
    tmp_path, monkeypatch, capsys, route, use_dpapi,
):
    db = tmp_path / "Локальная база #1.sqlite3"
    key = None if use_dpapi else Fernet.generate_key().decode()
    save_account(db, key, route)
    before = db.read_bytes()
    answers = iter(["1", "3", "2", "2", "7 13", "LC", *["1"] * 10])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr("direct_module.statistics.direct_today", lambda: TODAY)
    calls = []

    def respond(request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.headers.get("Client-Login") == (LOGIN if route == "agency" else None)
        assert request.url.host == "api.direct.yandex.com"
        if request.url.path.endswith("/clients"):
            return httpx.Response(200, json={"result": {"Clients": [{
                "Login": LOGIN, "ClientId": 21, "Currency": "RUB",
                "Type": "SUBCLIENT" if route == "agency" else "CLIENT",
            }]}})
        assert request.url.path.endswith("/reports")
        params = json.loads(request.content)["params"]
        calls.append(params)
        day = params["SelectionCriteria"]["DateTo"]
        if params["FieldNames"] == ["Date", "Cost"]:
            spend = "12200000" if params["IncludeVAT"] == "YES" else "10000000"
            return httpx.Response(200, text=f"Date\tCost\n{day}\t{spend}\n")
        assert params["Goals"] == [7, 13]
        assert params["AttributionModels"] == ["LC"]
        return httpx.Response(
            200,
            text=f"Date\tImpressions\tClicks\tCost\tConversions_7_LC\tConversions_13_LC\n"
                 f"{day}\t41\t6\t12200000\t1\t2\n",
        )

    result = initial_applied("not_run")
    verify_statistics(db, key, result, transport=httpx.MockTransport(respond))

    assert db.read_bytes() == before
    assert result["settings"]["vat"] == "included"
    assert result["settings"]["goals"] == (7, 13)
    assert [params["IncludeVAT"] for params in calls] == ["NO", "YES", "YES", "YES"]
    assert [params["SelectionCriteria"]["DateFrom"] for params in calls] == [
        "2026-12-01", "2026-12-01", "2026-12-07", "2026-12-01",
    ]
    assert [params["SelectionCriteria"]["DateTo"] for params in calls] == ["2026-12-07"] * 4
    assert all(check["status"] == "passed" for check in result["checks"].values())
    output = capsys.readouterr().out
    assert TOKEN not in output
    assert "Вчера (2026-12-07 по Москве)" in output
    assert "Расход за 2026-12-07." in output
    assert "Расход по каждой дате периода." in output


def test_review_requires_existing_local_permission_before_reading_yandex(tmp_path, monkeypatch):
    db = tmp_path / "synthetic.sqlite3"
    key = Fernet.generate_key().decode()
    save_account(db, key, "own", permitted=False)
    monkeypatch.setattr("builtins.input", lambda _: "1")

    def unexpected_request(_request):
        pytest.fail("A denied account should never make a Yandex request.")

    result = initial_applied("not_run")
    verify_statistics(db, key, result, transport=httpx.MockTransport(unexpected_request))

    assert result["checks"]["account_access"] == {"status": "failed", "reason": "permission_denied"}
    assert "account_access" in pending_acceptance({}, result["checks"])


def test_user_skips_unknown_settings_without_confirming_metrics(tmp_path, monkeypatch):
    db = tmp_path / "synthetic.sqlite3"
    key = Fernet.generate_key().decode()
    save_account(db, key, "own")
    answers = iter(["1", "", "", "1", "1", "2", "", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    def respond(request):
        if request.url.path.endswith("/clients"):
            return httpx.Response(200, json={"result": {"Clients": [{
                "Login": LOGIN, "ClientId": 21, "Currency": "RUB", "Type": "CLIENT",
            }]}})
        day = json.loads(request.content)["params"]["SelectionCriteria"]["DateTo"]
        return httpx.Response(
            200, text=f"Date\tImpressions\tClicks\tCost\tConversions\n{day}\t3\t2\t1\t0\n"
        )

    result = initial_applied("not_run")
    verify_statistics(db, key, result, transport=httpx.MockTransport(respond))

    checks = result["checks"]
    assert checks["yesterday_impressions"]["status"] == "passed"
    assert checks["yesterday_clicks"]["reason"] == "difference_unexplained"
    assert checks["yesterday_cost"]["reason"] == "settings_unknown"
    assert checks["yesterday_conversions"]["reason"] == "settings_unknown"
    assert checks["last7_scope"]["reason"] == "scope_unconfirmed"
