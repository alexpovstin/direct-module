"""Opt-in Playwright checks. Run explicitly with the reports extra."""

import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright
from test_module import YandexStub

from direct_module.config import Settings
from direct_module.web import create_app


@pytest.fixture
def local_panel(tmp_path, monkeypatch):
    database = tmp_path / "browser.sqlite3"
    monkeypatch.setenv("DIRECT_MODULE_DB", str(database))
    command.upgrade(Config("alembic.ini"), "head")
    accepted = []

    def fake_send(image, recipient):
        accepted.append(image)
        return "sent", None

    app = create_app(
        Settings(database=database, master_key=Fernet.generate_key().decode()),
        transport=httpx.MockTransport(YandexStub()), report_sender=fake_send,
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv("DIRECT_MODULE_CHROMIUM_PATH"))
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.route("**/*", lambda route: route.continue_()
                           if route.request.url.startswith(origin + "/") else route.abort())
                page.on("dialog", lambda dialog: dialog.accept())
                page.set_default_timeout(10000)
                deadline = time.monotonic() + 10
                while not server.started:
                    assert thread.is_alive() and time.monotonic() < deadline
                    time.sleep(0.02)
                page.goto(origin + "/")
                yield page, accepted
                browser.close()
        finally:
            server.should_exit = True
            thread.join(10)


def test_saved_report_and_frozen_download(local_panel):
    page, accepted = local_panel
    page.get_by_role("link", name="Отчёты", exact=True).click()

    def button(title):
        return page.get_by_role("button", name=title, exact=True)

    title = "Ж" * 200
    page.locator("[name=name]").first.fill(title)
    periods = page.locator("select[name=period]")
    periods.first.select_option("weekly")
    periods.nth(2).select_option("daily")
    button("Сохранить отчёт").click()
    expect(page.locator("[name=saved_report]")).to_have_value("1")
    expect(periods.first).to_have_value("weekly")
    expect(periods.nth(1)).to_have_value("")
    expect(periods.nth(2)).to_have_value("daily")
    for width in (360, 390):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth") == width
    page.locator("[name=name]").nth(1).fill("Отключённый таймер")
    page.locator("[name=at]").fill("09:00")
    page.locator("[name=recipient]").fill("-100987")
    button("Сохранить таймер").click()
    expect(page.locator("[name=timer]")).to_have_value("1")
    button("Предпросмотр макета").click()
    preview = page.locator("img.report-preview-image").first
    expect(preview).to_be_visible(timeout=20000)
    assert preview.evaluate("img => img.naturalWidth") == 960
    download = page.locator("a[download]").first
    with page.expect_download() as event:
        download.click()
    assert event.value.path().read_bytes().startswith(b"\x89PNG")
    periods.first.select_option("daily")
    expect(preview).to_be_hidden()
    assert download.get_attribute("href") is None
    button("Отправить сейчас").click()
    expect(page.get_by_text("Сохраните изменения отчёта и таймера перед отправкой.")).to_be_visible()
    assert not accepted
    page.reload()
    page.locator("[name=saved_report]").select_option("1")
    expect(periods.first).to_have_value("weekly")
    page.locator("[name=timer]").select_option("1")
    button("Предпросмотр макета").click()
    expect(preview).to_be_visible(timeout=20000)
    button("Ниже").first.click()
    expect(preview).to_be_hidden()
    assert download.get_attribute("href") is None
    page.reload()
    page.locator("[name=timer]").select_option("1")
    button("Отправить сейчас").click()
    expect(page.get_by_text("API подтвердил отправку")).to_be_visible(timeout=20000)
    assert len(accepted) == 1 and accepted[0].startswith(b"\x89PNG")


