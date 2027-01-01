"""Synthetic tests for actual-snapshot extractor and offline output."""
import json
import unittest
from pathlib import Path

from tools.ad_preview_actual import build, extract


def fixture():
    image = "data:image/png;base64,AAAA"
    ref = "asset"
    def ad(i, channel):
        return {
            "id": f"ad{i}", "type": "actual", "semantic": "Объявление",
            "source": "API: частичная диагностика DRAFT/OFF; тексты — ручной снимок",
            "apiNote": "AdExtensions=[], SitelinkSetId=null, VideoExtensions=null.",
            "children": [
                {"id": f"head{i}", "source": "Ручной снимок", "items": ["Заголовок <script>"]},
                {"id": f"texts{i}", "source": "Ручной снимок", "items": ["Текст"]},
                {"id": f"creative{i}", "source": "Ручной снимок", "children": (
                    [{"title": "Фото", "imageRef": ref}] if channel == "rsy" else [])},
                {"id": f"landing{i}", "source": "Ручной снимок", "url": "https://example.invalid/page"},
            ],
        }
    tree = {"sub": "Учебный снимок", "children": [
        {"type": "actual", "channel": "rsy", "title": "РК А", "fieldState": "disabled", "children": [
            {"type": "actual", "title": "Группа A", "children": [ad(0, "rsy")]},
            {"type": "actual", "title": "Группа Б", "children": [ad(1, "rsy")]},
        ]},
        {"type": "actual", "channel": "search", "title": "РК Б", "fieldState": "disabled", "children": [
            {"type": "actual", "title": "Группа В", "children": [ad(2, "search")]},
        ]},
        {"type": "plan", "title": "План", "children": []},
    ]}
    return tree, {ref: image, "unreferenced": "data:image/png;base64,BBBB"}


def source(tree, registry):
    return "const data="+json.dumps(tree)+";const ASSET_REGISTRY="+json.dumps(registry)+";"


class PreviewActualTest(unittest.TestCase):
    def test_extract_deduplicates_and_separates_channels(self):
        tree, registry = fixture()
        result = extract(source(tree, registry))
        self.assertEqual(len(result["ads"]), 3)
        self.assertEqual(list(result["assets"]), ["asset"])
        self.assertEqual([len(a["pictures"]) for a in result["ads"]], [1, 1, 0])
        self.assertEqual([a["channel"] for a in result["ads"]], ["network","network","search"])
        self.assertTrue(all(a["extras"] == "empty" for a in result["ads"]))
        self.assertEqual(result["ads"][0]["headlines"], ["Заголовок <script>"])
        self.assertEqual(result["ads"][0]["domain"], "example.invalid")

    def test_unknown_not_filled_and_external_image_not_loaded(self):
        tree, registry = fixture()
        ad = tree["children"][0]["children"][0]["children"][0]
        ad["apiNote"] = "other"
        ad["children"][0]["source"] = "plan"
        registry["asset"] = "https://example.invalid/tracker.png"
        result = extract(source(tree, registry))
        first = result["ads"][0]
        self.assertEqual(first["extras"], "unknown")
        self.assertEqual(first["headlines"], [])
        self.assertIsNone(first["pictures"][0]["ref"])
        self.assertEqual(result["assets"], {})

    def test_duplicate_rejected(self):
        tree, registry = fixture()
        group = tree["children"][0]["children"][0]
        group["children"].append(group["children"][0])
        with self.assertRaisesRegex(ValueError, "duplicate ad"):
            extract(source(tree, registry))

    def test_output_is_inert_data_and_offline(self):
        tree, registry = fixture()
        result = extract(source(tree, registry))
        static = Path(__file__).resolve().parents[1] / "direct_module" / "static"
        output = build(result, static)
        payload = output.split('<script type="application/json" id="snapshot-data">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<script>", payload)
        self.assertEqual(json.loads(payload), result)
        self.assertIn("connect-src 'none'", output)
        self.assertNotIn("BBBB", payload)
        self.assertNotIn("tracker.png", output)


if __name__ == "__main__":
    unittest.main()
