from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import httpx
from fastapi.testclient import TestClient

from direct_module.config import Settings
from direct_module.report_delivery import Delivery, ReportStore, Timer, telegram_send
from direct_module.report_layout import Period, ReportLayout, layout_html
from direct_module.report_preview import Report
from direct_module.web import create_app
from direct_module.yandex_v5 import DailyStatistics

NOW = datetime(2026, 12, 11, 6, 15, tzinfo=UTC)
LAYOUT = {
    "name": "Сводка",
    "theme": "soft",
    "blocks": [
        {"type": "heading", "text": "Кампания"},
        {"type": "metric", "metric": "cost"},
        {"type": "text", "text": "<script>не исполняется</script>"},
        {"type": "metric", "metric": "conversions"},
    ],
}


def make_timer(report_id):
    return Timer(
        name="Утро", report_id=report_id, at=time(9), timezone="Europe/Moscow",
        weekdays=[4], recipient="-100987", enabled=True,
    )


def test_timer_resolves_one_scheduled_instant_and_reports_use_moscow():
    timer = make_timer(1)
    due = timer.occurrence(NOW, NOW - timedelta(hours=2))
    assert due == datetime(2026, 12, 11, 6, tzinfo=UTC)
    assert Period().resolve(due) == (date(2026, 12, 10), date(2026, 12, 10))
    assert timer.occurrence(NOW, NOW) is None
    assert timer.occurrence(NOW + timedelta(hours=24), NOW - timedelta(days=2)) is None
    assert Period(kind="last_days", days=10).resolve(due)[0] == date(2026, 12, 1)


def test_delivery_retry_preserves_layout_and_dates_and_never_resends_uncertain(tmp_path):
    store = ReportStore(tmp_path / "layout.sqlite3")
    layout = ReportLayout.model_validate(LAYOUT)
    report_id = store.save_report(layout, None)["id"]
    timer = make_timer(report_id)
    timer_id = store.save_timer(timer, None, NOW - timedelta(hours=1))["id"]
    rendered = []
    calls = []

    def render(saved, scheduled_at):
        rendered.append((saved.name, scheduled_at))
        return b"png"

    def send(image, recipient):
        calls.append((image, recipient))
        state = ["failed", "sent", "uncertain"][len(calls) - 1]
        return state, None

    delivery = Delivery(store, render, send)
    delivery.tick(NOW)
    failed, = store.list()["runs"]
    assert failed["state"] == "failed"
    store.save_report(layout.model_copy(update={"name": "Новое имя"}), report_id)
    delivery.tick(NOW + timedelta(minutes=1))
    assert len(calls) == 1
    assert delivery.retry(failed["id"])["state"] == "sent"
    assert rendered == [("Сводка", datetime(2026, 12, 11, 6, tzinfo=UTC))] * 2
    assert delivery.run(timer_id, timer, NOW)["id"] == failed["id"]
    assert len(calls) == 2

    next_day = NOW + timedelta(days=1)
    uncertain = delivery.run(timer_id, timer, next_day)
    assert uncertain["state"] == "uncertain"
    assert delivery.retry(uncertain["id"])["attempts"] == 1
    assert delivery.run(timer_id, timer, next_day)["id"] == uncertain["id"]
    assert len(calls) == 3


def test_layout_uses_order_and_only_selected_conversion_goal(monkeypatch, tmp_path):
    def load(_settings, account_id, kind, vat, *, period, goal, transport):
        assert (account_id, goal, vat) == (17, 7, "included")
        row = DailyStatistics(period[0], 2, 1, Decimal("9.00"), {"Conversions_8_AUTO": 100})
        return Report(kind, "Организация", *period, "RUB", vat, NOW, [row])

    monkeypatch.setattr("direct_module.report_layout.load_report", load)
    layout = ReportLayout.model_validate({**LAYOUT, "account_id": 17, "goal": 7, "vat": "included"})
    result = layout_html(layout, NOW, Settings(database=tmp_path / "unused.sqlite3"))
    assert result.index("<h2>Кампания</h2>") < result.index("Расход")
    assert result.index("Расход") < result.index("&lt;script&gt;") < result.index("Конверсии")
    assert "class=\"soft\"" in result and "RUB · с НДС" in result
    assert "<strong>—</strong>" in result and "<strong>100</strong>" not in result