def test_account_transfer_requires_approval_in_panel(local_panel):
    from test_module import TEST_OAUTH

    page, accepted = local_panel

    def click(title):
        page.get_by_role("button", name=title, exact=True).first.click()

    page.get_by_role("link", name="Организации", exact=True).click()
    click("Новая организация")
    page.locator("[name=name]").first.fill("Синтетика А")
    click("Добавить организацию")
    click("Создать подключение")
    token = page.locator("[name=oauth_token]")
    page.locator("form").filter(has=token).locator("[name=name]").fill("Имитатор")
    token.fill(TEST_OAUTH)
    click("Сохранить подключение")
    with page.expect_response("**/permissions/batch"):
        click("Разрешить поиск аккаунтов для подключения")
    click("Проверить и добавить")
    click("Разрешить чтение расходов")
    click("Создать отчёт")
    expect(page.locator("[name=account_id]")).to_have_value("1")
    page.locator("[name=goal]").fill("7")
    click("Сохранить отчёт")
    expect(page.locator("[name=saved_report]")).to_have_value("1")
    page.locator("[name=name]").nth(1).fill("Таймер А")
    page.locator("[name=at]").fill("09:00")
    page.locator("[name=recipient]").fill("-100987")
    click("Сохранить таймер")
    expect(page.locator("[name=timer]")).to_have_value("1")
    # Simulate an account transfer in a second session while this tab stays open.
    response = page.request.post(
        page.url.split("#")[0] + "api/v1/admin/organizations",
        headers={"X-Direct-Module": "local-admin"},
        data={"name": "Синтетика Б", "account_ids": [1]},
    )
    assert response.status == 201
    with page.expect_response("**/timers/1/send") as result:
        click("Отправить сейчас")
    assert result.value.status == 409
    expect(page.get_by_text("Проверьте организацию", exact=False)).to_be_visible()
    page.reload()
    page.locator("[name=timer]").select_option("1")
    expect(page.get_by_text("Отправка заблокирована", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Отправить сейчас")).to_have_count(0)
    assert not accepted


@pytest.mark.parametrize("width", [360, 390])
def test_mobile_account_path(local_panel, width):
    from test_module import TEST_OAUTH

    page, accepted = local_panel
    page.set_viewport_size({"width": width, "height": 844})

    def action(name):
        return page.get_by_role("button", name=name, exact=True).first

    def visible(control):
        expect(control).to_be_visible()
        # Inspect before clicking: Playwright would otherwise scroll the target into view.
        assert control.evaluate("""el => {
            const r = el.getBoundingClientRect();
            const middle = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);
            return r.left >= 0 && r.right <= innerWidth && r.top >= 0 &&
                   r.bottom <= innerHeight && el.contains(middle);
        }"""), control.bounding_box()
        assert page.evaluate("document.documentElement.scrollWidth") == width

    page.get_by_role("link", name="Организации", exact=True).press("Enter")
    action("Новая организация").press("Enter")
    page.locator("[name=name]").first.fill("Учебная организация")
    action("Добавить организацию").press("Enter")
    create = action("Создать подключение")
    expect(create).to_be_focused()
    visible(create)
    page.keyboard.press("Enter")
    name = page.locator(".account-flow input[name=name]")
    expect(name).to_be_focused()
    name.fill("Учебное подключение")
    page.locator("[name=oauth_token]").fill(TEST_OAUTH)
    action("Сохранить подключение").press("Enter")
    expect(page.locator(".account-flow select[name=connection]")).to_be_focused()
    page.keyboard.press("Tab")
    search = action("Разрешить поиск аккаунтов для подключения")
    expect(search).to_be_focused()
    visible(search)
    page.keyboard.press("Space")
    expect(page.locator("[name=login]")).to_be_focused()
    page.keyboard.press("Tab")
    expect(action("Проверить и добавить")).to_be_focused()
    page.keyboard.press("Enter")
    grant = action("Разрешить чтение расходов")
    expect(grant).to_be_focused()
    visible(grant)
    page.route("**/permissions/batch", lambda r: r.fulfill(
        status=403, json={"error": {"code": "permission_denied", "message": "Доступ отклонён."}}
    ), times=1)
    page.keyboard.press("Enter")
    expect(page.get_by_role("alert")).to_have_text("Доступ отклонён.")
    expect(grant).to_be_focused()
    expect(action("Создать отчёт")).to_have_count(0)
    page.keyboard.press("Enter")
    report = action("Создать отчёт")
    expect(report).to_be_focused()
    visible(report)
    page.keyboard.press("Enter")
    expect(page.locator("[name=account_id]")).to_have_value("1")
    visible(page.locator("nav a[aria-current=page]"))
    page.evaluate("scrollTo(0, document.body.scrollHeight)")
    visible(page.locator("nav a[aria-current=page]"))
    page.get_by_role("link", name="Организации", exact=True).press("Enter")
    action("Настроить права").press("Enter")
    expect(page.locator("[name=target_id]")).to_have_value("1")
    visible(page.locator("nav a[aria-current=page]"))
    row = page.locator("tbody tr").filter(has_text="Чтение расходов")
    row.get_by_role("button", name="Отозвать").press("Enter")
    expect(row).to_have_count(0)
    expect(page.locator("[name=target_id]")).to_have_value("1")
    page.get_by_role("link", name="Организации", exact=True).press("Enter")
    expect(grant).to_be_visible()
    visible(grant)
    expect(action("Создать отчёт")).to_have_count(0)
    assert not accepted


def test_frozen_snapshot_png_is_independent_of_source(tmp_path, monkeypatch):
    from datetime import UTC, datetime
    from decimal import Decimal

    from direct_module.report_layout import (
        ReportLayout,
        data_plan,
        load_snapshot,
        snapshot_html,
        snapshot_png,
    )
    from direct_module.report_preview import Report
    from direct_module.yandex_v5 import DailyStatistics

    now = datetime(2026, 12, 10, 21, 1, tzinfo=UTC)
    calls = []
    conversions = {"Conversions_7_AUTO": 42}

    def read(settings, account_id, kind, vat, *, period, goal, transport):
        calls.append(period)
        return Report(kind, "Учебная организация", *period, "RUB", vat, now,
                      [DailyStatistics(period[0], 30, 10, Decimal(8), conversions)],
                      account_login="demo", organization_id=1)

    monkeypatch.setattr("direct_module.report_layout.load_report", read)
    layout = ReportLayout.model_validate({
        "name": "Учебный отчёт", "account_id": 1, "goal": 7,
        "blocks": [{"type": "metric", "metric": "conversions"}],
    })
    settings = Settings(database=tmp_path / "unused.sqlite3")
    plan = data_plan(layout, now)
    frozen = load_snapshot(plan, settings)
    preview = snapshot_png(layout, frozen)
    conversions["Conversions_7_AUTO"] = 123
    assert "<strong>42</strong>" in snapshot_html(layout, frozen)
    assert "10.12.2026" in snapshot_html(layout, frozen)
    assert preview.startswith(b"\x89PNG") and snapshot_png(layout, frozen) == preview
    assert calls == [plan.primary]
    updated = load_snapshot(plan, settings)
    assert "<strong>123</strong>" in snapshot_html(layout, updated)
    assert updated.id != frozen.id and snapshot_png(layout, updated) != preview
    assert calls == [plan.primary, plan.primary]


def test_campaign_mindmap_review(local_panel):
    page, _ = local_panel
    page.set_viewport_size({"width": 1440, "height": 900})
    page.get_by_role("link", name="Карта кампаний").click()
    expect(page.locator(".node")).to_have_count(5)
    expect(page.locator(".node.rsy.actual")).to_have_count(2)
    expect(page.locator(".node.search.plan")).to_have_count(1)
    expect(page.locator('[data-id="root"] .exp')).to_have_count(0)

    def settle_camera():
        page.wait_for_function("cameraRaf === 0")

    def double_node(node):
        page.locator("#fit").click()
        page.locator(f'[data-id="{node}"]').dblclick(delay=25)
        settle_camera()

    page.locator('[data-id="c-0"] .exp').click()
    settle_camera()
    expect(page.locator('[data-id="c-0"] .exp')).to_have_count(0)
    expect(page.locator('[data-id="g-0-0"]')).to_have_count(1)
    double_node("root")
    expect(page.locator(".node")).to_have_count(5)
    double_node("c-0")
    for node in ("g-0-0", "g-0-0-ads", "a-0-0-0", "a-0-0-0-creative"):
        double_node(node)
    page.locator("#fit").click()
    expect(page.locator('[data-id="a-0-0-0-image"] img.node-thumb')).to_have_count(1)
    page.locator('[data-id="a-0-0-0-image"]').click()
    expect(page.locator("#detail")).to_be_visible()
    expect(page.locator("#detail .ad-preview-formats .preview-card")).to_have_count(9)
    expect(page.locator("#detailContent")).to_contain_text("Синтетический")
    page.keyboard.press("Escape")
    page.locator("#home").click()
    settle_camera()
    expect(page.locator(".node")).to_have_count(5)
    page.locator("#importPackage").set_input_files({
        "name": "invalid.json", "mimeType": "application/json",
        "buffer": b'{"schema_version":2}',
    })
    expect(page.locator("#sourceStatus")).to_contain_text("Импорт отклонён")
    expect(page.locator(".node")).to_have_count(5)
    page.locator("#viewFilter").select_option("active")
    expect(page.locator("#filterNote")).to_contain_text("Включённые")
    page.locator("#viewFilter").select_option("missing")
    expect(page.locator("#filterNote")).to_contain_text("Не заполненные")
    page.locator("#viewFilter").select_option("all")
    expect(page.locator("#filterNote")).to_have_text("Все параметры")
    for width in (390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        for _ in range(9):
            page.locator("#minus").click()
        assert page.evaluate("scale >= minimumScale() - 0.000001")

    # A CSS cascade regression in the standalone export put labels above icons.
    # Check screen-space geometry, not only markup order.
    for width in (390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        page.locator("#fit").click()
        for _ in range(5):
            assert page.evaluate("""() => [...document.querySelectorAll('.node')].every(n => {
                const icon = n.querySelector('.node-icon');
                const image = n.querySelector('.node-thumb');
                const visual = image || icon;
                const title = n.querySelector('h2');
                const secondary = n.querySelector('.label');
                if (getComputedStyle(visual).order !== '0' ||
                    getComputedStyle(title).order !== '1' ||
                    getComputedStyle(secondary).order !== '2') return false;
                if (getComputedStyle(title).display === 'none') return true;
                const v = visual.getBoundingClientRect(), t = title.getBoundingClientRect();
                return v.bottom <= t.top + 1;
            })""")
            page.locator("#plus").click()
        page.locator("#fit").click()

    # All stages must change in synchrony on every visible branch, not by node.
    page.locator("#home").click()
    settle_camera()
    for stage, diameter in (("details", 170), ("titles", 100), ("icons", 30), ("circles", 10), ("lines", 5)):
        page.evaluate("""d => {cancelCamera(); const md=Math.min(...visible.map(n=>sizeOf(n).w)); scale=d/md; const r=viewport.getBoundingClientRect(); pan={x:r.width/2,y:r.height/2};paint()}""", diameter)
        assert page.locator("#viewport").get_attribute("data-lod") == stage
        if stage in ("icons", "circles", "lines"):
            assert page.evaluate("() => [...document.querySelectorAll('.node h2')].every(e=>getComputedStyle(e).display==='none')")
        if stage in ("circles", "lines"):
            assert page.evaluate("() => [...document.querySelectorAll('.node-icon,.node-thumb')].every(e=>getComputedStyle(e).display==='none')")
        if stage == "lines":
            assert page.locator("#rings circle:visible").count() == 0
            assert page.locator("#edges path.plan").count() >= 1
    page.locator("#fit").click()

    page.locator("#settingsButton").click()
    expect(page.locator("#mapSettings")).to_be_visible()
    expect(page.locator(".settings-sector")).to_have_count(4)
    assert page.evaluate("getComputedStyle(document.querySelector('.settings-carousel')).scrollSnapType.includes('x')")
    assert page.evaluate("getComputedStyle(document.querySelector('#mapSettings')).touchAction === 'auto'")
    page.locator("#settingsNext").click()
    expect(page.locator("#settingsPosition")).to_have_text("2 / 4")
    page.locator("[data-settings-sector='3']").click()
    expect(page.locator("#settingsPosition")).to_have_text("4 / 4")
    expect(page.locator("#settingsNext")).to_be_disabled()
    page.locator("[data-settings-sector='0']").click()
    expect(page.locator("#settingsPosition")).to_have_text("1 / 4")
    expect(page.locator("#settingsPrev")).to_be_disabled()
    page.locator("#inertia").fill("0")
    page.evaluate("() => startInertia({vx:1,vy:0,time:performance.now()},performance.now())")
    assert page.evaluate("inertiaRaf === 0")
    page.locator("#inertia").fill("100")
    page.evaluate("() => startInertia({vx:1,vy:0,time:performance.now()},performance.now())")
    assert page.evaluate("inertiaRaf !== 0")
    page.locator("#closeSettings").click()
    page.locator("#fit").click()
    assert page.evaluate("inertiaRaf === 0")

    for width in (390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        page.evaluate("detail(byId.get(rootId))")
        expect(page.locator("#detail")).to_be_visible()
        assert page.evaluate("viewport.inert && headEl.inert")
        assert page.evaluate("""() => {const r=detailEl.getBoundingClientRect(), m=[r.top,r.left,innerWidth-r.right,innerHeight-r.bottom];return Math.max(...m)-Math.min(...m)<1.1}""")
        page.locator("#detailContent .entity-goal").click()
        expect(page.locator("#detail")).to_be_hidden()
        assert page.evaluate("!viewport.inert && !headEl.inert")
        page.evaluate("detail(byId.get(rootId))")
        page.keyboard.press("Escape")
        expect(page.locator("#detail")).to_be_hidden()

    page.evaluate("""() => {const a=[...byId.values()].find(n=>n.previewRecord?.channel==='search');showAdPreview(a)}""")
    expect(page.locator("#detail")).to_be_visible()
    expect(page.locator("#detail .ad-preview-formats .preview-card")).to_have_count(3)
    expect(page.locator("#detail .ad-preview-formats img")).to_have_count(0)
    page.keyboard.press("Escape")
