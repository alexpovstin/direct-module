from uuid import uuid4

from fastapi.testclient import TestClient

from direct_module.config import Settings
from direct_module.dashboard import ASSETS, demo_snapshot
from direct_module.web import create_app

HEADERS = {"X-Direct-Module": "local-admin"}
PREFIX = "/api/v1/admin/dashboard"
WIDGETS = [
    {"id": name, "x": 0, "y": i * 3, "w": 2, "h": 7 if name == "table" else 3}
    for i, name in enumerate(("kpi", "text", "chart", "table"))
]


def test_dashboard_assets_snapshot_revisions_and_export(tmp_path, monkeypatch):
    exports = []

    def export(data, chromium_path):
        exports.append(data)
        return b"synthetic png"

    monkeypatch.setattr("direct_module.web.export_dashboard", export)
    with TestClient(create_app(Settings(database=tmp_path / "dashboard.sqlite3")),
                    base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        home = client.get("/")
        assert 'href="/dashboard"' in home.text
        page = client.get("/dashboard")
        assert page.status_code == 200 and 'data-mode="live"' in page.text
        nonce = page.text.split('name="style-nonce" content="')[1].split('"')[0]
        assert f"'nonce-{nonce}'" in page.headers["Content-Security-Policy"]
        assert "style-src" not in home.headers["Content-Security-Policy"]
        for asset in ASSETS:
            assert client.get(f"/static/{asset}").status_code == 200

        path = PREFIX + "/snapshot/"
        assert client.get(path + "demo-v1-a").status_code == 403
        old = client.get(path + "demo-v1-a", headers=HEADERS).json()
        updated = client.get(path + "demo-v1-b", headers=HEADERS).json()
        assert old["id"] != updated["id"] and old["rows"] != updated["rows"]
        assert old["from"] == updated["from"] == "2026-12-21"
        assert old["to"] == updated["to"] == "2026-12-27"
        assert len(old["rows"]) == 7
        demo_snapshot.cache_clear()
        assert client.get(path + "demo-v1-a", headers=HEADERS).json() == old
        assert client.get(path + uuid4().hex, headers=HEADERS).status_code == 422

        payload = {"version": 1, "revision": old["id"], "width": 390, "widgets": WIDGETS}
        url = PREFIX + "/png"
        assert client.post(url, json=payload).status_code == 403
        assert client.post(url, headers=HEADERS, json={**payload, "width": 10000}).status_code == 422
        invalid = [{**WIDGETS[0], "y": 3}, *WIDGETS[1:]]
        assert client.post(url, headers=HEADERS, json={**payload, "widgets": invalid}).status_code == 422
        response = client.post(url, headers=HEADERS, json=payload)
        assert response.headers["content-type"] == "image/png"
        assert response.content == b"synthetic png" and len(exports) == 1
