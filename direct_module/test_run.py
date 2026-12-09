"""Run project checks, guide the local comparison, and optionally comment on the PR."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from xml.etree import ElementTree

from .config import Settings
from .statistics import verify_statistics
from .test_reporting import (
    REPOSITORY,
    VERSION,
    comment_body,
    initial_applied,
    pending_acceptance,
    pytest_results,
    update_check,
    write_report,
)

ROOT = Path(__file__).resolve().parents[1]
REPO_OPTION = ("--repo", REPOSITORY)
PR_FIELDS = "number,headRefName,headRefOid"


def command_output(root: Path, *command: str, body: str | None = None) -> str | None:
    try:
        result = subprocess.run(
            command, cwd=root, input=body, capture_output=True, timeout=30,
            encoding="utf-8", errors="replace", check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def git_state(root: Path) -> tuple[str | None, str | None, bool]:
    commit = command_output(root, "git", "rev-parse", "--verify", "HEAD")
    branch = command_output(root, "git", "symbolic-ref", "--quiet", "--short", "HEAD")
    clean = command_output(root, "git", "status", "--porcelain", "--untracked-files=normal") == ""
    return commit, branch, clean


def github_json(root: Path, *command: str):
    output = command_output(root, "gh", *command, *REPO_OPTION)
    if output:
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass
    return None


def find_pr(root: Path, branch: str | None, commit: str) -> int | None:
    if branch is None:
        return None
    rows = github_json(root, "pr", "list", "--limit", "100", "--json", PR_FIELDS)
    if not isinstance(rows, list):
        return None
    candidates = [pr for pr in rows if pr["headRefName"] == branch]
    matches = [pr for pr in candidates if pr["headRefOid"] == commit]
    if len(matches) == 1:
        return matches[0]["number"]
    return candidates[0]["number"] if len(candidates) == 1 else None


def automated_command(root: Path, environment: dict, label: str, *args: str) -> str:
    print(f"\nАвтоматическая проверка · {label}", flush=True)
    output = subprocess.DEVNULL if os.getenv("GITHUB_ACTIONS") else None
    try:
        result = subprocess.run(
            (sys.executable, "-m", *args), cwd=root, env=environment, timeout=300, check=False,
            stdout=output, stderr=output,
        )
    except (OSError, subprocess.TimeoutExpired):
        print(f"Не удалось завершить проверку {label}.", flush=True)
        return "failed"
    status = "passed" if result.returncode == 0 else "failed"
    if output is not None:
        print(f"{label} · {status}", flush=True)
    return status


def run_automated(root: Path) -> dict:
    checks = {}
    counts, problems = None, []
    with TemporaryDirectory(prefix="direct-module-tests-") as directory:
        scratch = Path(directory)
        environment = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith("DIRECT_MODULE_")
            and key.upper() not in {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"}
        }
        environment["DIRECT_MODULE_DB"] = str(scratch / "schema.sqlite3")
        junit = scratch / "pytest.xml"
        checks["pytest"] = automated_command(
            root, environment, "Pytest", "pytest", "-q", "--junitxml", str(junit),
        )
        try:
            counts, problems = pytest_results(junit)
        except (OSError, ElementTree.ParseError, KeyError):
            checks["pytest"] = "failed"
            print("Итоговые счётчики Pytest недоступны.")
        checks["ruff"] = automated_command(root, environment, "Ruff", "ruff", "check", ".")
        checks["alembic_upgrade"] = automated_command(
            root, environment, "применение миграций", "alembic", "upgrade", "head",
        )
        checks["alembic_check"] = (
            automated_command(root, environment, "проверка схемы", "alembic", "check")
            if checks["alembic_upgrade"] == "passed" else "skipped"
        )
    return {"checks": checks, "tests": counts, "problems": problems}


def publish(root: Path, report: dict) -> bool:
    pr = report["pull_request"]
    if pr is None:
        print("PR не определён. Проверьте авторизацию gh или укажите номер через --pr.")
        return False
    if not report["clean_checkout"]:
        print("Для публикации нужен отчёт из чистого рабочего дерева, привязанный к коммиту.")
        return False
    if not sys.stdin.isatty():
        print("Подтвердите публикацию из интерактивного терминала.")
        return False
    body = comment_body(report)
    print(f"\nПроверьте обезличенный комментарий для PR #{pr}.\n{body}")
    try:
        approved = input("Опубликовать? [д/Н]: ").strip().lower() in {"д", "да", "y", "yes"}
    except (EOFError, KeyboardInterrupt):
        approved = False
    if not approved:
        print("\nОтчёт остался локально.")
        return False
    metadata = github_json(root, "pr", "view", str(pr), "--json", "state," + PR_FIELDS)
    if not isinstance(metadata, dict):
        print("Не удалось проверить PR. Проверьте авторизацию GitHub CLI командой gh auth status.")
        return False
    if (
        metadata["state"] != "OPEN" or metadata["headRefOid"] != report["commit"]
        or metadata["headRefName"] != report["branch"]
    ):
        print("Ветка или коммит отчёта не совпадают с PR. Обновите ветку и повторите тестирование.")
        return False
    output = command_output(
        root, "gh", "pr", "comment", str(pr), *REPO_OPTION, "--body-file", "-", body=body,
    )
    if output is None:
        print("Публикация не подтверждена. Проверьте комментарии в PR и состояние gh auth status.")
        return False
    expected = rf"https://github\.com/alexpovstin/direct-module/pull/{pr}(#issuecomment-\d+)?"
    link = output if re.fullmatch(expected, output) else f"https://{REPOSITORY}/pull/{pr}"
    print(f"Отчёт опубликован в {link}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверки Direct Module и локальная сверка")
    parser.add_argument("--automated-only", action="store_true", help="только синтетические проверки")
    parser.add_argument("--publish", action="store_true", help="предложить публикацию итога в PR")
    parser.add_argument("--pr", type=int, help="номер PR, если его не удалось определить по ветке")
    args = parser.parse_args()
    if args.pr is not None and args.pr < 1:
        parser.error("Номер PR должен быть положительным.")

    started_at, started = datetime.now(UTC), monotonic()
    commit, branch, clean = git_state(ROOT)
    if commit is None or not re.fullmatch(r"[0-9a-f]{40}", commit):
        print("Не удалось определить коммит Git. Запустите проверку из копии репозитория.")
        return 2
    in_ci = os.getenv("CI", "").lower() not in {"", "0", "false"} or bool(os.getenv("GITHUB_ACTIONS"))
    synthetic_only = args.automated_only or in_ci
    run_local = not synthetic_only and sys.platform == "win32" and sys.stdin.isatty()
    skip_reason = "automated_only" if synthetic_only else "local_terminal_required"

    automated = run_automated(ROOT)
    applied = initial_applied("not_run" if run_local else skip_reason)
    if run_local:
        print("\nПрикладные проверки · существующее подключение на этом ПК")
        try:
            settings = Settings.from_env()
            verify_statistics(ROOT / settings.database, settings.master_key, applied)
        except (EOFError, KeyboardInterrupt):
            for check in applied["checks"].values():
                if check.get("reason") == "not_run":
                    check["reason"] = "cancelled"
            print("\nСверка прервана. Полученные ответы будут сохранены.")
        except (OSError, RuntimeError):
            update_check(applied, "account_access", "failed", "local_error")
            print("Не удалось открыть настройку приложения. Проверьте локальный запуск панели.")
    elif skip_reason == "local_terminal_required":
        print("\nДля сверки с аккаунтом запустите команду в интерактивном терминале Windows.")

    pr = args.pr
    if pr is None:
        if in_ci:
            event_pr = os.getenv("DIRECT_MODULE_TEST_PR", "")
            pr = int(event_pr) if re.fullmatch(r"[1-9][0-9]{0,9}", event_pr) else None
        else:
            pr = find_pr(ROOT, branch, commit)
    pending = pending_acceptance(automated["checks"], applied["checks"])
    branch_name = branch
    if branch_name is None and in_ci:
        branch_name = os.getenv("GITHUB_HEAD_REF") or os.getenv("GITHUB_REF_NAME")
    report = {
        "version": VERSION,
        "commit": commit,
        "branch": branch_name,
        "pull_request": pr,
        "clean_checkout": clean and git_state(ROOT) == (commit, branch, True),
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "duration_seconds": round(monotonic() - started),
        "automated": automated,
        "applied": applied,
        "pending_acceptance": pending,
    }
    try:
        path = write_report(ROOT, report)
    except OSError:
        print("Не удалось сохранить отчёт в .test-reports.")
        return 2
    print(f"\nЛокальный отчёт · {path.relative_to(ROOT)}")
    if automated["tests"] is not None:
        counts = automated["tests"]
        print(f"Pytest · успешно {counts['passed']}, ошибки {counts['failed']}, "
              f"пропущено {counts['skipped']}.")
    if automated["problems"]:
        print("Проблемные тесты · " + ", ".join(item["id"] for item in automated["problems"][:100]))
    if pending and run_local:
        print("Остались неподтверждённые проверки. Их статусы записаны в отчёте.")
    published = not args.publish or publish(ROOT, report)
    if not published:
        return 2
    return int(any(status != "passed" for status in automated["checks"].values())
               or (run_local and bool(pending)))


if __name__ == "__main__":
    raise SystemExit(main())
