"""The layout may move, but reading a frozen snapshot must not access Direct."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from direct_module.config import Settings
from direct_module.errors import ModuleError
from direct_module.report_layout import (
    Period,
    ReportLayout,
    data_plan,
    load_snapshot,
    snapshot_html,
    snapshot_png,
)
from direct_module.report_preview import Report
from direct_module.report_snapshot import capture
from direct_module.yandex_v5 import DailyStatistics

# Just after midnight in Moscow.
NOW = datetime(2026, 12, 10, 21, 1, tzinfo=UTC)
DAY = date(2026, 12, 10)


def sample():
    return ReportLayout.model_validate({
        "name": "Проверка", "account_id": 17, "goal": 7,
        "blocks": [
            {"type": "metric", "metric": "cost", "comparison": "day"},
            {"type": "metric", "metric": "conversions", "comparison": "day"},
            {"type": "metric", "metric": "clicks", "period": {"kind": "previous_day"}},
        ],
    })


def test_snapshot_detaches_sources_reuses_windows_and_redraws_without_io(tmp_path, monkeypatch):
    source = {"Conversions_7_AUTO": 12}
    calls = []
    rows = []

    def read(settings, account, kind, vat, *, period, goal, transport):
        calls.append(period)
        assert (account, goal, vat) == (17, 7, "excluded")
        rows.clear()
        rows.append(DailyStatistics(period[0], 100, 40, Decimal("2.10"), source))
        return Report(kind, "А", *period, "RUB", vat, NOW, rows, account_login="demo", organization_id=3)

    monkeypatch.setattr("direct_module.report_layout.load_report", read)
    monkeypatch.setattr("direct_module.report_layout.render_png", lambda html, path: html.encode())
    settings = Settings(database=tmp_path / "unused.sqlite3")
    layout = sample()
    plan = data_plan(layout, NOW)
    assert not calls and plan.primary == (DAY, DAY)
    assert plan.attribution == "AUTO" and plan.timezone == "Europe/Moscow"
    snap = load_snapshot(plan, settings)
    assert tuple(calls) == plan.windows and len(calls) == 2
    assert snap.version == plan.version == 1
    first = snapshot_html(layout, snap)
    assert "<strong>12</strong>" in first
    source["Conversions_7_AUTO"] = 999
    rows.clear()
    with pytest.raises(FrozenInstanceError):
        snap.plan.account_id = 88
    with pytest.raises(TypeError):
        snap.reports[0].rows[0].conversions["Conversions_7_AUTO"] = 88
    assert snapshot_png(layout, snap) == first.encode()
    reordered = layout.model_copy(update={"blocks": layout.blocks[::-1], "theme": "soft", "columns": 1})
    second = snapshot_html(reordered, snap)
    assert second.index("Клики") < second.index("Расход") and "<strong>12</strong>" in second
    for change in ({"account_id": 18}, {"goal": 9}, {"vat": "included"}, {"period": Period(kind="weekly")}):
        with pytest.raises(ModuleError, match="snapshot_mismatch"):
            snapshot_png(layout.model_copy(update=change), snap)
    assert len(calls) == 2
    updated = load_snapshot(plan, settings)
    assert updated.id != snap.id and "<strong>999</strong>" in snapshot_html(layout, updated)
    assert first == snapshot_html(layout, snap)
    assert not settings.database.exists()


def test_snapshot_rejects_mixed_sources_and_reports_coverage():
    layout = sample()
    plan = data_plan(layout, NOW)

    def fetch(period):
        rows = [DailyStatistics(DAY, 0, 0, Decimal(0), {})] if period == plan.primary else []
        return Report("daily", "А", *period, "RUB", plan.vat, NOW, rows, organization_id=1)

    snapshot = capture(plan, fetch)
    primary, reference = snapshot.coverage
    assert primary.missing_goal == (DAY,) and not primary.incomplete_traffic
    assert reference.missing_days == (date(2026, 12, 9),)
    html = snapshot_html(layout, snapshot)
    assert "<strong>0,00</strong>" in html and "<strong>—</strong>" in html
    for change in ({"organization_id": 2}, {"currency": "EUR"}, {"account_login": "other"}):
        with pytest.raises(ModuleError):
            capture(plan, lambda period: fetch(period) if period == plan.primary else replace(fetch(period), **change))
