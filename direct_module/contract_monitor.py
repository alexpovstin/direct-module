"""Read-only contract calculations. All amounts are integer RUB kopecks, including VAT."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo


def days(start: date, end: date) -> tuple[date, ...]:
    return tuple(start + timedelta(days=index) for index in range((end - start).days + 1))


def money(value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError("amount must be non-negative integer kopecks")


def aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp needs a time zone")


@dataclass(frozen=True, slots=True, order=True)
class Scope:
    audience: str
    channel: str
    campaign: str
    group: str

    def __post_init__(self) -> None:
        if not all((self.audience, self.channel, self.campaign, self.group)):
            raise ValueError("empty scope")


@dataclass(frozen=True, slots=True, order=True)
class Identity:
    organization_id: int
    account_id: int
    contract_id: str

    def __post_init__(self) -> None:
        if self.organization_id < 1 or self.account_id < 1 or not self.contract_id:
            raise ValueError("invalid scope identity")


@dataclass(frozen=True, slots=True)
class PlanDay:
    day: date
    scope: Scope
    spend: int
    fixed: bool = False

    def __post_init__(self) -> None:
        money(self.spend)


@dataclass(frozen=True, slots=True)
class CplTarget:
    scope: Scope
    spend_per_lead: int
    minimum_leads: int

    def __post_init__(self) -> None:
        money(self.spend_per_lead)
        if not self.spend_per_lead or self.minimum_leads < 1:
            raise ValueError("invalid CPL target")


@dataclass(frozen=True, slots=True)
class Milestone:
    name: str
    due: date


@dataclass(frozen=True, slots=True)
class ContractPlan:
    identity: Identity
    version: str
    start: date
    end: date
    daily: tuple[PlanDay, ...]
    limit: int
    timezone: str = "Asia/Yekaterinburg"
    currency: str = "RUB"
    vat: str = "included"
    threshold_bps: int = 500
    minimum_plan_for_confidence: int = 0
    targets: tuple[CplTarget, ...] = ()
    milestones: tuple[Milestone, ...] = ()

    def __post_init__(self) -> None:
        if not self.version or self.start.day != 1 or self.end < self.start:
            raise ValueError("invalid month or plan version")
        if (self.start.year, self.start.month) != (self.end.year, self.end.month):
            raise ValueError("contract plans cover one calendar month")
        if (self.end + timedelta(days=1)).day != 1:
            raise ValueError("contract must include the complete month")
        if self.currency != "RUB" or self.vat != "included":
            raise ValueError("monitor supports comparable RUB amounts including VAT")
        if type(self.threshold_bps) is not int or not 0 <= self.threshold_bps <= 10000:
            raise ValueError("invalid threshold")
        ZoneInfo(self.timezone)
        money(self.limit)
        money(self.minimum_plan_for_confidence)
        scopes = {row.scope for row in self.daily}
        expected = {(scope, day) for scope in scopes for day in days(self.start, self.end)}
        if not scopes or len(expected) != len(self.daily):
            raise ValueError("duplicate or incomplete plan")
        if expected != {(row.scope, row.day) for row in self.daily}:
            raise ValueError("plan must specify every day, including zeros")
        if sum(row.spend for row in self.daily) != self.limit:
            raise ValueError("plan daily sum must equal the monthly limit")
        if (
            len({target.scope for target in self.targets}) != len(self.targets)
            or any(target.scope not in scopes for target in self.targets)
        ):
            raise ValueError("ambiguous CPL target")
        if len({item.name for item in self.milestones}) != len(self.milestones):
            raise ValueError("ambiguous milestone")


@dataclass(frozen=True, slots=True)
class FactDay:
    day: date
    scope: Scope
    spend: int | None
    qualified_lead_ids: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.spend is not None:
            money(self.spend)
        if self.qualified_lead_ids is not None and any(not item for item in self.qualified_lead_ids):
            raise ValueError("empty qualified lead identity")


@dataclass(frozen=True, slots=True)
class Facts:
    identity: Identity
    through: date
    observed_at: datetime
    daily: tuple[FactDay, ...]
    timezone: str = "Asia/Yekaterinburg"
    currency: str = "RUB"
    vat: str = "included"
    source: str = "synthetic"
    completed_milestones: tuple[str, ...] | None = None
    # Freshness from the source; receipt time alone cannot establish data completeness.
    qualified_leads_final: bool = False


@dataclass(frozen=True, slots=True)
class MonitorRow:
    level: str
    name: str
    daily_plan: int
    daily_fact: int | None
    accumulated_plan: int
    accumulated_fact: int | None
    difference: int | None
    difference_percent: Decimal | None
    remaining: int | None
    leads: int | None
    cpl: Decimal | None
    target_cpl: int | None
    signals: tuple[str, ...]
    low_confidence: bool


@dataclass(frozen=True, slots=True)
class Suggestion:
    scope: Scope
    status: str
    actual_to_date: int
    future_fixed: int
    scope_limit: int
    next_flexible: tuple[tuple[date, int], ...]


@dataclass(frozen=True, slots=True)
class MonitorReport:
    identity: Identity
    plan_version: str
    through: date
    threshold_bps: int
    checked_at: datetime
    observed_at: datetime | None
    source: str | None
    state: str
    rows: tuple[MonitorRow, ...]
    suggestions: tuple[Suggestion, ...]
    overdue: tuple[str, ...]
    missing_spend_rows: int


def _metrics(
    level: str,
    name: str,
    plan: ContractPlan,
    through: date,
    scopes: frozenset[Scope],
    facts: dict[tuple[date, Scope], FactDay],
    usable: bool,
    final_leads: bool,
) -> MonitorRow:
    planned = [row for row in plan.daily if row.scope in scopes]
    elapsed = [row for row in planned if row.day <= through]
    today = [row for row in elapsed if row.day == through]
    matched = [facts.get((row.day, row.scope)) for row in elapsed]
    matched_today = [facts.get((row.day, row.scope)) for row in today]
    amount = sum(row.spend for row in elapsed)
    limit = sum(row.spend for row in planned)
    daily_plan = sum(row.spend for row in today)
    spend = None
    daily_spend = None
    if usable and all(row is not None and row.spend is not None for row in matched):
        spend = sum(row.spend for row in matched)
    if usable and all(row is not None and row.spend is not None for row in matched_today):
        daily_spend = sum(row.spend for row in matched_today)
    leads = None
    if usable and final_leads and all(
        row is not None and row.qualified_lead_ids is not None for row in matched
    ):
        leads = len({lead for row in matched for lead in row.qualified_lead_ids})
    delta = spend - amount if spend is not None else None
    percent = Decimal(delta) * 100 / Decimal(amount) if amount and delta is not None else None
    cpl = Decimal(spend) / Decimal(leads) if spend is not None and leads else None
    target = next(
        (item for item in plan.targets if level == "group" and item.scope in scopes), None
    )
    signals = []
    if spend is None:
        signals.append("data_unavailable")
    else:
        if amount == 0 and spend > 0:
            signals.append("unplanned_spend")
        elif amount and abs(delta) * 10000 > amount * plan.threshold_bps:
            signals.append("overspend" if delta > 0 else "underspend")
        if spend > limit:
            signals.append("monthly_limit_exceeded")
        elif spend + sum(row.spend for row in planned if row.day > through) > limit:
            signals.append("monthly_limit_risk")
        if spend > 0 and leads == 0:
            signals.append("no_qualified_leads")
        if spend > 0 and leads is None:
            signals.append("lead_data_unavailable")
        if target and cpl is not None and leads >= target.minimum_leads:
            if spend > target.spend_per_lead * leads:
                signals.append("cpl_above_target")
    return MonitorRow(
        level, name, daily_plan, daily_spend, amount, spend, delta, percent,
        (limit - spend if spend is not None else None),
        leads, cpl, (target.spend_per_lead if target else None), tuple(signals),
        amount < plan.minimum_plan_for_confidence or through == plan.start,
    )


def compare(
    plan: ContractPlan,
    through: date,
    snapshot: Facts | None,
    now: datetime,
    *,
    max_fact_age: timedelta = timedelta(hours=12),
    source_failure: bool = False,
) -> MonitorReport:
    """Compare only complete, comparable days; historical spend never comes from estimates."""
    aware(now)
    if (
        not plan.start <= through <= plan.end
        or through >= now.astimezone(ZoneInfo(plan.timezone)).date()
    ):
        raise ValueError("only completed dates from this contract can be compared")
    if max_fact_age <= timedelta(0):
        raise ValueError("freshness must be positive")
    scopes = frozenset(row.scope for row in plan.daily)
    facts: dict[tuple[date, Scope], FactDay] = {}
    observed_at = None
    source = None
    state = "source_unavailable" if source_failure else "missing"
    if snapshot is not None:
        if source_failure:
            raise ValueError("cannot combine a snapshot with source failure")
        aware(snapshot.observed_at)
        if (
            snapshot.identity != plan.identity
            or snapshot.through != through
            or (snapshot.timezone, snapshot.currency, snapshot.vat)
            != (plan.timezone, plan.currency, plan.vat)
            or snapshot.observed_at > now
        ):
            raise ValueError("source account, dates, time zone or monetary basis do not match")
        observed_at, source = snapshot.observed_at, snapshot.source
        for row in snapshot.daily:
            key = row.day, row.scope
            if key in facts or row.scope not in scopes or not plan.start <= row.day <= through:
                raise ValueError("unexpected or duplicate fact")
            facts[key] = row
        closed_at = datetime.combine(
            through + timedelta(days=1), datetime.min.time(), tzinfo=ZoneInfo(plan.timezone)
        )
        state = "stale" if observed_at < closed_at or now - observed_at > max_fact_age else "ok"
    expected = [row for row in plan.daily if row.day <= through]
    missing = sum(
        (row.day, row.scope) not in facts or facts[row.day, row.scope].spend is None
        for row in expected
    )
    if state == "ok" and missing:
        state = "partial"
    usable = state in ("ok", "partial")
    final_leads = snapshot is not None and snapshot.qualified_leads_final
    slices = [("total", "Всего", scopes)]
    for level in ("audience", "channel", "campaign"):
        for name in sorted({getattr(scope, level) for scope in scopes}):
            slices.append((
                level, name, frozenset(scope for scope in scopes if getattr(scope, level) == name)
            ))
    for scope in sorted(scopes):
        slices.append(("group", " / ".join(
            (scope.audience, scope.channel, scope.campaign, scope.group)
        ), frozenset((scope,))))
    rows = tuple(_metrics(*item[:2], plan, through, item[2], facts, usable, final_leads)
                 for item in slices)
    suggestions = []
    if state == "ok":
        for scope, metric in zip(sorted(scopes), rows[-len(scopes):], strict=True):
            if not set(metric.signals) & {
                "overspend", "underspend", "unplanned_spend",
                "monthly_limit_risk", "monthly_limit_exceeded",
            }:
                continue
            planned = [row for row in plan.daily if row.scope == scope]
            future = [row for row in planned if row.day > through]
            fixed = sum(row.spend for row in future if row.fixed)
            flexible = sorted(row.day for row in future if not row.fixed)
            limit = sum(row.spend for row in planned)
            assert metric.accumulated_fact is not None
            delta = limit - metric.accumulated_fact - fixed
            if delta < 0 or (delta and not flexible):
                suggestions.append(Suggestion(
                    scope, "not_feasible", metric.accumulated_fact, fixed, limit, ()
                ))
            elif flexible:
                per_day, remainder = divmod(delta, len(flexible))
                suggestions.append(Suggestion(
                    scope, "review_only", metric.accumulated_fact, fixed, limit,
                    tuple((day, per_day + (index < remainder))
                          for index, day in enumerate(flexible)),
                ))
    overdue = ()
    if usable and snapshot is not None and snapshot.completed_milestones is not None:
        overdue = tuple(item.name for item in plan.milestones
                        if item.due <= through and item.name not in snapshot.completed_milestones)
    return MonitorReport(plan.identity, plan.version, through, plan.threshold_bps, now,
                         observed_at, source, state, rows, tuple(suggestions), overdue, missing)
