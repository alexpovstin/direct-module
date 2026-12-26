"""Saved report layouts and the common PNG rendering path."""

import os
from dataclasses import replace
from datetime import date, datetime, timedelta
from html import escape
from typing import Annotated, Literal

import httpx
from pydantic import Field, PositiveInt, model_validator

from .config import Settings
from .errors import ModuleError
from .report_preview import (
    METRICS,
    MOSCOW,
    Report,
    build_html,
    demo_report,
    load_report,
    render_png,
    report_period,
    report_value,
)
from .report_snapshot import DataPlan, ReportSnapshot, Window, capture
from .schemas import Input, Name, Vat
from .yandex_v5 import report_days

Metric = Literal["impressions", "clicks", "cost", "conversions"]
LABELS = {**METRICS, "conversions": "Конверсии"}


class Period(Input):
    kind: Literal["daily", "previous_day", "weekly", "last_days", "fixed"] = "daily"
    days: int = Field(default=7, ge=1, le=31)
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def check_range(self):
        if self.kind == "fixed" and (
            self.start is None or self.end is None or not 0 <= (self.end - self.start).days < 31
        ):
            raise ValueError("Укажите фиксированный период до 31 дня.")
        return self

    def resolve(self, as_of: datetime) -> tuple[date, date]:
        today = as_of.astimezone(MOSCOW).date()
        if self.kind == "fixed":
            if self.end >= today:
                raise ModuleError("period_not_completed", "Выберите завершённый период по Москве.")
            return self.start, self.end
        if self.kind == "previous_day":
            return report_period(today - timedelta(days=1), "daily")
        if self.kind == "last_days":
            return today - timedelta(days=self.days), today - timedelta(days=1)
        return report_period(today, self.kind)


class TextBlock(Input):
    type: Literal["heading", "text"]
    text: str = Field(min_length=1, max_length=400)


class MetricBlock(Input):
    type: Literal["metric"]
    metric: Metric
    period: Period | None = None
    comparison: Literal["none", "day", "week"] = "none"


Block = Annotated[TextBlock | MetricBlock, Field(discriminator="type")]


class ReportLayout(Input):
    version: Literal[1] = 1
    name: Name
    account_id: PositiveInt | None = None
    goal: PositiveInt | None = None
    vat: Vat = "excluded"
    period: Period = Field(default_factory=Period)
    columns: Literal[1, 2] = 2
    theme: Literal["light", "soft"] = "light"
    blocks: list[Block] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def check_goal(self):
        if self.account_id and not self.goal and any(
            isinstance(block, MetricBlock) and block.metric == "conversions" for block in self.blocks
        ):
            raise ValueError("Укажите одну цель для блока конверсий с атрибуцией AUTO.")
        return self


def metric_total(report: Report, metric: Metric, goal: int | None):
    by_day = {row.day: row for row in report.rows}
    values = []
    for day in report_days(report.start, report.end):
        row = by_day.get(day)
        if row is None:
            return None
        if metric == "conversions":
            value = row.conversions.get("demo" if report.demo else f"Conversions_{goal}_AUTO")
        else:
            value = getattr(row, metric)
        if value is None:
            return None
        values.append(value)
    return sum(values)


def reference_window(period: Window, comparison: str) -> Window:
    offset = timedelta(days=1 if comparison == "day" else 7)
    return period[0] - offset, period[1] - offset


def data_plan(layout: ReportLayout, scheduled_at: datetime) -> DataPlan:
    if scheduled_at.utcoffset() is None:
        raise ModuleError("snapshot_timezone", "Для снимка требуется время с часовым поясом.")
    primary = layout.period.resolve(scheduled_at)
    windows = {primary}
    for block in layout.blocks:
        if isinstance(block, MetricBlock):
            period = (block.period or layout.period).resolve(scheduled_at)
            windows.add(period)
            if block.comparison != "none":
                windows.add(reference_window(period, block.comparison))
    return DataPlan(
        as_of=scheduled_at, account_id=layout.account_id, vat=layout.vat, goal=layout.goal,
        attribution="AUTO" if layout.goal and layout.account_id else None,
        primary=primary, windows=(primary, *sorted(windows - {primary})),
    )


def load_snapshot(plan: DataPlan, settings: Settings, *, transport=None) -> ReportSnapshot:
    def fetch(period: Window) -> Report:
        if plan.account_id:
            return load_report(
                settings, plan.account_id, "daily", plan.vat, period=period,
                goal=plan.goal, transport=transport,
            )
        start, end = period
        demo = demo_report("daily", plan.as_of.astimezone(MOSCOW))
        rows = [
            replace(demo.rows[0], day=day, conversions={"demo": 3})
            for day in report_days(start, end)
        ]
        return replace(demo, start=start, end=end, rows=rows, vat=plan.vat)

    return capture(plan, fetch)


def snapshot_html(layout: ReportLayout, snapshot: ReportSnapshot) -> str:
    scheduled_at = snapshot.plan.as_of
    if data_plan(layout, scheduled_at) != snapshot.plan:
        raise ModuleError("snapshot_mismatch", "Данные не соответствуют макету. Обновите снимок.", 409)
    primary = snapshot.report(snapshot.plan.primary)
    html = []
    missing = False
    for block in layout.blocks:
        if isinstance(block, TextBlock):
            tag = "h2" if block.type == "heading" else "p"
            html.append(f'<div class="report-block"><{tag}>{escape(block.text)}</{tag}></div>')
            continue
        period = (block.period or layout.period).resolve(scheduled_at)
        report = snapshot.report(period)
        value = metric_total(report, block.metric, layout.goal)
        missing |= value is None
        start, end = period
        label = f"{start:%d.%m.%Y}" if start == end else f"{start:%d.%m.%Y} — {end:%d.%m.%Y}"
        delta = ""
        if block.comparison != "none":
            reference = snapshot.report(reference_window(period, block.comparison))
            previous = metric_total(reference, block.metric, layout.goal)
            if value is not None and previous is not None and reference.currency == report.currency:
                difference = value - previous
                percent = f"{difference / previous:+.1%}" if previous else "—"
                delta = (f"<small>Сравнение с {reference.start:%d.%m}: "
                         f"{report_value(difference)} · {percent}</small>")
            else:
                delta = "<small>Сравнение: —</small>"
                missing = True
        html.append(
            f'<div class="metric">{LABELS[block.metric]}<small>{label}</small>'
            f'<strong>{report_value(value)}</strong>{delta}</div>'
        )
    return build_html(
        primary, title=layout.name, content='<div class="metrics">' + "".join(html) + "</div>",
        columns_count=layout.columns, theme=layout.theme, missing_values=missing,
    )


def snapshot_png(layout: ReportLayout, snapshot: ReportSnapshot) -> bytes:
    return render_png(snapshot_html(layout, snapshot), os.getenv("DIRECT_MODULE_CHROMIUM_PATH"))


def layout_html(
    layout: ReportLayout, scheduled_at: datetime, settings: Settings,
    *, transport: httpx.BaseTransport | None = None,
) -> str:
    snapshot = load_snapshot(data_plan(layout, scheduled_at), settings, transport=transport)
    return snapshot_html(layout, snapshot)


def layout_png(layout, scheduled_at, settings, *, transport=None):
    snapshot = load_snapshot(data_plan(layout, scheduled_at), settings, transport=transport)
    return snapshot_png(layout, snapshot)
