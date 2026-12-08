"""Structured local reports and the explicitly allowed GitHub summary."""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

REPOSITORY = "github.com/alexpovstin/direct-module"
VERSION = 1
COMMENT_MARKER = "<!-- direct-module:test-report:v1 -->"
AUTOMATED_CHECKS = ("pytest", "ruff", "alembic_upgrade", "alembic_check")
PERIODS = ("yesterday", "last7")
METRICS = ("impressions", "clicks", "cost", "conversions")
APPLIED_CHECKS = (
    "account_access",
    "vat",
    "conversion_settings",
    *(f"{period}_{check}" for period in PERIODS for check in ("report", "scope", *METRICS)),
)
COUNTS = ("passed", "failed", "skipped")
STATUSES = (*COUNTS, "unconfirmed")
REASONS = (
    "automated_only", "local_terminal_required", "not_run", "cancelled",
    "database_missing", "database_unavailable", "no_accounts", "permission_denied",
    "account_identity_changed", "report_currency_unknown", "secret_storage_unavailable",
    "unsupported_client_type",
    "yandex_auth", "yandex_app_access", "yandex_access_denied", "yandex_no_account", "yandex_limit",
    "yandex_timeout", "yandex_unreachable", "yandex_error", "invalid_yandex_response",
    "report_pending", "settings_unknown", "scope_unconfirmed", "no_values",
    "rounding", "data_updated", "different_settings", "difference_unexplained",
    "local_error",
)


def problem_id(name: str) -> str:
    return "test-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


def pytest_results(path: Path) -> tuple[dict[str, int], list[dict[str, str]]]:
    statuses = {}
    for case in ElementTree.parse(path).iter("testcase"):
        name = f"{case.get('classname', '')}::{case.attrib['name']}"
        if case.find("failure") is not None or case.find("error") is not None:
            statuses[name] = "failed"
        elif statuses.get(name) != "failed":
            statuses[name] = "skipped" if case.find("skipped") is not None else "passed"
    counts = {status: sum(value == status for value in statuses.values()) for status in COUNTS}
    problems = [
        {"id": problem_id(name), "name": name}
        for name, status in sorted(statuses.items()) if status == "failed"
    ]
    return counts, problems


def initial_applied(reason: str) -> dict:
    return {"checks": {key: {"status": "unconfirmed", "reason": reason} for key in APPLIED_CHECKS}}


def update_check(result: dict, key: str, status: str, reason: str | None = None) -> None:
    entry = {"status": status}
    if reason is not None:
        entry["reason"] = reason
    result["checks"][key] = entry


def pending_acceptance(automated_checks: dict, applied_checks: dict) -> list[str]:
    return [
        *(f"automated.{key}" for key in AUTOMATED_CHECKS if automated_checks.get(key) != "passed"),
        *(key for key in APPLIED_CHECKS if applied_checks.get(key, {}).get("status") != "passed"),
    ]


def write_report(root: Path, report: dict) -> Path:
    directory = root / ".test-reports"
    directory.mkdir(exist_ok=True)
    name = f"{datetime.fromisoformat(report['started_at']):%Y%m%d-%H%M%SZ}-{uuid4().hex[:12]}.json"
    path = directory / name
    with path.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    return path


def allowed_status(value: object) -> str:
    return value if value in STATUSES else "unconfirmed"


def public_report(report: dict) -> dict:
    # Build the outbound object field by field. Never forward a local report section as-is.
    commit = report["commit"]
    pr = report["pull_request"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or type(pr) is not int or pr <= 0:
        raise ValueError("Invalid commit or pull request")
    automated = report["automated"]
    applied = report["applied"]["checks"]
    checks = {}
    for key in APPLIED_CHECKS:
        check = applied.get(key, {})
        checks[key] = {"status": allowed_status(check.get("status"))}
        if check.get("reason") in REASONS:
            checks[key]["reason"] = check["reason"]
    auto_statuses = {key: allowed_status(automated["checks"].get(key)) for key in AUTOMATED_CHECKS}
    counts = automated["tests"]
    safe_counts = None if counts is None else {
        key: counts[key] for key in COUNTS if type(counts.get(key)) is int and counts[key] >= 0
    }
    problems = automated["problems"]
    return {
        "version": VERSION,
        "commit": commit,
        "pull_request": pr,
        "started_at": datetime.fromisoformat(report["started_at"]).isoformat(timespec="seconds"),
        "finished_at": datetime.fromisoformat(report["finished_at"]).isoformat(timespec="seconds"),
        "duration_seconds": max(0, int(report["duration_seconds"])),
        "automated": {
            "checks": auto_statuses,
            "tests": safe_counts,
            "problem_ids": [problem_id(problem["name"]) for problem in problems[:100]],
            "additional_problems": max(0, len(problems) - 100),
        },
        "applied": checks,
        "pending_acceptance": pending_acceptance(auto_statuses, checks),
    }


def comment_body(report: dict) -> str:
    summary = json.dumps(public_report(report), ensure_ascii=False, indent=2)
    return f"{COMMENT_MARKER}\n### Результаты проверки Direct Module\n\n```json\n{summary}\n```\n"
