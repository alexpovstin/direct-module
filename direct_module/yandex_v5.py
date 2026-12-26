import csv
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from time import sleep

from .errors import ModuleError
from .yandex_common import (
    CURRENCIES,
    YandexTransport,
    login_value,
    money,
    object_list,
    positive_id,
    response_json,
    unexpected,
    upstream_error,
)

BASE = "https://api.direct.yandex.com/json/v501"
CLIENT_FIELDS = ["Login", "ClientId", "Currency", "Type", "Settings"]


@dataclass(frozen=True)
class ClientInfo:
    login: str
    client_id: int
    currency: str | None
    kind: str
    shared_account: bool | None
    chief_login: str | None


@dataclass(frozen=True)
class DailyStatistics:
    day: date
    impressions: int | None
    clicks: int | None
    cost: Decimal | None
    conversions: Mapping[str, int | None]


def client_info(item: dict) -> ClientInfo:
    currency = item.get("Currency")
    kind = item.get("Type")
    shared = next(
        (
            setting.get("Value")
            for setting in object_list(item.get("Settings", []))
            if setting.get("Option") == "SHARED_ACCOUNT_ENABLED"
        ),
        None,
    )
    chief = next(
        (
            rep.get("Login")
            for rep in object_list(item.get("Representatives", []))
            if rep.get("Role") == "CHIEF"
        ),
        None,
    )
    return ClientInfo(
        login_value(item.get("Login")),
        positive_id(item.get("ClientId")),
        currency if isinstance(currency, str) and currency in CURRENCIES else None,
        kind if kind in ("CLIENT", "SUBCLIENT", "AGENCY") else "UNKNOWN",
        {"YES": True, "NO": False}.get(shared) if isinstance(shared, str) else None,
        login_value(chief) if chief is not None else None,
    )


def headers(token: str, login: str | None) -> dict:
    result = {"Authorization": f"Bearer {token}", "Accept-Language": "ru"}
    if login is not None:
        result["Client-Login"] = login
    return result


