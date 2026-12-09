import json
import sys
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, func, select
from test_statistics_workflow import LOGIN, TOKEN, save_account

from direct_module import history_cli
from direct_module.db import open_engine, transaction
from direct_module.errors import ModuleError
from direct_module.history import history_status, sync_history
from direct_module.models import (
    Account,
    Connection,
    DailyAccountStat,
    DailyGoalConversion,
    HistoryProfile,
    Permission,
)
from direct_module.secrets import EncryptedSecrets
from direct_module.yandex_common import YandexTransport
from direct_module.yandex_v5 import DirectV5, report_days

TODAY = date(2026, 12, 9)
YESTERDAY = TODAY - timedelta(days=1)


class Reports:
    def __init__(self, goals=(7,)):
        self.goals = goals
        self.windows = []
        self.missing = set()
        self.empty_conversion_days = set()
        self.cost = 1_234_567
        self.conversions = 0
        self.fail_start = None

    def __call__(self, request):
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.headers["Client-Login"] == LOGIN
        if request.url.path.endswith("/clients"):
            return httpx.Response(200, json={"result": {"Clients": [{
                "Login": LOGIN, "ClientId": 21, "Currency": "RUB", "Type": "SUBCLIENT",
            }]}})
        assert request.url.path.endswith("/reports")
        params = json.loads(request.content)["params"]
        start = date.fromisoformat(params["SelectionCriteria"]["DateFrom"])
        end = date.fromisoformat(params["SelectionCriteria"]["DateTo"])
        assert params["Goals"] == list(self.goals)
        assert params["FieldNames"] == ["Date", "Impressions", "Clicks", "Cost", "Conversions"]
        model, = params["AttributionModels"]
        self.windows.append((start, end, model, params["IncludeVAT"]))
        if start == self.fail_start:
            raise httpx.ConnectError("synthetic transport failure", request=request)
        columns = [f"Conversions_{goal}_{model}" for goal in self.goals]
        rows = ["\t".join(["Date", "Impressions", "Clicks", "Cost", *columns])]
        for day in report_days(start, end):
            if day not in self.missing:
                conversions = [str(self.conversions)] * len(self.goals)
                if day in self.empty_conversion_days:
                    conversions[0] = "--"
                rows.append("\t".join([str(day), "140", "9", str(self.cost), *conversions]))
        return httpx.Response(200, text="\n".join(rows) + "\n")


@pytest.fixture
def local_history(tmp_path):
    key = Fernet.generate_key().decode()
    db = tmp_path / "synthetic history.sqlite3"
    save_account(db, key, "agency")
    engine = open_engine(db)
    try:
        yield engine, EncryptedSecrets(key)
    finally:
        engine.dispose()


def load(local_history, reports, *, today=TODAY, **settings):
    engine, secrets = local_history
    with httpx.Client(transport=httpx.MockTransport(reports)) as http:
        return sync_history(engine, secrets, DirectV5(YandexTransport(http)), 1, today=today, **settings)


def status(local_history, *, day=None, account_id=1):
    engine, _ = local_history
    with transaction(engine) as session:
        return history_status(session, account_id, day=day)


def test_first_import_and_seven_day_refresh_replace_rows(local_history):
    reports = Reports()
    result = load(local_history, reports, goals=(7,), vat="included")
    assert result["received_days"] == result["checked_days"] == 30
    assert [(end - start).days + 1 for start, end, _, _ in reports.windows] == [7, 7, 7, 7, 2]
    assert reports.windows[0][0] == TODAY - timedelta(days=30)
    assert reports.windows[-1][1] == YESTERDAY
    assert all((model, vat) == ("AUTO", "YES") for _, _, model, vat in reports.windows)
    before = status(local_history, day=YESTERDAY)
    assert before["complete_days"] == 30
    conversion, = before["day"]["conversions"]
    assert conversion["goal"] == 7 and conversion["value"] == 0 and conversion["complete"]
    assert conversion["checked_at"] == result["checked_at"]
    assert before["day"]["statistics"]["cost"] == "1.234567"

    reports.windows.clear()
    reports.cost = 9_876_543
    reports.conversions = 4
    result = load(local_history, reports)
    assert result["checked_days"] == 7
    assert reports.windows == [(TODAY - timedelta(days=7), YESTERDAY, "AUTO", "YES")]
    refreshed = status(local_history, day=YESTERDAY)
    assert refreshed["complete_days"] == 30
    assert refreshed["day"]["statistics"]["cost"] == "9.876543"
    assert refreshed["day"]["conversions"][0]["value"] == 4
    engine, _ = local_history
    with transaction(engine) as session:
        assert session.scalar(select(func.count()).select_from(DailyAccountStat)) == 30
        assert session.scalar(select(func.count()).select_from(DailyGoalConversion)) == 30


