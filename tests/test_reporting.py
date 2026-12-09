import json
import sys
from types import SimpleNamespace

from direct_module import test_run
from direct_module.test_reporting import (
    AUTOMATED_CHECKS,
    COMMENT_MARKER,
    comment_body,
    initial_applied,
    problem_id,
    public_report,
    pytest_results,
)

COMMIT = "e42f4c335ebdeda0e7e5df04378a5a74d6ac59e3"
BRANCH = "private-branch-label"
PRIVATE_VALUE = "private-synthetic-sentinel"


def automated_with_failure():
    return {
        "checks": dict.fromkeys(AUTOMATED_CHECKS, "passed") | {
            "pytest": "failed", PRIVATE_VALUE: PRIVATE_VALUE,
        },
        "tests": {"passed": 12, "failed": 1, "skipped": 2, PRIVATE_VALUE: 123},
        "problems": [{"name": f"tests.test_sample::test_case[{PRIVATE_VALUE}]", "id": PRIVATE_VALUE}],
        "stderr": PRIVATE_VALUE,
    }


def test_pytest_counts_one_test_even_if_teardown_also_fails(tmp_path):
    xml = tmp_path / "pytest.xml"
    xml.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_sample" name="test_ok"/>'
        '<testcase classname="tests.test_sample" name="test_bad"><failure>raw failure</failure>'
        '</testcase><testcase classname="tests.test_sample" name="test_bad"><error>raw error</error>'
        '</testcase><testcase classname="tests.test_sample" name="test_skip"><skipped/></testcase>'
        '</testsuite></testsuites>',
        encoding="utf-8",
    )
    counts, problems = pytest_results(xml)

    assert counts == {"passed": 1, "failed": 1, "skipped": 1}
    name = "tests.test_sample::test_bad"
    assert problems == [{"name": name, "id": problem_id(name)}]


def test_public_report_contains_only_allowed_fields_and_values():
    applied = initial_applied("not_run")
    applied["settings"] = {"goals": [32184724], "login": PRIVATE_VALUE}
    applied["checks"].update(
        account_access={"status": "failed", "reason": "permission_denied", "message": PRIVATE_VALUE},
        vat={"status": PRIVATE_VALUE, "reason": PRIVATE_VALUE},
    )
    automated = automated_with_failure()
    report = {
        "branch": BRANCH, "commit": COMMIT, "pull_request": 2,
        "started_at": "2026-12-08T11:00:00+00:00",
        "finished_at": "2026-12-08T11:01:00+00:00",
        "duration_seconds": 60,
        "automated": automated, "applied": applied, "pending_acceptance": [PRIVATE_VALUE],
    }
    summary = public_report(report)
    body = comment_body(report)

    assert body.startswith(COMMENT_MARKER)
    assert summary["commit"] == COMMIT
    assert summary["pull_request"] == 2
    assert summary["automated"]["tests"] == {"passed": 12, "failed": 1, "skipped": 2}
    assert summary["automated"]["problem_ids"] == [problem_id(automated["problems"][0]["name"])]
    assert summary["applied"]["account_access"] == {"status": "failed", "reason": "permission_denied"}
    assert summary["applied"]["vat"] == {"status": "unconfirmed"}
    assert {"automated.pytest", "account_access", "vat"} <= set(summary["pending_acceptance"])
    assert all(text not in body for text in (PRIVATE_VALUE, BRANCH, "32184724", '"settings"'))


def test_failed_checks_can_publish_to_pr_without_git_writes(tmp_path, monkeypatch):
    sent = []
    calls = []

    def command_output(_root, *args, body=None):
        calls.append(args)
        match args[:3]:
            case ("gh", "pr", "view"):
                return json.dumps({"state": "OPEN", "headRefOid": COMMIT, "headRefName": BRANCH})
            case ("gh", "pr", "comment"):
                sent.append(body)
                return "https://github.com/alexpovstin/direct-module/pull/2#issuecomment-42"
        raise AssertionError(f"Unexpected command: {args}")

    monkeypatch.setattr(test_run, "ROOT", tmp_path)
    monkeypatch.setattr(test_run, "git_state", lambda _: (COMMIT, BRANCH, True))
    monkeypatch.setattr(test_run, "run_automated", lambda _: automated_with_failure())
    monkeypatch.setattr(test_run, "command_output", command_output)
    monkeypatch.setattr("builtins.input", lambda _: "да")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(sys, "argv", ["test_run", "--automated-only", "--publish", "--pr", "2"])

    assert test_run.main() == 1
    assert len(sent) == 1
    assert PRIVATE_VALUE not in sent[0] and BRANCH not in sent[0]
    assert [cmd[:4] for cmd in calls] == [("gh", "pr", "view", "2"), ("gh", "pr", "comment", "2")]
    path, = (tmp_path / ".test-reports").glob("*.json")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["branch"] == BRANCH
    assert report["automated"]["tests"]["failed"] == 1
    assert report["applied"]["checks"]["account_access"]["reason"] == "automated_only"


def test_windows_ci_does_not_open_local_connection(tmp_path, monkeypatch):
    def unexpected_check(*_):
        raise AssertionError("CI must use synthetic data only")

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("DIRECT_MODULE_TEST_PR", "2")
    monkeypatch.setenv("GITHUB_HEAD_REF", "synthetic-branch")
    monkeypatch.setattr(test_run, "ROOT", tmp_path)
    monkeypatch.setattr(test_run, "git_state", lambda _: (COMMIT, None, True))
    monkeypatch.setattr(test_run, "run_automated", lambda _: {
        "checks": dict.fromkeys(AUTOMATED_CHECKS, "passed"),
        "tests": {"passed": 1, "failed": 0, "skipped": 0},
        "problems": [],
    })
    monkeypatch.setattr(test_run, "verify_statistics", unexpected_check)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(sys, "argv", ["test_run"])

    assert test_run.main() == 0
    path, = (tmp_path / ".test-reports").glob("*.json")
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["pull_request"] == 2
    assert report["branch"] == "synthetic-branch"
    assert report["applied"]["checks"]["account_access"]["reason"] == "automated_only"


def test_publication_checks_that_target_pr_still_has_the_tested_commit(tmp_path, monkeypatch):
    def command_output(_root, *args, **_):
        assert args[:3] == ("gh", "pr", "view")
        return json.dumps({"state": "OPEN", "headRefOid": "0" * 40, "headRefName": BRANCH})

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _: "да")
    monkeypatch.setattr(test_run, "command_output", command_output)

    report = {
        "commit": COMMIT, "branch": BRANCH, "pull_request": 2, "clean_checkout": True,
        "started_at": "2026-12-08T11:00:00+00:00", "finished_at": "2026-12-08T11:01:00+00:00",
        "duration_seconds": 60, "automated": automated_with_failure(),
        "applied": initial_applied("automated_only"),
    }
    assert not test_run.publish(tmp_path, report)
