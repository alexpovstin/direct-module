"""Synthetic-only journal and clock for the contract monitor (#15)."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .contract_monitor import (
    ContractPlan,
    FactDay,
    Facts,
    Identity,
    Milestone,
    MonitorReport,
    PlanDay,
    Scope,
    aware,
    compare,
    days,
)


if TYPE_CHECKING:
    from .report_snapshot import ReportSnapshot


def from_demo_report(
    plan: ContractPlan, scope: Scope, snapshot: "ReportSnapshot", through: date
) -> Facts:
    """Adapt an existing synthetic Direct Module snapshot without reading or sending data."""
    report = snapshot.report((plan.start, through))
    if (
        not report.demo or snapshot.plan.account_id is not None
        or (report.start, report.end) != (plan.start, through)
        or snapshot.plan.timezone != plan.timezone
        or (report.currency, report.vat) != (plan.currency, plan.vat)
        or {row.scope for row in plan.daily} != {scope}
    ):
        raise ValueError("only a matched one-scope demo snapshot is supported")
    facts = []
    for row in report.rows:
        cents = None if row.cost is None else row.cost * 100
        if cents is not None and (not cents.is_finite() or cents != cents.to_integral_value()):
            raise ValueError("report cost is not an exact number of kopecks")
        facts.append(FactDay(row.day, scope, None if cents is None else int(cents)))
    # Raw Reports API conversion counts are not qualified deduplicated lead identities.
    return Facts(plan.identity, through, report.generated_at, tuple(facts), plan.timezone,
                 source="synthetic-report-snapshot")


def _jsonable(value: object) -> str:
    return json.dumps(value, default=str, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(data: str) -> str:
    return sha256(data.encode("utf-8")).hexdigest()


def _rub(value: int | Decimal | None) -> str:
    if value is None:
        return "—"
    return f"{Decimal(value) / 100:,.2f} ₽".replace(",", " ")


LABELS = {
    "ok": "Сверка выполнена",
    "partial": "Факт неполный: итог не подтверждён",
    "missing": "Нет данных для сверки",
    "stale": "Данные устарели: выводы не сделаны",
    "source_unavailable": "Источник недоступен: сверка не выполнена",
    "overspend": "Расход выше темпа",
    "underspend": "Расход ниже темпа",
    "unplanned_spend": "Есть расход при нулевом плане",
    "monthly_limit_exceeded": "Месячный лимит превышен",
    "monthly_limit_risk": "При сохранении остатка плана лимит под угрозой",
    "no_qualified_leads": "Нет квалифицированных лидов при ненулевом расходе",
    "lead_data_unavailable": "Данные по лидам не подтверждены",
    "cpl_above_target": "CPL выше цели",
    "data_unavailable": "Нет сопоставимого расхода",
}


def render_digest(report: MonitorReport) -> str:
    total = report.rows[0]
    pct = f"{total.difference_percent:+.2f}%" if total.difference_percent is not None else "—"
    stamp = report.observed_at.isoformat() if report.observed_at is not None else "нет"
    threshold = Decimal(report.threshold_bps) / 100
    lines = [
        f"Монитор контракта · {report.through:%d.%m.%Y} · тестовые данные",
        LABELS[report.state],
        f"Вчера: план {_rub(total.daily_plan)}, факт {_rub(total.daily_fact)}.",
        f"С начала месяца: план {_rub(total.accumulated_plan)}, "
        f"факт {_rub(total.accumulated_fact)}; отклонение {_rub(total.difference)} ({pct}).",
        f"Остаток {_rub(total.remaining)}; лиды "
        f"{total.leads if total.leads is not None else '—'}; CPL {_rub(total.cpl)}.",
        f"Источник: {report.source or 'нет'}, срез {stamp}. Порог отклонения: >{threshold}%.",
    ]
    notices: list[str] = []
    if report.state != "ok":
        notices.append("Дождаться полного свежего факта; не менять настройки кампаний.")
    else:
        for code in ("monthly_limit_exceeded", "unplanned_spend", "monthly_limit_risk",
                     "overspend", "underspend", "cpl_above_target", "no_qualified_leads",
                     "lead_data_unavailable"):
            candidates = [row for row in report.rows if code in row.signals]
            if candidates:
                row = candidates[0]
                timing = " Низкая уверенность: короткий период или малая сумма." \
                    if row.low_confidence else ""
                notices.append(f"{row.name}: {LABELS[code]}.{timing}")
    if report.overdue:
        notices.insert(0, f"Проверить просроченные директивы: {', '.join(report.overdue)}.")
    if report.suggestions:
        first = report.suggestions[0]
        if first.status == "not_feasible":
            advice = f"{first.scope.campaign}: остаток не позволяет сохранить заданные ступени."
        else:
            shelf = sum(value for _, value in first.next_flexible)
            advice = (
                f"{first.scope.campaign}: к рассмотрению {_rub(shelf)} на "
                f"{len(first.next_flexible)} гибких дней. Фиксированные дни не меняются."
            )
        notices.append(advice)
    if notices:
        for item in notices[:2]:
            lines.append(f"• {item}")
        if len(notices) > 2:
            lines.append(f"• {notices[-1]}" if report.suggestions
                         else f"• Ещё {len(notices) - 2} сигнал(а) в записи сверки.")
    else:
        lines.append("Расход в пределах плана.")
    lines.append("Изменения в Директ не отправляются.")
    return "\n".join(lines)


SCHEMA = """
CREATE TABLE IF NOT EXISTS monitor_plan (
    plan_key TEXT PRIMARY KEY, digest TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monitor_result (
    result_key TEXT NOT NULL, revision INTEGER NOT NULL,
    digest TEXT NOT NULL, payload TEXT NOT NULL,
    observed_at TEXT, checked_at TEXT NOT NULL,
    PRIMARY KEY (result_key, revision)
);
CREATE TABLE IF NOT EXISTS monitor_outbox (
    result_key TEXT PRIMARY KEY, revision INTEGER NOT NULL, text TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, delivered INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS monitor_mock_receipt (
    result_key TEXT PRIMARY KEY, text TEXT NOT NULL
);
"""


def _plan_key(plan: ContractPlan) -> str:
    return _jsonable((asdict(plan.identity), plan.start, plan.version))


def key_for(plan: ContractPlan, through: date) -> str:
    return _digest(_jsonable((_plan_key(plan), through, "contract-monitor-v1")))


class SyntheticJournal:
    """SQLite journal in a caller-controlled synthetic DB, with no external send adapter."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        self.db.executescript(SCHEMA)

    def save(self, plan: ContractPlan, report: MonitorReport) -> tuple[str, int, bool]:
        if (report.identity, report.plan_version) != (plan.identity, plan.version):
            raise ValueError("report scope mismatch")
        if not plan.start <= report.through <= plan.end:
            raise ValueError("report outside plan")
        plan_key = _plan_key(plan)
        key = key_for(plan, report.through)
        content = _jsonable(asdict(plan))
        payload = asdict(report)
        stamp = payload.pop("checked_at")
        fingerprint = _digest(_jsonable(payload))
        payload["checked_at"] = stamp
        observed = (
            report.observed_at.astimezone(timezone.utc).isoformat()
            if report.observed_at is not None else None
        )
        with self.db:
            # First write serializes a competing transaction before it reads the revision.
            self.db.execute("INSERT OR IGNORE INTO monitor_plan VALUES (?, ?, ?)",
                            (plan_key, _digest(content), content))
            stored, = self.db.execute(
                "SELECT digest FROM monitor_plan WHERE plan_key = ?", (plan_key,)
            ).fetchone()
            if stored != _digest(content):
                raise ValueError("cannot change the content of an existing plan version")
            previous = self.db.execute(
                "SELECT revision, digest FROM monitor_result WHERE result_key = ? "
                "ORDER BY revision DESC LIMIT 1", (key,)
            ).fetchone()
            if previous is not None:
                saved, existing = previous
                if existing == fingerprint:
                    return key, saved, False
                last_observed, = self.db.execute(
                    "SELECT MAX(observed_at) FROM monitor_result WHERE result_key = ?", (key,)
                ).fetchone()
                if observed and last_observed and observed < last_observed:
                    return key, saved, False
            revision = 1 if previous is None else previous[0] + 1
            self.db.execute("INSERT INTO monitor_result VALUES (?, ?, ?, ?, ?, ?)",
                            (key, revision, fingerprint, _jsonable(payload), observed,
                             stamp.astimezone(timezone.utc).isoformat()))
            self.db.execute(
                "INSERT INTO monitor_outbox (result_key, revision, text) VALUES (?, ?, ?) "
                "ON CONFLICT(result_key) DO UPDATE SET revision=excluded.revision, "
                "text=excluded.text WHERE monitor_outbox.delivered=0",
                (key, revision, render_digest(report)),
            )
        return key, revision, True

    def latest(self, plan: ContractPlan, through: date) -> dict | None:
        row = self.db.execute(
            "SELECT revision, payload FROM monitor_result WHERE result_key=? "
            "ORDER BY revision DESC LIMIT 1", (key_for(plan, through),)
        ).fetchone()
        return None if row is None else {"revision": row[0], **json.loads(row[1])}

    def send_mock(self, key: str, *, fail: bool = False, max_attempts: int = 3) -> str:
        # Receipt and delivered state are atomic in the mock, not a claim about Telegram.
        if not 1 <= max_attempts <= 5:
            raise ValueError("invalid delivery retry bound")
        with self.db:
            result = self.db.execute(
                "UPDATE monitor_outbox SET attempts=attempts+1 "
                "WHERE result_key=? AND delivered=0 AND attempts<? RETURNING text",
                (key, max_attempts),
            ).fetchone()
            if not result:
                row = self.db.execute(
                    "SELECT attempts, delivered FROM monitor_outbox WHERE result_key=?", (key,)
                ).fetchone()
                if row is None:
                    return "not_queued"
                return "already_delivered" if row[1] else "retry_limit"
            if fail:
                return "mock_delivery_failed"
            self.db.execute("INSERT INTO monitor_mock_receipt VALUES (?, ?)", (key, result[0]))
            self.db.execute("UPDATE monitor_outbox SET delivered=1 WHERE result_key=?", (key,))
        return "mock_delivered"


@dataclass(frozen=True, slots=True)
class SyntheticAccess:
    accounts: frozenset[tuple[int, int]]

    def check(self, identity: Identity) -> None:
        if (identity.organization_id, identity.account_id) not in self.accounts:
            raise PermissionError("account not authorized for this synthetic runner")


FactReader = Callable[[Identity, date], Facts | None]


@dataclass(frozen=True, slots=True)
class MockScheduler:
    check_time: time = time(4)
    digest_time: time = time(8)
    read_attempts: int = 2
    catch_up_days: int = 3

    def __post_init__(self) -> None:
        if (
            self.check_time.tzinfo is not None or self.digest_time.tzinfo is not None
            or self.check_time > self.digest_time
            or not 1 <= self.read_attempts <= 3 or not 1 <= self.catch_up_days <= 7
        ):
            raise ValueError("invalid mock scheduler settings")

    def tick(
        self,
        journal: SyntheticJournal,
        plan: ContractPlan,
        access: SyntheticAccess,
        read_synthetic: FactReader,
        now: datetime,
        *,
        fail_delivery: bool = False,
    ) -> list[tuple[date, str]]:
        """Simulate a scheduler tick; never starts a process, timer or network connection."""
        aware(now)
        access.check(plan.identity)
        local = now.astimezone(ZoneInfo(plan.timezone))
        last_closed = local.date() - timedelta(days=1)
        local_time = local.time()
        last_due = (
            last_closed if local_time >= self.check_time else last_closed - timedelta(days=1)
        )
        last_digest = (
            last_closed if local_time >= self.digest_time else last_closed - timedelta(days=1)
        )
        result = []
        first = max(plan.start, last_due - timedelta(days=self.catch_up_days - 1))
        for day in days(first, min(plan.end, last_due)):
            key = key_for(plan, day)
            queued = journal.db.execute(
                "SELECT delivered FROM monitor_outbox WHERE result_key=?", (key,)
            ).fetchone()
            if queued is not None and queued[0]:
                continue
            if queued is None or day == last_due:
                for attempt in range(self.read_attempts):
                    try:
                        facts = read_synthetic(plan.identity, day)
                        failed = False
                        break
                    except PermissionError:
                        facts = None
                        failed = True
                        break
                    except TimeoutError:
                        if attempt + 1 == self.read_attempts:
                            facts = None
                            failed = True
                try:
                    report = compare(plan, day, facts, now, source_failure=failed)
                except (ValueError, PermissionError):
                    report = compare(plan, day, None, now, source_failure=True)
                journal.save(plan, report)
            state = "queued"
            if day <= last_digest:
                state = journal.send_mock(key, fail=fail_delivery)
            result.append((day, state))
        return result


def demo_plan() -> ContractPlan:
    first, last = date(2027, 1, 1), date(2027, 1, 31)
    residents = [1000, 3000, 3000, 6000, 6000, 6000, 6000] + [375] * 24
    specialists = [1000] * 12 + [1474] * 18 + [1468]
    daily = []
    for audience, curve, fixed_days in (
        ("Жители", residents, 7), ("Профессионалы", specialists, 12)
    ):
        for channel, part in (("РСЯ", 60), ("Поиск", 40)):
            scope = Scope(audience, channel, f"{audience} · {channel}", "Тестовая группа")
            daily.extend(PlanDay(day, scope, rub * part, i < fixed_days) for i, (day, rub) in
                         enumerate(zip(days(first, last), curve, strict=True)))
    return ContractPlan(
        Identity(1, 1, "demo"), "v1", first, last, tuple(daily), 8_000_000,
        minimum_plan_for_confidence=100_000,
        milestones=(Milestone("Проверить тестовые кампании", first),),
    )


def main() -> None:
    plan = demo_plan()
    local = ZoneInfo(plan.timezone)
    through = date(2027, 1, 7)
    now = datetime(2027, 1, 8, 8, tzinfo=local)
    for scenario, factor in (("Норма", 100), ("+6%", 106), ("−6%", 94), ("Нет данных", None)):
        with sqlite3.connect(":memory:") as db:
            journal = SyntheticJournal(db)

            def reader(identity: Identity, day: date) -> Facts | None:
                if factor is None:
                    return None
                return Facts(
                    identity, day,
                    datetime.combine(day + timedelta(days=1), time(4), tzinfo=local),
                    tuple(FactDay(
                        row.day, row.scope, row.spend * factor // 100,
                        (f"demo-{index}",) if row.spend else (),
                    ) for index, row in enumerate(plan.daily) if row.day <= day),
                    completed_milestones=("Проверить тестовые кампании",),
                    qualified_leads_final=True,
                )

            MockScheduler(catch_up_days=1).tick(
                journal, plan, SyntheticAccess(frozenset({(1, 1)})), reader, now
            )
            message, = db.execute("SELECT text FROM monitor_mock_receipt WHERE result_key=?",
                                  (key_for(plan, through),)).fetchone()
            print(f"\n=== {scenario} ===\n{message}")


if __name__ == "__main__":
    main()
