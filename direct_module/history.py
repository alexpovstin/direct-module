"""Manual import of completed Moscow reporting days into SQLite."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from .catalog import account_credentials, audit, require_grant, require_row
from .db import timestamp, transaction
from .errors import ModuleError
from .finance import direct_today, parse_period, reporting_period
from .models import Account, Connection, DailyAccountStat, DailyGoalConversion, HistoryProfile
from .secrets import SecretStore
from .yandex_common import unexpected
from .yandex_v5 import DailyStatistics, DirectV5, report_days

INITIAL_DAYS: Final = 30
REPORT_DAYS: Final = 7


@dataclass(frozen=True)
class HistoryScope:
    client_id: int
    currency: str
    vat: str
    attribution: str
    goals: tuple[int, ...]

    @classmethod
    def from_profile(cls, profile: HistoryProfile) -> "HistoryScope":
        return cls(
            profile.client_id, profile.currency, profile.vat, profile.attribution,
            tuple(profile.goals),
        )

    def dimensions(self) -> dict:
        return {"client_id": self.client_id, "currency": self.currency, "vat": self.vat}


def saved_day_coverage(
    session: Session, scope: HistoryScope, start: date, end: date,
) -> tuple[set[date], set[date], set[date]]:
    stats, conversions = DailyAccountStat, DailyGoalConversion
    reported = set(session.scalars(
        select(stats.day).filter_by(**scope.dimensions(), complete=True)
        .where(stats.day.between(start, end)),
    ))
    goal_days = session.execute(
        select(
            conversions.day,
            func.count().filter(conversions.complete),
            func.count().filter(conversions.complete | conversions.row_received),
        )
        .where(
            conversions.client_id == scope.client_id,
            conversions.currency == scope.currency,
            conversions.vat == scope.vat,
            conversions.attribution == scope.attribution,
            conversions.goal_id.in_(scope.goals),
            conversions.day.between(start, end),
        )
        .group_by(conversions.day),
    ).all()
    goal_count = len(scope.goals)
    complete_goals = {day for day, known, _ in goal_days if known == goal_count}
    received_goals = {day for day, _, received in goal_days if received == goal_count}
    return reported, complete_goals, received_goals


def coverage_summary(
    days: Iterable[date], statistics: set[date], conversions: set[date], conversion_rows: set[date],
) -> dict:
    complete = statistics & conversions
    loaded = statistics & conversion_rows
    missing = [
        {
            "date": day.isoformat(),
            "statistics_complete": day in statistics,
            "conversions_complete": day in conversions,
            "conversion_rows_received": day in conversion_rows,
        }
        for day in days if day not in complete
    ]
    return {
        "complete_days": len(complete),
        "statistics_complete_days": len(statistics),
        "conversions_complete_days": len(conversions),
        "loaded_days": len(loaded),
        "missing_report_days": [
            item["date"] for item in missing
            if not item["statistics_complete"] or not item["conversion_rows_received"]
        ],
        "missing_days": [item["date"] for item in missing],
        "missing_details": missing,
    }


def plan_days(
    session: Session, scope: HistoryScope, profile: HistoryProfile | None, today: date,
    period: tuple[date, date] | None,
) -> list[date]:
    recent_start, end = reporting_period(today)
    new_scope = profile is None or HistoryScope.from_profile(profile) != scope
    if period is not None:
        if new_scope:
            raise ModuleError(
                "history_period_for_existing_settings",
                "Интервал для дозагрузки применяется к уже настроенной истории.",
            )
        return list(report_days(*period))
    if new_scope:
        start = today - timedelta(days=INITIAL_DAYS)
        if profile is not None:
            start = min(start, profile.date_from)
        return list(report_days(start, end))
    # Revisit gaps and recent days. A returned conversion cell can have an unavailable value.
    requested = set(report_days(profile.date_from, end))
    statistics, _, conversion_rows = saved_day_coverage(session, scope, profile.date_from, end)
    return sorted((requested - (statistics & conversion_rows)) | set(report_days(recent_start, end)))


def report_windows(days: list[date]):
    start = end = days[0]
    for day in days[1:]:
        if (day - end).days != 1 or (day - start).days >= REPORT_DAYS:
            yield start, end
            start = day
        end = day
    yield start, end


def sqlite_integer(value: int | Decimal | None) -> int | None:
    if value is None:
        return None
    integer = int(value)
    if integer != value or not -(2**63) <= integer < 2**63:
        raise unexpected()
    return integer


def save_rows(
    session: Session, table, rows: list[dict], value_fields: tuple[str, ...],
    *, status_fields: tuple[str, ...] = (),
) -> None:
    statement = insert(table)
    updates = {
        field: func.coalesce(statement.excluded[field], table.c[field])
        for field in value_fields
    }
    # Keep the last known value through sparse responses and record the result of the latest check.
    updates.update({
        field: statement.excluded[field] for field in ("complete", "checked_at", *status_fields)
    })
    session.execute(
        statement.on_conflict_do_update(index_elements=list(table.primary_key.columns), set_=updates),
        rows,
    )


def save_daily_rows(
    session: Session, scope: HistoryScope, days: list[date], returned: dict[date, DailyStatistics],
    checked_at: str,
) -> tuple[set[date], set[date]]:
    metrics, conversions = [], []
    complete_statistics, complete_conversions = set(), set()
    dimensions = scope.dimensions()
    goal_columns = {goal: f"Conversions_{goal}_{scope.attribution}" for goal in scope.goals}
    for day in days:
        row = returned.get(day)
        impressions = sqlite_integer(row.impressions) if row is not None else None
        clicks = sqlite_integer(row.clicks) if row is not None else None
        cost = sqlite_integer(row.cost * 1_000_000) if row is not None and row.cost is not None else None
        metric_complete = None not in (impressions, clicks, cost)
        identity = {**dimensions, "day": day, "checked_at": checked_at}
        metrics.append({
            **identity,
            "impressions": impressions,
            "clicks": clicks,
            "cost_micros": cost,
            "complete": metric_complete,
        })
        if metric_complete:
            complete_statistics.add(day)

        goals_complete = True
        for goal, column in goal_columns.items():
            value = sqlite_integer(row.conversions[column]) if row is not None else None
            goals_complete = goals_complete and value is not None
            conversions.append({
                **identity,
                "goal_id": goal,
                "attribution": scope.attribution,
                "conversions": value,
                "complete": value is not None,
                "row_received": row is not None,
            })
        if goals_complete:
            complete_conversions.add(day)
    save_rows(
        session, DailyAccountStat.__table__, metrics,
        ("impressions", "clicks", "cost_micros"),
    )
    save_rows(
        session, DailyGoalConversion.__table__, conversions, ("conversions",),
        status_fields=("row_received",),
    )
    return complete_statistics, complete_conversions


def sync_history(
    engine: Engine, secrets: SecretStore, direct: DirectV5, account_id: int,
    *,
    goals: tuple[int, ...] | None = None,
    vat: str | None = None,
    attribution: str | None = None,
    period: tuple[date, date] | None = None,
    today: date | None = None,
) -> dict:
    if today is None:
        today = direct_today()
    if period is not None:
        parse_period(*period, today)
    with transaction(engine) as session:
        account = require_row(session, Account, account_id)
        require_grant(session, "local", "get_spending", account.id)
        connection = require_row(session, Connection, account.connection_id)
        profile = session.get(HistoryProfile, account.yandex_client_id)

    if profile is not None:
        goals = goals if goals is not None else tuple(profile.goals)
        vat = vat or profile.vat
        attribution = attribution or profile.attribution
    if not goals or vat not in {"included", "excluded"}:
        raise ModuleError("history_settings_required", "Укажите хотя бы одну цель и режим НДС.")
    if len(set(goals)) != len(goals) or any(
        type(goal) is not int or not 0 < goal < 2**63 for goal in goals
    ):
        raise ModuleError("history_goals_invalid", "Укажите уникальные положительные ID целей.")
    if attribution is not None and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", attribution):
        raise ModuleError("history_attribution_invalid", "Укажите код модели атрибуции.")

    token, info, login = account_credentials(secrets, direct, connection, account)
    if info.currency is None:
        raise ModuleError("report_currency_unknown", "Яндекс не подтвердил валюту отчёта.")
    if info.kind not in {"CLIENT", "SUBCLIENT"}:
        raise ModuleError("unsupported_client_type", "Яндекс не подтвердил рекламодателя.")

    scope = HistoryScope(
        info.client_id, info.currency, vat, attribution or "AUTO", tuple(sorted(goals)),
    )
    old_scope = HistoryScope.from_profile(profile) if profile is not None else None
    version = profile.revision if profile is not None else 0
    with transaction(engine) as session:
        days = plan_days(session, scope, profile, today, period)
    windows = list(report_windows(days))
    # Fetch every window before the write transaction. A failed request leaves the previous
    # import intact, including windows that succeeded earlier in this run.
    returned = {}
    for start, end in windows:
        returned.update(
            (row.day, row)
            for row in direct.statistics(
                token, login, start, end, scope.vat, goals=scope.goals, attribution=scope.attribution,
            )
        )
    with transaction(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        current = session.get(HistoryProfile, scope.client_id)
        require_grant(session, "local", "get_spending", account.id)
        saved_account = require_row(session, Account, account.id)
        saved_connection = require_row(session, Connection, saved_account.connection_id)
        if (
            (current.revision if current is not None else 0) != version
            or saved_account.connection_id != account.connection_id
            or saved_account.yandex_client_id != account.yandex_client_id
            or saved_account.route != account.route or saved_account.login != account.login
            or saved_connection.token_ciphertext != connection.token_ciphertext
        ):
            raise ModuleError(
                "history_changed", "Подключение или история изменились во время загрузки. Повторите её.", 409,
            )
        checked_at = timestamp()
        statistics, conversions = save_daily_rows(session, scope, days, returned, checked_at)
        coverage = coverage_summary(days, statistics, conversions, set(returned))
        missing = coverage["missing_days"]
        # Activate a new slice only when its requested history is complete.
        activated = current is None or scope == old_scope or not missing
        if activated:
            if current is None:
                current = HistoryProfile(client_id=scope.client_id)
                session.add(current)
            current.currency, current.vat = scope.currency, scope.vat
            current.attribution, current.goals = scope.attribution, list(scope.goals)
            first = current.date_from if old_scope == scope else None
            last = current.date_to if old_scope == scope else None
            current.date_from = min(first or days[0], days[0])
            current.date_to = max(last or days[-1], days[-1])
            if not missing:
                current.last_success_at = checked_at
        current.revision = version + 1
        partial = not activated or bool(coverage["missing_report_days"])
        audit(session, "local", "sync_daily_history", account.id, "partial" if partial else "ok")
    return {
        "active": activated,
        "checked_days": len(days),
        "received_days": len(returned),
        "not_returned_days": [day.isoformat() for day in days if day not in returned],
        **coverage,
        "ranges": [{"date_from": start.isoformat(), "date_to": end.isoformat()} for start, end in windows],
        "checked_at": checked_at,
    }


def check_goal_conversions(
    engine: Engine, secrets: SecretStore, direct: DirectV5, account_id: int,
    day: date, expected: dict[int, int],
) -> dict:
    parse_period(day, day, direct_today())
    with transaction(engine) as session:
        account = require_row(session, Account, account_id)
        require_grant(session, "local", "get_spending", account.id)
        profile = session.get(HistoryProfile, account.yandex_client_id)
        if profile is None:
            raise ModuleError("history_settings_required", "Выберите аккаунт с настроенной историей.")
        connection = require_row(session, Connection, account.connection_id)
    token, info, login = account_credentials(secrets, direct, connection, account)
    if info.kind not in {"CLIENT", "SUBCLIENT"}:
        raise ModuleError("unsupported_client_type", "Яндекс не подтвердил рекламодателя.")

    rows = direct.statistics(
        token, login, day, day, profile.vat, goals=tuple(expected), attribution=profile.attribution,
    )
    checks = []
    for position, (goal, count) in enumerate(expected.items(), 1):
        if not rows:
            result = "missing_row"
        else:
            actual = rows[0].conversions[f"Conversions_{goal}_{profile.attribution}"]
            if actual is None:
                result = "missing_value"
            else:
                result = "match" if actual == count else "different_value"
        checks.append({"position": position, "result": result})
    return {"date": day.isoformat(), "attribution": profile.attribution, "checks": checks}


def history_status(session: Session, account_id: int, *, day: date | None = None) -> dict:
    account = require_row(session, Account, account_id)
    require_grant(session, "local", "get_spending", account.id)
    profile = session.get(HistoryProfile, account.yandex_client_id)
    if profile is None:
        return {"configured": False}
    scope = HistoryScope.from_profile(profile)
    statistics, conversions, conversion_rows = saved_day_coverage(session, scope, profile.date_from, profile.date_to)
    result = {
        "configured": True,
        "currency": scope.currency,
        "vat": scope.vat,
        "attribution": scope.attribution,
        "goals": list(scope.goals),
        "date_from": profile.date_from.isoformat(),
        "date_to": profile.date_to.isoformat(),
        "last_success_at": profile.last_success_at,
        **coverage_summary(report_days(profile.date_from, profile.date_to), statistics, conversions, conversion_rows),
    }
    if day is not None:
        identity = {**scope.dimensions(), "day": day}
        stats = session.get(DailyAccountStat, identity)
        conversions = session.scalars(
            select(DailyGoalConversion).filter_by(**identity, attribution=scope.attribution)
            .where(DailyGoalConversion.goal_id.in_(scope.goals))
            .order_by(DailyGoalConversion.goal_id),
        )
        result["day"] = {
            "date": day.isoformat(),
            "statistics": {
                "impressions": stats.impressions,
                "clicks": stats.clicks,
                "cost": str(Decimal(stats.cost_micros) / 1_000_000)
                if stats.cost_micros is not None else None,
                "complete": stats.complete,
                "checked_at": stats.checked_at,
            } if stats is not None else None,
            "conversions": [
                {
                    "goal": row.goal_id, "value": row.conversions, "complete": row.complete,
                    "row_received": row.row_received, "checked_at": row.checked_at,
                }
                for row in conversions
            ],
        }
    return result
