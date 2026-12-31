from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from sqlite3 import connect
from types import SimpleNamespace
from unittest import TestCase
from zoneinfo import ZoneInfo

from direct_module.contract_monitor import (
    ContractPlan,
    CplTarget,
    FactDay,
    Facts,
    Identity,
    Milestone,
    PlanDay,
    Scope,
    compare,
    days,
)
from direct_module.contract_monitor_job import (
    MockScheduler,
    SyntheticAccess,
    SyntheticJournal,
    demo_plan,
    from_demo_report,
    key_for,
    render_digest,
)

LOCAL = ZoneInfo("Asia/Yekaterinburg")
FIRST = date(2027, 1, 1)
END = date(2027, 1, 31)
NEXT = datetime(2027, 1, 2, 8, tzinfo=LOCAL)
SCOPE = Scope("Жители", "РСЯ", "РК 1", "Группа 1")
WHO = Identity(41, 52, "example")
ACCESS = SyntheticAccess(frozenset({(41, 52)}))


def sample(amount=10_000):
    return ContractPlan(WHO, "v1", FIRST, END, tuple(
        PlanDay(day, SCOPE, amount, day.day <= 2) for day in days(FIRST, END)
    ), 31 * amount, milestones=(Milestone("Черновики", FIRST),))


def source(through=FIRST, costs=10_000, leads=(), **changes):
    return replace(Facts(
        WHO, through, datetime.combine(through + timedelta(days=1), time(4), tzinfo=LOCAL),
        tuple(FactDay(day, SCOPE, costs, leads) for day in days(FIRST, through)),
        qualified_leads_final=True,
    ), **changes)


