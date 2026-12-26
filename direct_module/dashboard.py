"""Synthetic dashboard data and export for Issue #13."""

import json
from dataclasses import replace
from datetime import datetime
from functools import lru_cache
from html import escape
from pathlib import Path
from secrets import token_urlsafe
from typing import Literal

from pydantic import Field, model_validator

from .report_layout import ReportLayout, data_plan
from .report_preview import MOSCOW, demo_report, render_png
from .report_snapshot import capture
from .schemas import Input

STATIC = Path(__file__).parent / "static"
ASSETS = {
    "style.css": "text/css",
    "dashboard.css": "text/css",
    "vendor/gridstack/gridstack.min.css": "text/css",
    "vendor/gridstack/gridstack-all.js": "application/javascript",
    "vendor/echarts/echarts.simple.min.js": "application/javascript",
    "dashboard.js": "application/javascript",
}
type Revision = Literal["demo-v1-a", "demo-v1-b"]


class Widget(Input):
    id: Literal["kpi", "text", "chart", "table"]
    x: int = Field(ge=0, le=11, strict=True)
    y: int = Field(ge=0, le=28, strict=True)
    w: int = Field(ge=1, le=12, strict=True)
    h: int = Field(ge=3, le=9, strict=True)


class DashboardExport(Input):
    version: Literal[1]
    revision: Revision
    width: Literal[390, 1440]
    widgets: list[Widget] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def validate_grid(self):
        columns = 2 if self.width == 390 else 12
        if len({item.id for item in self.widgets}) != 4:
            raise ValueError("В раскладке нужны четыре разных блока.")
        cells = set()
        for item in self.widgets:
            if item.id == "table" and item.h < 7:
                raise ValueError("Для дневной таблицы требуется семь строк сетки.")
            if item.x + item.w > columns or item.y + item.h > 32:
                raise ValueError("Блок выходит за границы холста.")
            area = {(x, y) for x in range(item.x, item.x + item.w)
                    for y in range(item.y, item.y + item.h)}
            if area & cells:
                raise ValueError("Блоки перекрываются.")
            cells.update(area)
        return self


@lru_cache(maxsize=2)
def demo_snapshot(revision: Revision):
    # A fixed clock and versioned fixtures make frozen exports portable across restarts.
    layout = ReportLayout.model_validate({
        "name": "Демонстрационный дашборд",
        "period": {"kind": "weekly"},
        "blocks": [{"type": "metric", "metric": "clicks"}],
    })
    now = datetime(2026, 12, 28, 12, tzinfo=MOSCOW)
    plan = data_plan(layout, now)

    def fetch(window):
        report = demo_report("weekly", plan.as_of)
        if revision == "demo-v1-b":
            return replace(report, rows=[replace(row, clicks=row.clicks + 12) for row in report.rows])
        return report

    return replace(capture(plan, fetch), id=revision)


def demo_payload(revision: Revision):
    snapshot = demo_snapshot(revision)
    report = snapshot.report(snapshot.plan.primary)
    return {
        "id": snapshot.id,
        "version": snapshot.version,
        "from": report.start.isoformat(),
        "to": report.end.isoformat(),
        "timezone": snapshot.plan.timezone,
        "rows": [{"day": row.day.isoformat(), "clicks": row.clicks} for row in report.rows],
    }


def dashboard_page():
    nonce = token_urlsafe()
    html = (STATIC / "dashboard.html").read_text(encoding="utf-8").replace("__STYLE_NONCE__", nonce)
    return html, nonce


def export_dashboard(data: DashboardExport, chromium_path: str | None):
    origin = "https://dashboard.invalid"
    html, _ = dashboard_page()
    state = json.dumps({"snapshot": demo_payload(data.revision), "layout": data.model_dump()})
    html = html.replace('data-mode="live"', 'data-mode="export"')
    html = html.replace("</head>", f'<meta name="export-state" content="{escape(state, quote=True)}"></head>')
    html = html.replace('"/static/', f'"{origin}/static/')
    assets = {f"{origin}/static/{name}": (mime, (STATIC / name).read_bytes())
              for name, mime in ASSETS.items()}
    return render_png(html, chromium_path, width=data.width, assets=assets, ready="[data-ready]")
