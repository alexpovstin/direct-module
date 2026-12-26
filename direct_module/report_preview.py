"""Generate a local PNG preview for one organization's advertising account."""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path
from string import Template
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .catalog import account_credentials, require_grant, require_row
from .config import Settings
from .db import open_engine
from .errors import ModuleError
from .models import Account, Connection, Organization
from .schemas import ReportMetric
from .secrets import EncryptedSecrets
from .yandex_common import YandexTransport
from .yandex_v5 import DailyStatistics, DirectV5, report_days

MOSCOW = ZoneInfo("Europe/Moscow")
TITLES = {"daily": "Ежедневная сводка", "weekly": "Недельный отчёт"}
VAT_LABELS = {"included": "с НДС", "excluded": "без НДС"}
METRICS = {"impressions": "Показы", "clicks": "Клики", "cost": "Расход"}
CHROMIUM_INSTALL_COMMAND = "uv run --locked --extra reports playwright install chromium"


@dataclass(frozen=True)
class Report:
    kind: str
    organization: str
    start: date
    end: date
    currency: str
    vat: str
    generated_at: datetime
    rows: Sequence[DailyStatistics]
    demo: bool = False
    account_login: str | None = None
    organization_id: int | None = None


def report_period(today: date, kind: str) -> tuple[date, date]:
    if kind == "daily":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    monday = today - timedelta(days=today.weekday())
    return monday - timedelta(days=7), monday - timedelta(days=1)


def report_value(value: Decimal | int | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, Decimal):
        return f"{value:,.2f}".replace(",", " ").replace(".", ",")
    return f"{value:,}".replace(",", " ")


def build_html(
    report: Report, selected: list[ReportMetric] | None = None, *,
    title: str | None = None, content: str | None = None, columns_count: int | None = None,
    theme: str = "light", missing_values: bool = False,
) -> str:
    template = Template((Path(__file__).parent / "templates" / "report.html").read_text(
        encoding="utf-8"
    ))
    days = list(report_days(report.start, report.end))
    by_day = {row.day: row for row in report.rows}
    labels = {key: label for key, label in METRICS.items() if selected is None or key in selected}
    columns = {key: [getattr(by_day.get(day), key, None) for day in days] for key in labels}
    metrics = []
    for metric, label in labels.items():
        values = columns[metric]
        total = None if any(value is None for value in values) else sum(values)
        metrics.append(f'<div class="metric">{label}<strong>{report_value(total)}</strong></div>')
    rows = []
    for index, day in enumerate(days):
        cells = [f"{day:%d.%m}", *(report_value(values[index]) for values in columns.values())]
        rows.append("<tr>" + "".join(f"<td>{value}</td>" for value in cells) + "</tr>")
    missing = any(value is None for values in columns.values() for value in values)
    period = report.start.strftime("%d.%m.%Y")
    if report.start != report.end:
        period += f" — {report.end:%d.%m.%Y}"
    if content is None:
        headers = "".join(f"<th>{label}</th>" for label in labels.values())
        content = (
            f'<div class="metrics">{"".join(metrics)}</div>'
            '<table aria-label="Статистика по дням">'
            f'<thead><tr><th>Дата</th>{headers}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
        )
    return template.substitute(
        title=escape(title or TITLES[report.kind]),
        organization=escape(report.organization),
        account=(f'<p class="account">Аккаунт · {escape(report.account_login)}</p>'
                 if report.account_login else ""),
        period=period,
        currency=escape(report.currency),
        vat=VAT_LABELS[report.vat],
        content=content,
        metric_count=columns_count or len(labels),
        theme="soft" if theme == "soft" else "light",
        source="Демонстрационные данные" if report.demo else "Яндекс Директ",
        generated=f"Выгрузка {report.generated_at.astimezone(MOSCOW):%d.%m.%Y %H:%M} МСК",
        missing="<p>— означает, что показатель не получен для даты или всего периода.</p>"
        if (missing if columns_count is None else missing_values) else "",
    )


def demo_report(kind: str, generated_at: datetime) -> Report:
    start, end = report_period(generated_at.astimezone(MOSCOW).date(), kind)
    rows = [
        DailyStatistics(day, 1240 + index * 183, 41 + index * 4, Decimal(760 + index * 94), {})
        for index, day in enumerate(report_days(start, end))
    ]
    return Report(
        kind, "Демо-организация", start, end, "RUB", "excluded", generated_at, rows,
        demo=True, account_login="Демо-аккаунт",
    )


