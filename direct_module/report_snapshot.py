"""Immutable daily data shared by report renderers, independent of editor geometry."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from types import MappingProxyType
from uuid import uuid4

from .errors import ModuleError
from .report_preview import Report
from .yandex_v5 import report_days

type Window = tuple[date, date]


@dataclass(frozen=True, slots=True)
class DataPlan:
    as_of: datetime
    account_id: int | None
    vat: str
    goal: int | None
    attribution: str | None
    primary: Window
    windows: tuple[Window, ...]
    timezone: str = "Europe/Moscow"
    version: int = 1


@dataclass(frozen=True, slots=True)
class Coverage:
    missing_days: tuple[date, ...]
    incomplete_traffic: tuple[date, ...]
    missing_goal: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class ReportSnapshot:
    id: str
    plan: DataPlan
    reports: tuple[Report, ...]
    coverage: tuple[Coverage, ...]
    version: int = 1

    def report(self, window: Window) -> Report:
        return self.reports[self.plan.windows.index(window)]


def capture(plan: DataPlan, fetch: Callable[[Window], Report]) -> ReportSnapshot:
    """Detach nested source containers immediately, before fetching the next interval."""
    reports = []
    coverage = []
    for window in plan.windows:
        source = fetch(window)
        if ((source.start, source.end) != window or source.vat != plan.vat
                or source.demo != (plan.account_id is None)):
            raise ModuleError("snapshot_scope", "Источник вернул другой период или режим данных.", 409)
        if reports:
            first = reports[0]
            if first.currency != source.currency:
                raise ModuleError("report_currency_changed", "Валюта отчёта изменилась во время загрузки.")
            if (source.organization_id, source.organization, source.account_login) != (
                first.organization_id, first.organization, first.account_login,
            ):
                raise ModuleError("snapshot_source", "Во время загрузки изменилась привязка аккаунта.", 409)
        rows = tuple(
            replace(row, conversions=MappingProxyType(dict(row.conversions))) for row in source.rows
        )
        by_day = {row.day: row for row in rows}
        days = tuple(report_days(*window))
        if len(by_day) != len(rows) or by_day.keys() - set(days):
            raise ModuleError("snapshot_dates", "Повтор даты или строка вне периода.", 409)
        goal_key = "demo" if source.demo else f"Conversions_{plan.goal}_{plan.attribution}"
        coverage.append(Coverage(
            missing_days=tuple(day for day in days if day not in by_day),
            incomplete_traffic=tuple(row.day for row in rows
                                     if None in (row.cost, row.impressions, row.clicks)),
            missing_goal=tuple(row.day for row in rows
                               if (source.demo or plan.goal) and row.conversions.get(goal_key) is None),
        ))
        reports.append(replace(source, rows=rows))
    return ReportSnapshot(uuid4().hex, plan, tuple(reports), tuple(coverage))