def test_gaps_and_missed_days_are_recovered_on_next_manual_refresh(local_history):
    old_gap = TODAY - timedelta(days=20)
    reports = Reports()
    reports.missing = {old_gap}
    result = load(local_history, reports, goals=(7,), vat="included")
    assert result["missing_days"] == [old_gap.isoformat()]
    incomplete = status(local_history, day=old_gap)
    assert incomplete["last_success_at"] is None
    assert incomplete["day"]["statistics"]["cost"] is None
    conversion, = incomplete["day"]["conversions"]
    assert conversion["value"] is None and not conversion["complete"]

    reports.missing.clear()
    reports.windows.clear()
    later = TODAY + timedelta(days=11)
    result = load(local_history, reports, today=later)
    assert result["checked_days"] == 12
    assert reports.windows[0][:2] == (old_gap, old_gap)
    assert reports.windows[1][0] == TODAY
    assert reports.windows[-1][1] == later - timedelta(days=1)
    assert status(local_history)["complete_days"] == 41


def test_coverage_distinguishes_empty_conversions_from_absent_report_rows(local_history):
    no_conversion = TODAY - timedelta(days=19)
    no_row = TODAY - timedelta(days=10)
    reports = Reports(goals=(7, 11))
    reports.empty_conversion_days = {no_conversion, YESTERDAY}
    reports.missing = {no_row}
    result = load(local_history, reports, goals=reports.goals, vat="included")
    saved = status(local_history, day=no_conversion)

    assert result["received_days"] == 29
    assert result["not_returned_days"] == [no_row.isoformat()]
    for coverage in (result, saved):
        assert coverage["statistics_complete_days"] == 29
        assert coverage["conversions_complete_days"] == coverage["complete_days"] == 27
        assert coverage["loaded_days"] == 29
        assert coverage["missing_report_days"] == [no_row.isoformat()]
        assert coverage["missing_days"] == [no_conversion.isoformat(), no_row.isoformat(), YESTERDAY.isoformat()]
        assert coverage["missing_details"] == [
            {
                "date": no_conversion.isoformat(), "statistics_complete": True,
                "conversions_complete": False, "conversion_rows_received": True,
            },
            {
                "date": no_row.isoformat(), "statistics_complete": False,
                "conversions_complete": False, "conversion_rows_received": False,
            },
            {
                "date": YESTERDAY.isoformat(), "statistics_complete": True,
                "conversions_complete": False, "conversion_rows_received": True,
            },
        ]
    assert saved["day"]["conversions"][0]["value"] is None
    assert saved["day"]["conversions"][0]["row_received"]
    assert saved["day"]["conversions"][1]["value"] == 0

    reports.windows.clear()
    reports.missing.clear()
    reports.empty_conversion_days.remove(YESTERDAY)
    reports.conversions = 3
    refresh = load(local_history, reports)
    assert refresh["checked_days"] == 8
    assert [window[:2] for window in reports.windows] == [
        (no_row, no_row), (TODAY - timedelta(days=7), YESTERDAY),
    ]
    saved = status(local_history, day=YESTERDAY)
    assert saved["loaded_days"] == 30
    assert saved["missing_report_days"] == []
    assert saved["missing_days"] == [no_conversion.isoformat()]
    assert saved["day"]["conversions"][0]["value"] == 3

    reports.empty_conversion_days.clear()
    load(local_history, reports, period=(no_conversion, no_conversion))
    assert status(local_history)["complete_days"] == 30


def test_check_goals_compares_one_day_without_changing_history(local_history, monkeypatch, capsys):
    reports = Reports()
    load(local_history, reports, goals=(7,), vat="excluded", attribution="AUTO")
    engine, secrets = local_history
    database = Path(engine.url.database)
    original = database.read_bytes()
    day = (TODAY - timedelta(days=8)).isoformat()
    requested = []

    def report(request):
        if request.url.path.endswith("/clients"):
            return reports(request)
        assert request.url.path.endswith("/reports")
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.headers["Client-Login"] == LOGIN
        params = json.loads(request.content)["params"]
        requested.append(params["SelectionCriteria"])
        assert params["Goals"] == [7, 11, 12]
        assert params["AttributionModels"] == ["AUTO"]
        assert params["IncludeVAT"] == "NO"
        return httpx.Response(200, text=(
            "Date\tImpressions\tClicks\tCost\tConversions_11_AUTO\tConversions_7_AUTO\tConversions_12_AUTO\n"
            f"{day}\t140\t9\t1234567\t4\t--\t0\n"
        ))

    monkeypatch.setenv("DIRECT_MODULE_DB", str(database))
    monkeypatch.delenv("DIRECT_MODULE_API_KEY", raising=False)
    monkeypatch.setattr("direct_module.history.direct_today", lambda: TODAY)
    monkeypatch.setattr(history_cli, "EncryptedSecrets", lambda _key: secrets)
    monkeypatch.setattr(
        history_cli.httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(report)),
    )
    monkeypatch.setattr(sys, "argv", [
        "history_cli", "check-goals", "--account", "1", "--date", day,
        "--expect", "7=0", "--expect", "11=4", "--expect", "12=1",
    ])

    assert history_cli.main() == 0
    assert requested == [{"DateFrom": day, "DateTo": day}]
    assert json.loads(capsys.readouterr().out) == {
        "date": day,
        "attribution": "AUTO",
        "checks": [
            {"position": 1, "result": "missing_value"},
            {"position": 2, "result": "match"},
            {"position": 3, "result": "different_value"},
        ],
    }
    assert database.read_bytes() == original