class CalculationTests(TestCase):
    def test_strict_threshold_in_both_directions_and_configurable(self):
        for cents, signal in [(10_499, None), (10_500, None), (10_501, "overspend"),
                              (9_501, None), (9_500, None), (9_499, "underspend")]:
            with self.subTest(cents=cents):
                report = compare(sample(), FIRST, source(costs=cents), NEXT)
                found = {"overspend", "underspend"} & set(report.rows[0].signals)
                self.assertEqual(found, {signal} if signal else set())
        report = compare(replace(sample(), threshold_bps=200), FIRST, source(costs=10_201), NEXT)
        self.assertIn("overspend", report.rows[0].signals)
        self.assertTrue(report.rows[0].low_confidence)

    def test_zero_planned_zero_spend_and_missing_are_distinct(self):
        for costs, state, signal in [(0, "ok", None), (6, "ok", "unplanned_spend"),
                                     (None, "partial", "data_unavailable")]:
            with self.subTest(costs=costs):
                report = compare(sample(0), FIRST, source(costs=costs), NEXT)
                self.assertEqual(report.state, state)
                self.assertIsNone(report.rows[0].difference_percent)
                self.assertNotIn("underspend", report.rows[0].signals)
                if signal:
                    self.assertIn(signal, report.rows[0].signals)

    def test_incomplete_past_day_doesnt_zero_the_accumulated_fact(self):
        through = FIRST + timedelta(days=1)
        full = source(through, 12_000)
        report = compare(sample(), through, replace(full, daily=full.daily[1:]),
                         NEXT + timedelta(days=1))
        self.assertEqual(report.state, "partial")
        self.assertEqual(report.rows[0].daily_fact, 12_000)
        self.assertIsNone(report.rows[0].accumulated_fact)
        self.assertEqual(report.suggestions, ())

    def test_local_midnight_and_month_boundary(self):
        early_utc = datetime(2027, 1, 1, 18, 59, tzinfo=timezone.utc)
        late_utc = datetime(2027, 1, 1, 19, 0, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            compare(sample(), FIRST, None, early_utc)
        self.assertEqual(compare(sample(), FIRST, None, late_utc).state, "missing")
        feb = datetime(2027, 2, 1, 8, tzinfo=LOCAL)
        self.assertEqual(compare(sample(), END, source(END), feb).state, "ok")
        with self.assertRaises(ValueError):
            compare(sample(), date(2027, 2, 1), None, feb + timedelta(days=1))

    def test_mismatch_and_duplicates_rejected(self):
        bad_rows = (FactDay(FIRST, SCOPE, 1),) * 2
        for changes in ({"identity": Identity(99, 52, "example")}, {"vat": "excluded"},
                        {"timezone": "Europe/Moscow"}, {"currency": "USD"},
                        {"daily": bad_rows}, {"observed_at": NEXT + timedelta(seconds=1)}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare(sample(), FIRST, source(**changes), NEXT)

    def test_stale_snapshot_disallows_budget_or_cpl_claim(self):
        stale = source(costs=600, observed_at=NEXT - timedelta(hours=25))
        report = compare(sample(), FIRST, stale, NEXT)
        self.assertEqual(report.state, "stale")
        self.assertIsNone(report.rows[0].accumulated_fact)
        self.assertFalse(report.suggestions)
        self.assertIn("устарели", render_digest(report))

    def test_cpl_deduplicates_distinct_qualified_ids_and_needs_enough_volume(self):
        plan = replace(sample(), targets=(CplTarget(SCOPE, 7_000, 2),))
        through = FIRST + timedelta(days=1)
        snapshot = source(through, 11_000)
        snapshot = replace(snapshot, daily=(
            FactDay(FIRST, SCOPE, 11_000, ("same-call-form", "same-call-form")),
            FactDay(through, SCOPE, 11_000, ("same-call-form", "second-qualified")),
        ))
        report = compare(plan, through, snapshot, NEXT + timedelta(days=1))
        self.assertEqual(report.rows[0].leads, 2)
        self.assertEqual(report.rows[0].cpl, Decimal(11_000))
        self.assertIn("cpl_above_target", report.rows[-1].signals)
        unqualified = replace(snapshot, qualified_leads_final=False)
        row = compare(plan, through, unqualified, NEXT + timedelta(days=1)).rows[-1]
        self.assertIsNone(row.leads)
        self.assertIsNone(row.cpl)
        self.assertNotIn("cpl_above_target", row.signals)
        zero = compare(plan, FIRST, source(), NEXT).rows[0]
        self.assertIn("no_qualified_leads", zero.signals)
        self.assertIsNone(zero.cpl)

    def test_suggested_shelf_preserves_fixed_spend_and_scope_limits(self):
        report = compare(sample(), FIRST, source(costs=8_000), NEXT)
        suggest, = report.suggestions
        self.assertEqual(suggest.status, "review_only")
        self.assertEqual(suggest.future_fixed, 10_000)
        self.assertEqual(suggest.next_flexible[0][0], date(2027, 1, 3))
        self.assertEqual(sum(value for _, value in suggest.next_flexible) + 18_000,
                         suggest.scope_limit)
        self.assertLessEqual(max(value for _, value in suggest.next_flexible)
                             - min(value for _, value in suggest.next_flexible), 1)
        impossible = compare(sample(), FIRST, source(costs=310_001), NEXT)
        self.assertIn("monthly_limit_exceeded", impossible.rows[0].signals)
        self.assertEqual(impossible.suggestions[0].status, "not_feasible")

    def test_demo_matches_contract_total_and_breakdowns(self):
        plan = demo_plan()
        self.assertEqual(plan.limit, 8_000_000)
        self.assertEqual(sum(row.spend for row in plan.daily if row.day == FIRST), 200_000)
        self.assertEqual(sum(row.spend for row in plan.daily if row.scope.audience == "Жители"),
                         4_000_000)
        self.assertEqual(sum(row.spend for row in plan.daily if row.scope.channel == "РСЯ"),
                         4_800_000)
        self.assertEqual(sum(row.spend for row in plan.daily if
                             row.scope.audience == "Профессионалы" and row.day.day == 13),
                         147_400)

    def test_existing_demo_report_adapter_does_not_infer_qualified_leads(self):
        report = SimpleNamespace(
            demo=True, start=FIRST, end=FIRST, currency="RUB", vat="included",
            generated_at=NEXT, rows=[SimpleNamespace(day=FIRST, cost=Decimal("101.02"))],
        )
        snapshot = SimpleNamespace(
            plan=SimpleNamespace(account_id=None, timezone="Asia/Yekaterinburg"),
            report=lambda requested: report,
        )
        result = from_demo_report(sample(), SCOPE, snapshot, FIRST)
        self.assertEqual(result.daily[0].spend, 10102)
        self.assertIsNone(result.daily[0].qualified_lead_ids)
        report.demo = False
        with self.assertRaises(ValueError):
            from_demo_report(sample(), SCOPE, snapshot, FIRST)


class SchedulerTests(TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.journal = SyntheticJournal(self.db)
        self.plan = sample()
        self.mock = MockScheduler()
        self.key = key_for(self.plan, FIRST)

    def tick(self, now, reader=None, **options):
        return self.mock.tick(self.journal, self.plan, ACCESS,
                              reader or (lambda _, day: source(day)), now, **options)

    def test_simulates_night_and_morning_without_duplicate(self):
        self.assertEqual(self.tick(NEXT - timedelta(hours=5)), [])
        self.assertEqual(self.tick(NEXT - timedelta(hours=4)), [(FIRST, "queued")])
        self.assertEqual(self.tick(NEXT), [(FIRST, "mock_delivered")])
        self.assertEqual(self.tick(NEXT), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM monitor_mock_receipt").fetchone(),
                         (1,))
        latest = self.journal.latest(self.plan, FIRST)
        self.assertEqual(latest["revision"], 1)
        self.assertEqual(latest["rows"][0]["accumulated_fact"], 10_000)

    def test_missed_night_and_confirmed_not_sent_retried_with_limit(self):
        later = NEXT + timedelta(days=1)
        check = self.tick(later, fail_delivery=True)
        self.assertEqual([state for _, state in check], ["mock_delivery_failed"] * 2)
        self.assertEqual([day for day, _ in check], [FIRST, FIRST + timedelta(days=1)])
        self.assertEqual(self.tick(later), [(day, "mock_delivered") for day, _ in check])
        self.assertEqual(self.tick(later), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM monitor_mock_receipt").fetchone(),
                         (2,))
        self.assertEqual(self.journal.send_mock("unknown"), "not_queued")

    def test_synthetic_scope_isolation_and_source_timeout(self):
        calls = []

        def error(identity, day):
            calls.append((identity, day))
            raise TimeoutError("do not expose host or credentials")

        with self.assertRaises(PermissionError):
            self.mock.tick(self.journal, self.plan, SyntheticAccess(frozenset({(41, 53)})),
                           error, NEXT)
        self.assertEqual(calls, [])
        self.assertEqual(self.tick(NEXT, error), [(FIRST, "mock_delivered")])
        self.assertEqual(calls, [(WHO, FIRST)] * 2)
        latest = self.journal.latest(self.plan, FIRST)
        self.assertEqual(latest["state"], "source_unavailable")
        self.assertNotIn("credentials", str(latest))

    def test_late_correction_preserves_old_revision_and_original_delivery(self):
        initial = compare(self.plan, FIRST, source(costs=9000), NEXT)
        corrected = compare(self.plan, FIRST, source(costs=10_050, observed_at=NEXT), NEXT)
        self.assertEqual(self.journal.save(self.plan, initial)[1:], (1, True))
        self.assertEqual(self.journal.send_mock(self.key), "mock_delivered")
        self.assertEqual(self.journal.save(self.plan, corrected)[1:], (2, True))
        self.assertEqual(self.journal.save(self.plan, initial)[1:], (2, False))
        self.assertEqual(self.journal.send_mock(self.key), "already_delivered")
        self.assertEqual(self.journal.latest(self.plan, FIRST)["revision"], 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM monitor_result").fetchone(), (2,))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM monitor_mock_receipt").fetchone(),
                         (1,))

    def test_immutable_plan_version_and_delivery_stops_after_limit(self):
        self.tick(NEXT - timedelta(hours=4))
        different = replace(self.plan, threshold_bps=900)
        with self.assertRaises(ValueError):
            self.journal.save(different, compare(different, FIRST, source(), NEXT))
        self.assertEqual(self.journal.send_mock(self.key, fail=True, max_attempts=1),
                         "mock_delivery_failed")
        self.assertEqual(self.journal.send_mock(self.key, max_attempts=1), "retry_limit")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM monitor_mock_receipt").fetchone(),
                         (0,))
