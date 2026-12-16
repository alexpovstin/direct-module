from datetime import date, datetime
from decimal import Decimal

from direct_module.report_preview import MOSCOW, Report, build_html, demo_report, report_period
from direct_module.yandex_v5 import DailyStatistics


def test_report_periods_use_completed_calendar_days():
    today = date(2026, 12, 8)
    assert report_period(today, "daily") == (date(2026, 12, 7),) * 2
    assert report_period(today, "weekly") == (date(2026, 11, 30), date(2026, 12, 6))


def test_report_marks_missing_days_and_escapes_organization():
    start, end = date(2026, 11, 30), date(2026, 12, 6)
    report = Report(
        "weekly", "<script>unsafe</script>", start, end, "RUB", "included",
        datetime(2026, 12, 8, 8, tzinfo=MOSCOW), [DailyStatistics(end, 0, 0, Decimal("0"), {})],
        account_login="shop<&>",
    )
    html = build_html(report)
    assert "<script>" not in html
    assert "&lt;script&gt;unsafe&lt;/script&gt;" in html
    assert "Аккаунт · shop&lt;&amp;&gt;" in html
    assert "30.11.2026 — 06.12.2026 · RUB · с НДС" in html
    assert html.count("<strong>—</strong>") == 3
    assert "<td>06.12</td><td>0</td><td>0</td><td>0,00</td>" in html


def test_complete_demo_displays_totals_and_data_source():
    report = demo_report("daily", datetime(2026, 12, 8, 8, tzinfo=MOSCOW))
    html = build_html(report)
    assert "Демонстрационные данные" in html
    assert "Аккаунт · Демо-аккаунт" in html
    assert "07.12.2026 · RUB · без НДС" in html
    assert "<strong>41</strong>" in html
    assert "не получен" not in html