def load_report(
    settings: Settings, account_id: int, kind: str, vat: str,
    *, transport: httpx.BaseTransport | None = None,
    period: tuple[date, date] | None = None, goal: int | None = None,
) -> Report:
    if not settings.database.is_file():
        raise ModuleError("database_missing", "Локальная база Direct Module не найдена.")
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session:
            account = require_row(session, Account, account_id)
            require_grant(session, "local", "get_spending", account.id)
            if account.organization_id is None:
                raise ModuleError("organization_required", "Привяжите аккаунт к организации.")
            name = require_row(session, Organization, account.organization_id).name
            connection = require_row(session, Connection, account.connection_id)
    finally:
        engine.dispose()

    start, end = period or report_period(datetime.now(MOSCOW).date(), kind)
    with httpx.Client(
        transport=transport, timeout=httpx.Timeout(10, connect=5), trust_env=False,
        follow_redirects=False,
    ) as http:
        direct = DirectV5(YandexTransport(http))
        token, info, login = account_credentials(
            EncryptedSecrets(settings.master_key), direct, connection, account,
        )
        if info.currency is None:
            raise ModuleError("report_currency_unknown", "Яндекс не подтвердил валюту отчёта.")
        rows = []
        for first in report_days(start, end):
            if (first - start).days % 7:
                continue
            last = min(first + timedelta(days=6), end)
            try:
                rows.extend(direct.statistics(
                    token, login, first, last, vat, goals=(goal,) if goal else (),
                    attribution="AUTO" if goal else None,
                ))
            except ModuleError as error:
                if not goal or error.code not in {
                    "yandex_error", "invalid_yandex_response", "yandex_access_denied",
                }:
                    raise
                # Preserve other metrics when the selected goal is unavailable.
                rows.extend(direct.statistics(token, login, first, last, vat))
    return Report(
        kind, name, start, end, info.currency, vat, datetime.now(MOSCOW), rows,
        account_login=account.login, organization_id=account.organization_id,
    )


def render_png(
    html: str, chromium_path: str | None, *, width: int = 480,
    assets: dict[str, tuple[str, bytes]] | None = None, ready: str | None = None,
) -> bytes:
    try:
        from playwright.sync_api import Error as BrowserError
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Установите зависимости отчётов и Chromium в PowerShell\n"
            f"{CHROMIUM_INSTALL_COMMAND}"
        ) from None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chromium_path)
            try:
                page = browser.new_page(viewport={"width": width, "height": 320}, device_scale_factor=2)
                def local_assets(route):
                    entry = (assets or {}).get(route.request.url)
                    if entry:
                        mime, body = entry
                        route.fulfill(content_type=mime, body=body)
                    else:
                        route.abort()

                page.route("**/*", local_assets)
                page.set_content(html, wait_until="load")
                if ready:
                    page.locator(ready).wait_for(timeout=5000)
                    page.evaluate("document.fonts.ready")
                return page.locator("main").screenshot(type="png", animations="disabled")
            finally:
                browser.close()
    except BrowserError:
        raise RuntimeError(
            "Не удалось сформировать PNG. Установите Chromium в PowerShell\n"
            f"{CHROMIUM_INSTALL_COMMAND}"
        ) from None


def main() -> int:
    parser = argparse.ArgumentParser(description="Сохранить PNG предпросмотра отчёта")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="синтетические данные")
    source.add_argument("--account", type=int, help="внутренний ID рекламного аккаунта")
    parser.add_argument("--kind", choices=TITLES, required=True)
    parser.add_argument("--vat", choices=VAT_LABELS, help="режим НДС для отчёта аккаунта")
    parser.add_argument("--output", type=Path, required=True, help="путь к новому PNG")
    parser.add_argument("--chromium-path", help="путь к уже установленному Chromium")
    args = parser.parse_args()
    if args.account is not None and (args.account <= 0 or args.vat is None):
        parser.error("Для аккаунта укажите положительный ID и режим --vat.")
    if args.demo and args.vat is not None:
        parser.error("Для демонстрационного отчёта используется режим без НДС.")
    if args.output.suffix.lower() != ".png":
        parser.error("Укажите файл с расширением .png.")
    if args.output.exists():
        parser.error("Этот файл уже существует. Выберите новый путь.")
    try:
        report = (
            demo_report(args.kind, datetime.now(MOSCOW))
            if args.demo else load_report(Settings.from_env(), args.account, args.kind, args.vat)
        )
        image = render_png(build_html(report), args.chromium_path)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as file:
            file.write(image)
    except ModuleError as error:
        print(error.message)
        return 1
    except (OSError, SQLAlchemyError):
        print("Проверьте доступ к локальной базе и путь для сохранения PNG.")
        return 1
    except RuntimeError as error:
        print(error)
        return 1
    print(f"Предпросмотр сохранён в {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
