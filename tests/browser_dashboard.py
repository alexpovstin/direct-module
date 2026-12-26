"""Browser acceptance for the local synthetic dashboard."""

import pytest
from browser_reporting import local_panel
from playwright.sync_api import expect

browser_panel = pytest.fixture(name="browser_panel")(local_panel.__wrapped__)


def test_dashboard_edit_reopen_and_freeze(browser_panel):
    page, accepted = browser_panel
    page.set_viewport_size({"width": 1440, "height": 1350})
    page.get_by_role("link", name="Дашборд V2").click()
    expect(page.locator("body")).to_have_attribute("data-ready", "")
    expect(page.locator(".grid-stack-item")).to_have_count(4)
    expect(page.locator("canvas").first).to_be_visible()
    expect(page.locator("#period")).to_contain_text("21.12.2026 — 27.12.2026")
    old_value = page.locator(".widget-value").inner_text()
    calls = []
    page.on("request", lambda request: calls.append(request.url))
    page.get_by_role("button", name="Редактировать").click()
    text = page.locator("[data-widget=text]")
    title = text.get_by_role("heading")
    title.scroll_into_view_if_needed()
    box = title.bounding_box()
    page.mouse.move(box["x"] + 30, box["y"] + 8)
    page.mouse.down()
    page.mouse.move(box["x"] + 30, box["y"] + 8 + 11 * 62, steps=15)
    page.mouse.up()
    assert text.evaluate("el => el.gridstackNode.y") > 0
    handle = text.locator(".ui-resizable-se")
    handle.scroll_into_view_if_needed()
    box = handle.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] - 100, box["y"] + 67, steps=15)
    page.mouse.up()
    expect(text).not_to_have_attribute("gs-w", "8")
    page.get_by_role("button", name="Сохранить раскладку").click()
    expect(page.locator("#status")).to_have_text("Раскладка сохранена в этом браузере.")
    coords = text.evaluate("el => [el.gridstackNode.x, el.gridstackNode.y, el.gridstackNode.w, el.gridstackNode.h]")
    assert not calls
    page.reload()
    expect(page.locator("body")).to_have_attribute("data-ready", "")
    assert text.evaluate("el => [el.gridstackNode.x, el.gridstackNode.y, el.gridstackNode.w, el.gridstackNode.h]") == coords
    assert page.evaluate("document.documentElement.scrollWidth") == 1440
    page.get_by_role("button", name="Зафиксировать выпуск").click()
    with page.expect_download(timeout=20000) as desktop:
        page.get_by_role("button", name="Скачать PNG").click()
    desktop_png = desktop.value.path().read_bytes()
    assert desktop_png.startswith(b"\x89PNG")
    assert int.from_bytes(desktop_png[16:20], "big") == 2752
    mobile_start = len(calls)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(".grid-stack")).to_have_attribute("gs-current-row", "18")
    expect(page.locator(".grid-stack-item")).to_have_count(4)
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    page.get_by_role("button", name="Редактировать").click()
    mobile_handle = text.locator(".ui-resizable-se")
    mobile_handle.scroll_into_view_if_needed()
    bounds = mobile_handle.bounding_box()
    x = bounds["x"] + bounds["width"] / 2
    y = bounds["y"] + bounds["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 62, steps=10)
    page.mouse.up()
    assert text.evaluate("el => el.gridstackNode.h") == 4
    page.get_by_role("button", name="Сохранить раскладку").click()
    expect(page.locator("#status")).to_have_text("Раскладка сохранена в этом браузере.")
    assert len(calls) == mobile_start
    page.reload()
    expect(page.locator("body")).to_have_attribute("data-ready", "")
    assert text.evaluate("el => el.gridstackNode.h") == 4
    page.get_by_role("button", name="Зафиксировать выпуск").click()
    expect(page.locator("#frozen")).to_contain_text("мобильная раскладка")

    def download():
        with page.expect_download(timeout=20000) as event:
            page.get_by_role("button", name="Скачать PNG").click()
        return event.value.path().read_bytes()

    before = download()
    assert before.startswith(b"\x89PNG")
    assert int.from_bytes(before[16:20], "big") == 780
    page.get_by_role("button", name="Обновить данные").click()
    expect(page.locator("body")).to_have_attribute("data-snapshot", "demo-v1-b")
    expect(page.locator(".widget-value")).not_to_have_text(old_value)
    assert download() == before
    page.get_by_role("button", name="Зафиксировать выпуск").click()
    assert download() != before
    assert all(url.startswith("http://127.0.0.1:") for url in calls)
    assert not accepted