def test_layout_inherits_report_period_and_preserves_explicit_metric_period(tmp_path):
    layout = ReportLayout.model_validate({
        "name": "Прошлая неделя",
        "period": {"kind": "weekly"},
        "blocks": [
            {"type": "metric", "metric": "impressions"},
            {"type": "metric", "metric": "clicks", "period": {"kind": "daily"}},
        ],
    })
    html = layout_html(layout, NOW, Settings(database=tmp_path / "unused.sqlite3"))
    assert "Показы<small>30.11.2026 — 06.12.2026</small>" in html
    assert "Клики<small>10.12.2026</small>" in html


def test_local_editor_saves_timer_and_previews_through_same_renderer(tmp_path, monkeypatch):
    layouts = []
    delivered = []

    def fake_png(layout, scheduled_at, settings, *, transport):
        layouts.append(layout)
        return b"fake-png"

    def fake_send(png, recipient):
        delivered.append((png, recipient))
        return "sent", None

    monkeypatch.setattr("direct_module.web.layout_png", fake_png)
    app = create_app(Settings(database=tmp_path / "test.sqlite3"), report_sender=fake_send)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 40000),
                    headers={"X-Direct-Module": "local-admin"}) as client:
        assert "img-src 'self' blob:" in client.get("/").headers["Content-Security-Policy"]
        prefix = "/api/v1/admin/reporting"
        report = client.post(prefix + "/reports", json=LAYOUT)
        assert report.status_code == 200
        report_id = report.json()["id"]
        assert client.post(prefix + "/preview", json=LAYOUT).content == b"fake-png"
        timer = make_timer(report_id).model_copy(update={"enabled": False})
        saved = client.post(prefix + "/timers", json=timer.model_dump(mode="json"))
        assert saved.status_code == 200
        timer_id = saved.json()["id"]
        path = f"{prefix}/timers/{timer_id}/send"
        assert client.post(path).json()["state"] == "sent"
        assert client.post(path).json()["attempts"] == 1
        catalog = client.get(prefix).json()
        assert catalog["reports"][0]["blocks"][2]["text"] == LAYOUT["blocks"][2]["text"]
        assert catalog["timers"][0]["enabled"] is False
        assert "recipient" not in catalog["runs"][0]
    assert layouts[0] == layouts[1]
    assert delivered == [(b"fake-png", timer.recipient)]


def test_telegram_sender_classifies_confirmed_failure_and_timeout(monkeypatch):
    monkeypatch.setenv("DIRECT_MODULE_TELEGRAM_BOT_TOKEN", "1:synthetic")
    client = httpx.Client
    statuses = iter([("success", 200), ("failed", 403), ("timeout", None)])

    def send(request):
        mode, code = next(statuses)
        assert request.url.host == "api.telegram.org"
        assert request.url.path.endswith("/sendPhoto")
        image_in_request = b"synthetic-image" in request.read()
        assert image_in_request
        if mode == "timeout":
            raise httpx.ReadTimeout("response lost", request=request)
        return httpx.Response(code, json={"ok": mode == "success"})

    monkeypatch.setattr(
        "direct_module.report_delivery.httpx.Client",
        lambda **options: client(transport=httpx.MockTransport(send), **options),
    )
    png = b"synthetic-image"
    assert telegram_send(png, "-100987")[0] == "sent"
    assert telegram_send(png, "-100987")[0] == "failed"
    assert telegram_send(png, "-100987")[0] == "uncertain"
