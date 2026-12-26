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
