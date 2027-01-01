"""Offline publication guard for exact signed one-shell templates; no dispatch/network."""
import argparse
import base64
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

MAX_SCRIPT_BYTES = 65536
RECEIPT_FIELDS = {"operation", "result", "reason", "input_match", "canonical_match", "input_a",
                  "input_b", "plan_a", "plan_b", "remote_calls", "attempted"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def hex_exact(value, length):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{%d}" % length, value) is not None


def join_halves(a, b):
    need(hex_exact(a, 32) and hex_exact(b, 32), "digest_halves_invalid")
    return a+b


def unique_pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, "receipt_duplicate")
        result[key] = value
    return result


def receipt_plan(receipt, expected_input):
    need(isinstance(receipt, dict) and set(receipt) == RECEIPT_FIELDS
         and receipt["operation"] == "one_shell_review" and receipt["result"] == "verified"
         and receipt["reason"] == "ok" and receipt["input_match"] is True
         and receipt["canonical_match"] is True and receipt["attempted"] is False
         and type(receipt["remote_calls"]) is int and receipt["remote_calls"] == 0,
         "receipt_invalid")
    need(hex_exact(expected_input, 64) and
         join_halves(receipt["input_a"], receipt["input_b"]) == expected_input,
         "receipt_input_mismatch")
    return join_halves(receipt["plan_a"], receipt["plan_b"])


def render_native(template, runtime, *, template_sha, runtime_sha, manifest_sha,
                  input_sha, name, deadline, receipt=None):
    """Return exact rendered bytes or fail before publication. Receipt provenance remains mandatory."""
    need(isinstance(template, bytes) and 0 < len(template) <= 20000 and
         hex_exact(template_sha, 64) and digest(template) == template_sha, "template_mismatch")
    need(isinstance(runtime, bytes) and 0 < len(runtime) <= 500000 and
         hex_exact(runtime_sha, 64) and digest(runtime) == runtime_sha, "runtime_mismatch")
    need(hex_exact(manifest_sha, 64) and hex_exact(input_sha, 64), "digest_invalid")
    need(isinstance(name, str) and 0 < len(name) <= 255 and name.isprintable()
         and name == name.strip(), "name_invalid")
    need(isinstance(deadline, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", deadline),
         "deadline_invalid")
    datetime.strptime(deadline, "%Y-%m-%dT%H:%M:%SZ")
    text = template.decode("ascii")
    values = {"__RUNTIME_B64__": base64.b64encode(runtime).decode("ascii"),
              "__RUNTIME_SHA256__": runtime_sha, "__NOT_AFTER_UTC__": deadline,
              "__ORIGINAL_MANIFEST_SHA__": manifest_sha, "__APPROVED_INPUT_SHA__": input_sha,
              "__APPROVED_NAME_B64__": base64.b64encode(name.encode("utf-8")).decode("ascii")}
    if receipt is not None:
        values["__APPROVED_PLAN_SHA__"] = receipt_plan(receipt, input_sha)
    found = re.findall(r"__[A-Z0-9_]+__", text)
    need(len(found) == len(values) and set(found) == set(values), "placeholder_mismatch")
    for marker, value in values.items():
        text = text.replace(marker, value)
    rendered = text.encode("ascii")
    need(0 < len(rendered) <= MAX_SCRIPT_BYTES, "script_size")
    return rendered


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--receipt", type=Path)
    for k in ("template-sha", "runtime-sha", "manifest-sha", "input-sha", "name", "deadline"):
        parser.add_argument("--"+k, required=True)
    args = parser.parse_args(argv)
    try:
        receipt = None
        if args.receipt is not None:
            with args.receipt.open("rb") as f:
                raw = f.read(4097)
            need(len(raw) <= 4096, "receipt_size")
            receipt = json.loads(raw, object_pairs_hook=unique_pairs)
        with args.template.open("rb") as f:
            template = f.read(20001)
        with args.runtime.open("rb") as f:
            runtime = f.read(500001)
        data = render_native(template, runtime, template_sha=args.template_sha,
                             runtime_sha=args.runtime_sha, manifest_sha=args.manifest_sha,
                             input_sha=args.input_sha, name=args.name, deadline=args.deadline,
                             receipt=receipt)
        with args.out.open("xb") as f:
            f.write(data)
        print(json.dumps({"result": "rendered_only", "bytes": len(data), "sha256": digest(data)}))
        return 0
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        print('{"result":"blocked","reason":"publication_guard"}')
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
