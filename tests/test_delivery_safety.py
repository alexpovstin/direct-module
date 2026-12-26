"""Synthetic delivery boundaries. No real network, accounts or recipients."""

import multiprocessing
import os
from datetime import timedelta

import pytest
from test_report_delivery import LAYOUT, NOW, make_timer

from direct_module.errors import ModuleError
from direct_module.report_delivery import Delivery, ReportStore
from direct_module.report_layout import ReportLayout


def setup_timer(store):
    report_id = store.save_report(ReportLayout.model_validate(LAYOUT), None)["id"]
    timer = make_timer(report_id)
    store.save_timer(timer, None, NOW - timedelta(hours=1))
    return timer


def crash_worker(path, ledger, phase):
    def render(*args):
        if phase == "preparing":
            os._exit(71)
        return b"synthetic"

    def send(*args):
        with ledger.open("ab") as output:
            output.write(b"1")
            output.flush()
            os.fsync(output.fileno())
        os._exit(71)

    Delivery(ReportStore(path), render, send).tick(NOW)


@pytest.mark.parametrize("phase,count", [("preparing", 0), ("sending", 1)])
def test_restart_does_not_resend(tmp_path, phase, count):
    path = tmp_path / "reports.sqlite3"
    ledger = tmp_path / "accepted"
    ledger.touch()
    timer = setup_timer(ReportStore(path))
    worker = multiprocessing.get_context("spawn").Process(
        target=crash_worker, args=(path, ledger, phase)
    )
    worker.start()
    worker.join(30)
    assert worker.exitcode == 71
    store = ReportStore(path)
    assert store.result(1)["state"] == phase
    delivery = Delivery(store, lambda *_: b"png", lambda *_: pytest.fail("duplicate"))
    delivery.recover()
    delivery.tick(NOW + timedelta(minutes=1))
    delivery.run(1, timer, NOW)
    run = delivery.retry(1)
    assert (run["state"], run["diagnostic"], run["attempts"]) == (
        "review", "interrupted_" + phase, 1
    )
    assert ledger.read_bytes() == b"1" * count


def test_active_delivery_is_not_recovered(tmp_path):
    store = ReportStore(tmp_path / "reports.sqlite3")
    setup_timer(store)

    def render(*args):
        with pytest.raises(ModuleError, match="delivery_busy"):
            Delivery(ReportStore(store.path), render).recover()
        assert store.result(1)["state"] == "preparing"
        return b"synthetic"

    Delivery(store, render, lambda *_: ("sent", None)).tick(NOW)
    assert store.result(1)["state"] == "sent"


def test_legacy_timer_and_interrupted_run_are_preserved(tmp_path):
    store = ReportStore(tmp_path / "reports.sqlite3")
    timer = setup_timer(store)
    store.claim(1, timer, NOW, store.report(1))
    with store.connect() as db:
        db.execute("DROP TABLE run_approvals")
        db.execute("UPDATE timers SET specification=?", (timer.model_dump_json(exclude={"confirmation"}),))
        db.execute("UPDATE report_runs SET state='sending'")
    delivery = Delivery(ReportStore(store.path), lambda *_: b"x", lambda *_: pytest.fail("duplicate"))
    delivery.recover()
    delivery.recover()
    assert store.timer(1) == timer
    assert store.result(1)["diagnostic"] == "interrupted_sending"
    assert delivery.retry(1)["state"] == "review"
