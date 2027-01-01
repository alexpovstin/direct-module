"""Build a private offline preview from a known mind-map snapshot.

No network, no API or database writes. Input is inert JSON extracted from HTML.
Only selected actual ads and their raster image references are copied.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

MARKERS = ("const data=", "const ASSET_REGISTRY=")
RASTER = re.compile(r"data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/=]+")
DETAILS = "AdExtensions=[], SitelinkSetId=null, VideoExtensions=null"


def extract(source: str) -> dict:
    if len(source) > 15_000_000:
        raise ValueError("snapshot too large")
    def obj(marker):
        if source.count(marker) != 1:
            raise ValueError(f"expected exactly one {marker}")
        return json.JSONDecoder().raw_decode(source.split(marker, 1)[1].lstrip())[0]
    tree, registry = (obj(marker) for marker in MARKERS)
    used, ads, seen = {}, [], set()
    for campaign in tree["children"]:
        if campaign["type"] != "actual":
            continue
        if campaign["channel"] not in ("rsy", "search"):
            raise ValueError("unknown channel")
        for group in campaign["children"]:
            if group["type"] != "actual":
                continue
            for ad in group.get("children", []):
                if ad.get("type") != "actual" or ad.get("semantic") != "Объявление":
                    continue
                if ad["id"] in seen:
                    raise ValueError("duplicate ad")
                seen.add(ad["id"])
                fields = {}
                for child in ad["children"]:
                    key = next((p for p in ("head", "texts", "creative", "landing") if child["id"].startswith(p)), None)
                    if key is not None:
                        if key in fields:
                            raise ValueError("duplicate field")
                        fields[key] = child
                def manual_text(key):
                    field = fields.get(key, {})
                    if field.get("source") != "Ручной снимок":
                        return []
                    items = field.get("items", [])
                    if not isinstance(items, list) or any(not isinstance(i, str) for i in items):
                        raise ValueError("invalid text list")
                    return items
                pictures = []
                for item in fields.get("creative", {}).get("children", []):
                    ref = item.get("imageRef")
                    raw = registry.get(ref)
                    if not isinstance(raw, str) or not RASTER.fullmatch(raw):
                        # Keep reference visible without fetching an untrusted URL.
                        pictures.append({"name": item["title"], "ref": None})
                        continue
                    used[ref] = raw
                    pictures.append({"name": item["title"], "ref": ref})
                landing = fields.get("landing", {})
                parsed = urlsplit(landing.get("url", "")) if landing.get("source") == "Ручной снимок" else None
                domain = parsed.hostname if parsed and parsed.scheme == "https" and not parsed.username and not parsed.password else None
                diagnostic = DETAILS in ad.get("apiNote", "")
                ads.append({
                    "id": ad["id"], "name": campaign["title"] + " · " + group["title"],
                    "channel": "network" if campaign["channel"] == "rsy" else "search",
                    "headlines": manual_text("head"), "texts": manual_text("texts"),
                    "pictures": pictures, "domain": domain,
                    "draft": campaign.get("fieldState") == "disabled" and "DRAFT/OFF" in ad.get("source", ""),
                    "extras": "empty" if diagnostic else "unknown",
                    "imageEvidence": fields.get("creative", {}).get("source", ""),
                })
    if not ads:
        raise ValueError("no actual ads found")
    return {"snapshot": tree.get("sub", ""), "ads": ads, "assets": used}


def build(snapshot: dict, static: Path) -> str:
    payload = json.dumps(snapshot, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    css = (static / "ad-preview.css").read_text(encoding="utf-8")
    renderer = (static / "ad-preview.js").read_text(encoding="utf-8")
    page = (static / "ad-preview-actual.js").read_text(encoding="utf-8")
    if any("</script" in script.lower() for script in (renderer, page)):
        raise ValueError("unsafe script terminator")
    return """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<title>Фактические объявления · предпросмотр</title><style>""" + css + """
.hero-note{max-width:970px}.snapshot-badge{font-size:12px;padding:8px 14px;background:#dceee8;color:#175b49;border-radius:20px}.actual-ads{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:7px;margin:12px 0}.actual-ads button{text-align:left;font-size:12px}.actual-ads button.active{border:2px solid #177d72;background:#ddf0eb}.asset-summary{margin:8px 0;color:#435c71;font-size:13px}.original{display:flex;gap:12px;align-items:flex-start;flex-wrap:wrap;margin:12px 0;padding:12px;background:white;border:1px solid #d7e1eb;border-radius:12px}.original img{width:min(190px,100%);height:140px;object-fit:contain;background:#eef2f6}.original p{font-size:12px;margin:0 0 6px}.original>*{min-width:0}.ad-img img.contain{object-fit:contain}.missing{background:#edf3f7;padding:15px;text-align:center;color:#63788a}.ad-unit.square{aspect-ratio:auto;min-height:250px}.square .ad-img{height:160px}.actual-state{color:#7b6424}.state.unknown{color:#a16610}#formatNotice{font-size:13px;color:#516779}#details li{overflow-wrap:anywhere}.original small{display:block;color:#607487}
</style></head><body><header class="mast"><div><p class="kicker">СНИМОК / БЕЗ ЗАПИСИ В КАБИНЕТ</p><h1>Фактические объявления · предпросмотр</h1><p class="hero-note">Сохранённые элементы из ручного снимка и частичной диагностики API. Компоновки синтетические: не фактический показ Яндекса.</p></div><div class="snapshot-badge">Локальный файл · только просмотр</div></header>
<main><p id="snapshot"></p><div id="adButtons" class="actual-ads"></div><section class="controls"><div class="control"><label for="headline">Заголовок</label><select id="headline"></select></div><div class="control"><label for="text">Текст</label><select id="text"></select></div><div class="control"><label for="image">Изображение</label><select id="image"></select></div><div class="control"><label for="crop">Условное размещение фото</label><select id="crop"><option value="contain">Всё фото (без обрезки)</option><option value="cover">Заполнение рамки (условная обрезка)</option></select></div><button id="next">Следующая комбинация →</button></section>
<div class="current"><div><h2 id="currentTitle"></h2><p id="currentState"></p></div><div class="combos" id="combos"></div></div><div class="layout"><section class="previews"><div id="original" class="original"></div><p id="formatNotice"></p><div id="cards" class="cards"></div></section><aside class="fields"><h2>Проверка состава</h2><p class="muted">Факт и неизвестные поля разделены. Не валидатор модерации.</p><div id="fields"></div><details open><summary>Все известные варианты текста</summary><div id="details"></div></details><div class="notes">Быстрые ссылки, уточнения, видео и неподтверждённые контактные поля не заполняются автоматически. Изображения из снимка могут быть уменьшенными копиями. Никаких внешних запросов.</div></aside></div></main>
<script type="application/json" id="snapshot-data">""" + payload + "</script><script>" + renderer + "</script><script>" + page + "</script></body></html>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = args.snapshot.read_text(encoding="utf-8")
    static = Path(__file__).resolve().parents[1] / "direct_module" / "static"
    result = build(extract(source), static)
    with args.output.open("x", encoding="utf-8") as file:
        file.write(result)


if __name__ == "__main__":
    main()
