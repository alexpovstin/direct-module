"""Synthetic publication guard and native stdin quoting regression."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from direct_module.campaign_shell_review import encode, review, sha
from direct_module.shell_native_render import digest, receipt_plan, render_native

ROOT = Path(__file__).resolve().parents[1]
REVIEW_TEMPLATE = ROOT / "scripts" / "direct_shell_rederive.ps1"
ACTUAL_TEMPLATE = ROOT / "scripts" / "direct_one_shell_native.ps1"
NAME = "Синтетика | Поиск | Тест"
INPUT = "a"*64
PLAN = "b"*64
RUNTIME = b"synthetic-runtime"


def typed_receipt(input_sha=INPUT, plan_sha=PLAN):
    return {"operation": "one_shell_review", "result": "verified", "reason": "ok",
            "input_match": True, "canonical_match": True, "input_a": input_sha[:32],
            "input_b": input_sha[32:], "plan_a": plan_sha[:32], "plan_b": plan_sha[32:],
            "remote_calls": 0, "attempted": False}


def render(template, **changes):
    args = {"template_sha": digest(template), "runtime_sha": digest(RUNTIME),
            "manifest_sha": "c"*64, "input_sha": INPUT, "name": NAME,
            "deadline": "2027-01-01T10:00:00Z"}
    args.update(changes)
    return render_native(template, RUNTIME, **args)


def stdin_source(template):
    # Test the precise here-string shipped in the native wrapper, not an approximation.
    return template.read_text(encoding="ascii").split("$source=@'\n", 1)[1].split("\n'@", 1)[0]


class RenderTests(unittest.TestCase):
    def test_exact_hashes_and_mode(self):
        template = REVIEW_TEMPLATE.read_bytes()
        raw = render(template)
        self.assertIn(base64.b64encode(NAME.encode()), raw)
        self.assertNotIn(b"__APPROVED_INPUT_SHA__", raw)
        actual = ACTUAL_TEMPLATE.read_bytes()
        self.assertIn(PLAN.encode(), render(actual, receipt=typed_receipt()))
        with self.assertRaisesRegex(ValueError, "placeholder_mismatch"):
            render(actual)

    def test_62_hex_cannot_be_published(self):
        receipt = typed_receipt()
        receipt["plan_b"] = "b"*30
        with self.assertRaisesRegex(ValueError, "digest_halves_invalid"):
            render(ACTUAL_TEMPLATE.read_bytes(), receipt=receipt)
        with self.assertRaisesRegex(ValueError, "digest_invalid"):
            render(REVIEW_TEMPLATE.read_bytes(), input_sha="a"*62)

    def test_typed_input_binding(self):
        with self.assertRaisesRegex(ValueError, "receipt_input_mismatch"):
            receipt_plan(typed_receipt("c"*64), INPUT)
        malformed = typed_receipt()
        malformed["attempted"] = 0
        with self.assertRaisesRegex(ValueError, "receipt_invalid"):
            receipt_plan(malformed, INPUT)

    def test_template_runtime_size(self):
        template = REVIEW_TEMPLATE.read_bytes()
        with self.assertRaisesRegex(ValueError, "template_mismatch"):
            render(template, template_sha="0"*64)
        with self.assertRaisesRegex(ValueError, "runtime_mismatch"):
            render(template, runtime_sha="0"*64)
        with self.assertRaisesRegex(ValueError, "script_size"):
            render_native(template, b"x"*50000, template_sha=digest(template),
                          runtime_sha=digest(b"x"*50000), manifest_sha="c"*64,
                          input_sha=INPUT, name=NAME, deadline="2027-01-01T10:00:00Z")


class NativeStdinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "runtime"
        module = self.runtime / "direct_module"
        module.mkdir(parents=True)
        (module / "__init__.py").write_bytes(b"")
        shutil.copyfile(ROOT / "direct_module" / "campaign_shell_review.py",
                        module / "campaign_shell_review.py")
        # Never import the actual live adapter in this test. Only capture argv.
        (module / "campaign_shell_actual.py").write_text(
            "import json,sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="ascii")
        r = {"schema_version": 1, "source": "actual_api_readonly_partial",
             "target": {"organization_id": 900001, "account_id": 900002, "client_id": 900003},
             "campaigns": [{"Id": i, "Name": f"Synthetic Existing {i}", "Type": "UNIFIED_CAMPAIGN",
                            "Status": "DRAFT", "State": "OFF"} for i in (101, 102, 103)]}
        self.report = self.root / "synthetic.json"
        raw = encode(r)
        self.report.write_bytes(raw)
        self.manifest = "a"*64
        p = {"schema_version": 1, "target": r["target"],
             "review_revision": "c53a3de656cd91879649462020d54f6ef98ec098",
             "source_manifest_sha256": self.manifest, "capture_report_sha256": sha(raw),
             "capture_source": r["source"], "existing_campaigns": r["campaigns"],
             "name": NAME, "review_day": "2027-01-01", "hold_start": "2027-01-09",
             "gross_kopecks": 120000, "vat_bps": 2200,
             "accept_dynamic_places": True, "acknowledge_unknown_targeting": True}
        plan = review(p)
        self.input = plan["source_package_sha256"]
        self.plan = plan["plan_sha256"]
        self.name_b64 = base64.b64encode(NAME.encode()).decode()
        self.args = [str(self.runtime), str(self.report), sha(raw), self.manifest,
                     self.name_b64, self.input]

    def native_python(self, source, args):
        result = subprocess.run([sys.executable, "-I", "-B", "-", *args], input=source,
                                text=True, capture_output=True, timeout=15, check=True)
        return result.stdout.strip()

    def native_powershell(self, source, args, suffix):
        ps = self.root / (suffix+".ps1")
        # Every argument uses a separate env variable, preserving spaces and quotes.
        params = " ".join(f"$env:DM_ARG_{i}" for i in range(len(args)))
        ps.write_text("$source=@'\n"+source+"\n'@\n$source | & $env:DM_TEST_PYTHON -I -B - "
                      +params+"\nexit $LASTEXITCODE\n", encoding="ascii")
        env = {**os.environ, "DM_TEST_PYTHON": sys.executable,
               **{f"DM_ARG_{i}": value for i, value in enumerate(args)}}
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(ps)],
                                env=env, text=True, capture_output=True, timeout=25, check=True)
        return result.stdout.strip()

    def test_exact_review_source_stdin(self):
        code = stdin_source(REVIEW_TEMPLATE)
        stdout = self.native_python(code, self.args)
        r = json.loads(stdout.removeprefix("REPORT "))
        self.assertEqual(receipt_plan(r, self.input), self.plan)

    def test_exact_actual_bootstrap_stdin(self):
        code = stdin_source(ACTUAL_TEMPLATE)
        args = [str(self.runtime), "--name-b64", self.name_b64, "--other", "x"]
        self.assertEqual(json.loads(self.native_python(code, args)), ["--name", NAME, "--other", "x"])

    @unittest.skipUnless(sys.platform == "win32", "Native Windows PowerShell regression")
    def test_windows_powershell_exact_sources(self):
        r = json.loads(self.native_powershell(stdin_source(REVIEW_TEMPLATE), self.args, "review")
                       .removeprefix("REPORT "))
        self.assertEqual(receipt_plan(r, self.input), self.plan)
        args = [str(self.runtime), "--name-b64", self.name_b64, "--other", "x"]
        actual = self.native_powershell(stdin_source(ACTUAL_TEMPLATE), args, "actual")
        self.assertEqual(json.loads(actual), ["--name", NAME, "--other", "x"])