def test_sparse_refresh_keeps_a_previous_value_and_marks_the_day_incomplete(local_history):
    reports = Reports()
    reports.conversions = 3
    load(local_history, reports, goals=(7,), vat="included")
    before = status(local_history)
    reports.missing = {YESTERDAY}
    result = load(local_history, reports)
    assert result["missing_days"] == [YESTERDAY.isoformat()]
    last = status(local_history, day=YESTERDAY)
    assert last["last_success_at"] == before["last_success_at"]
    assert last["complete_days"] == 29
    assert last["day"]["statistics"]["cost"] == "1.234567"
    assert not last["day"]["statistics"]["complete"]
    conversion, = last["day"]["conversions"]
    assert conversion["value"] == 3 and not conversion["complete"]
    assert conversion["row_received"] is False

    reports.missing.clear()
    reports.empty_conversion_days = {YESTERDAY}
    result = load(local_history, reports)
    assert result["missing_report_days"] == []
    last = status(local_history, day=YESTERDAY)
    conversion, = last["day"]["conversions"]
    assert conversion["value"] == 3 and not conversion["complete"]
    assert conversion["row_received"] is True


def test_failure_mid_backfill_leaves_history_intact(local_history):
    reports = Reports()
    load(local_history, reports, goals=(7,), vat="included")
    old_day = TODAY - timedelta(days=30)
    before = status(local_history, day=old_day)
    reports.cost = 7_000_000
    reports.fail_start = TODAY - timedelta(days=23)
    with pytest.raises(ModuleError, match="Не удалось связаться") as error:
        load(local_history, reports, period=(old_day, YESTERDAY))
    assert error.value.code == "yandex_unreachable"
    assert status(local_history, day=old_day) == before

    reports.fail_start = None
    load(local_history, reports, period=(old_day, YESTERDAY))
    assert status(local_history, day=old_day)["day"]["statistics"]["cost"] == "7"


def test_changes_of_vat_and_attribution_preserve_prior_slices(local_history):
    reports = Reports()
    load(local_history, reports, goals=(7,), vat="included")
    reports.missing = {YESTERDAY}
    incomplete = load(local_history, reports, attribution="LC", vat="excluded")
    assert not incomplete["active"]
    assert status(local_history)["attribution"] == "AUTO"
    assert status(local_history)["vat"] == "included"

    reports.missing.clear()
    reports.conversions = 2
    assert load(local_history, reports, attribution="LC", vat="excluded")["active"]
    assert status(local_history)["attribution"] == "LC"
    assert status(local_history)["vat"] == "excluded"
    engine, _ = local_history
    with transaction(engine) as session:
        versions = session.scalars(
            select(DailyGoalConversion).where(DailyGoalConversion.day == YESTERDAY),
        ).all()
        assert {(row.attribution, row.vat, row.conversions) for row in versions} == {
            ("AUTO", "included", 0), ("LC", "excluded", 2),
        }


def test_overlapping_import_cannot_write_after_a_newer_commit(local_history):
    initial = Reports()
    load(local_history, initial, goals=(7,), vat="included")
    newer = Reports()
    newer.cost = 2_500_000

    def overlap(request):
        if request.url.path.endswith("/reports"):
            load(local_history, newer)
        return initial(request)

    with pytest.raises(ModuleError) as error:
        load(local_history, overlap)
    assert error.value.code == "history_changed"
    assert status(local_history, day=YESTERDAY)["day"]["statistics"]["cost"] == "2.5"
    engine, _ = local_history
    with transaction(engine) as session:
        assert session.get(HistoryProfile, 21).revision == 2


def test_same_advertiser_history_is_available_under_a_second_authorized_connection(local_history):
    load(local_history, Reports(), goals=(7,), vat="included")
    engine, secrets = local_history
    with transaction(engine) as session:
        connection = Connection(
            name="Second synthetic connection", kind="agency", token_ciphertext=secrets.encrypt(TOKEN),
        )
        session.add(connection)
        session.flush()
        account = Account(
            login=LOGIN, yandex_client_id=21, route="agency", connection_id=connection.id,
        )
        session.add(account)
        session.flush()
        session.add(Permission(principal="local", operation="get_spending", target_id=account.id))
        account_id = account.id
    assert status(local_history, account_id=account_id) == status(local_history)


def test_history_requires_local_account_permission_before_requesting_api(local_history):
    engine, _ = local_history
    with transaction(engine) as session:
        session.execute(delete(Permission))

    def forbidden_request(_request):
        pytest.fail("A denied account should never make a Yandex request.")

    with pytest.raises(ModuleError) as error:
        load(local_history, forbidden_request, goals=(7,), vat="included")
    assert error.value.code == "permission_denied"
    with pytest.raises(ModuleError) as error:
        status(local_history)
    assert error.value.code == "permission_denied"