class DirectV5:
    def __init__(self, transport: YandexTransport, pause: Callable[[float], None] = sleep):
        self.transport = transport
        self.pause = pause

    def _get(self, service: str, token: str, login: str | None, params: dict) -> dict:
        response = self.transport.post(
            f"{BASE}/{service}",
            headers=headers(token, login),
            json={"method": "get", "params": params},
        )
        payload = response_json(response, required=response.is_success)
        error = payload.get("error")
        if error is not None or not response.is_success:
            code = error.get("error_code") if isinstance(error, dict) else None
            raise upstream_error(code, response.status_code)
        result = payload.get("result")
        if not isinstance(result, dict):
            raise unexpected()
        return result

    def client(self, token: str, login: str | None = None) -> ClientInfo:
        result = self._get(
            "clients",
            token,
            login,
            {
                "FieldNames": [*CLIENT_FIELDS, "Representatives"],
            },
        )
        clients = object_list(result.get("Clients"))
        if len(clients) != 1:
            raise ModuleError(
                "client_unverified",
                "Clients.get не подтвердил единственный рекламный аккаунт.",
                422,
            )
        info = client_info(clients[0])
        if login is not None and info.login != login:
            raise ModuleError("client_mismatch", "Яндекс вернул данные другого логина.", 403)
        return info

    def agency_clients(self, token: str) -> list[ClientInfo]:
        offset = 0
        clients = []
        while True:
            result = self._get(
                "agencyclients",
                token,
                None,
                {
                    "SelectionCriteria": {},
                    "FieldNames": CLIENT_FIELDS,
                    "Page": {"Limit": 1000, "Offset": offset},
                },
            )
            page = object_list(result.get("Clients"))
            clients.extend(client_info(item) for item in page)
            next_offset = result.get("LimitedBy")
            if next_offset is None:
                return clients
            if type(next_offset) is not int or next_offset <= offset or not page:
                raise unexpected()
            offset = next_offset

    def spending(
        self,
        token: str,
        login: str | None,
        start: date,
        end: date,
        vat: str,
    ) -> dict[date, Decimal | None]:
        fields = ["Date", "Cost"]
        raw = self._report(token, login, start, end, vat, fields)
        days = {day: Decimal(0) for day in report_days(start, end)}
        for day, cost in report_rows(raw, fields, start, end):
            days[day] = report_cost(cost)
        return days

    def statistics(
        self,
        token: str,
        login: str | None,
        start: date,
        end: date,
        vat: str,
        *,
        goals: tuple[int, ...] = (),
        attribution: str | None = None,
    ) -> list[DailyStatistics]:
        if bool(goals) != bool(attribution) or len(set(goals)) != len(goals):
            raise ValueError("Укажите уникальные цели вместе с моделью атрибуции.")
        if not 0 <= (end - start).days < 7 or vat not in {"included", "excluded"}:
            raise ValueError("Укажите период до семи дней и режим НДС.")
        fields = ["Date", "Impressions", "Clicks", "Cost", "Conversions"]
        columns = (
            [f"Conversions_{goal}_{attribution}" for goal in goals]
            if goals
            else ["Conversions"]
        )
        raw = self._report(token, login, start, end, vat, fields, goals, attribution)
        expected = [*fields[:-1], *columns]
        return [
            DailyStatistics(
                day,
                report_count(impressions),
                report_count(clicks),
                report_cost(cost),
                {column: report_count(value) for column, value in zip(columns, values, strict=True)},
            )
            for day, impressions, clicks, cost, *values in sorted(
                report_rows(raw, expected, start, end)
            )
        ]

    def _report(
        self,
        token: str,
        login: str | None,
        start: date,
        end: date,
        vat: str,
        fields: list[str],
        goals: tuple[int, ...] = (),
        attribution: str | None = None,
    ) -> bytes:
        identity = f"{login}|{start}|{end}|{vat}".encode()
        if fields != ["Date", "Cost"]:
            identity += repr((fields, goals, attribution)).encode()
        report = {
            "params": {
                "SelectionCriteria": {"DateFrom": start.isoformat(), "DateTo": end.isoformat()},
                "FieldNames": fields,
                "ReportName": "direct-module-" + sha256(identity).hexdigest()[:24],
                "ReportType": "ACCOUNT_PERFORMANCE_REPORT",
                "DateRangeType": "CUSTOM_DATE",
                "Format": "TSV",
                "IncludeVAT": "YES" if vat == "included" else "NO",
                "IncludeSubscriptionDiscount": "YES",
            }
        }
        if goals:
            report["params"]["Goals"] = list(goals)
            report["params"]["AttributionModels"] = [attribution]
        request_headers = {
            **headers(token, login),
            "processingMode": "auto",
            "returnMoneyInMicros": "true",
            "skipReportHeader": "true",
            "skipReportSummary": "true",
        }
        wait_budget = 5
        for attempt in range(3):
            response = self.transport.post(f"{BASE}/reports", headers=request_headers, json=report)
            if response.status_code == 200:
                return response.content
            if response.status_code not in {201, 202}:
                error = response_json(response, required=False).get("error")
                code = error.get("error_code") if isinstance(error, dict) else None
                raise upstream_error(code, response.status_code)
            retry_after = response.headers.get("retryIn", "")
            delay = (
                int(retry_after)
                if retry_after.isascii() and retry_after.isdecimal() and (len(retry_after) < 8)
                else 1
            )
            if attempt == 2 or delay > wait_budget:
                raise ModuleError(
                    "report_pending",
                    "Яндекс формирует отчёт. Повторите команду позже.",
                    503,
                    retry_after_seconds=delay,
                )
            self.pause(delay)
            wait_budget -= delay
        raise AssertionError("Цикл ожидания отчета завершился неожиданно.")

def report_days(start: date, end: date):
    return (start + timedelta(days=index) for index in range((end - start).days + 1))


def report_rows(raw: bytes, fields: list[str], start: date, end: date):
    seen: set[date] = set()
    try:
        rows = csv.reader(StringIO(raw.decode("utf-8-sig")), delimiter="\t", strict=True)
        header = next(rows, None)
        if header is None or sorted(header) != sorted(fields):
            raise unexpected()
        order = [header.index(field) for field in fields]
        for row in rows:
            if not row:
                continue
            if len(row) != len(fields):
                raise unexpected()
            first, *values = (row[index] for index in order)
            day = date.fromisoformat(first)
            if not start <= day <= end or day in seen:
                raise unexpected()
            seen.add(day)
            yield day, *values
    except (UnicodeError, csv.Error, ValueError):
        raise unexpected() from None


def report_cost(value: str) -> Decimal | None:
    return None if value == "--" else money(value) / Decimal(1_000_000)


def report_count(value: str) -> int | None:
    if value == "--":
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise unexpected()
    return int(value)
