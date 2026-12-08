"""Read one account's daily statistics for a local comparison with Direct."""

import argparse
import getpass
import json
import re
import sys
import warnings
from datetime import timedelta

import httpx

from .errors import ModuleError
from .finance import direct_today, reporting_period
from .yandex_common import LOGIN_PATTERN, YandexTransport
from .yandex_v5 import DirectV5


def main() -> int:
    parser = argparse.ArgumentParser(description="Дневная статистика одного аккаунта Директа")
    parser.add_argument("--period", choices=("yesterday", "last7"), required=True)
    parser.add_argument("--vat", choices=("included", "excluded"), required=True)
    parser.add_argument("--login", help="Логин рекламодателя для запроса через агентство")
    parser.add_argument("--goal", action="append", type=int, default=[], help="ID цели, повторяемый")
    parser.add_argument("--attribution", help="Код модели атрибуции Reports API, например LC")
    args = parser.parse_args()
    goals = tuple(args.goal)
    if args.login is not None and not re.fullmatch(LOGIN_PATTERN, args.login):
        parser.error("Некорректный формат логина рекламодателя.")
    if bool(goals) != bool(args.attribution):
        parser.error("Укажите --goal и --attribution вместе.")
    if len(set(goals)) != len(goals) or any(not 0 < goal < 2**63 for goal in goals):
        parser.error("ID целей должны быть уникальными положительными целыми числами.")
    if args.attribution and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", args.attribution):
        parser.error("Некорректный формат кода модели атрибуции.")

    if not sys.stdin.isatty():
        parser.error("Запустите команду в интерактивном терминале для скрытого ввода токена.")
    try:
        # Treat getpass's fallback warning as an error before it can read visible input.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("OAuth-токен Директа: ").strip()
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("Скрытый ввод OAuth-токена недоступен или отменён.", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
        print("Некорректный формат OAuth-токена.", file=sys.stderr)
        return 2

    start, end = reporting_period(direct_today())
    if args.period == "yesterday":
        start = end
    login = args.login.lower() if args.login else None
    try:
        with httpx.Client(timeout=httpx.Timeout(15, connect=5), follow_redirects=False) as http:
            direct = DirectV5(YandexTransport(http))
            account = direct.client(token, login)
            if account.kind not in {"CLIENT", "SUBCLIENT"} or account.currency is None:
                raise ModuleError(
                    "unverified_advertiser",
                    "Не удалось подтвердить рекламодателя и валюту. Для агентства задайте --login.",
                )
            rows = direct.statistics(
                token, login, start, end, args.vat, goals=goals, attribution=args.attribution
            )
    except ModuleError as error:
        print(json.dumps(error.public(), ensure_ascii=False), file=sys.stderr)
        return 1

    reported_dates = {row.day for row in rows}
    print(json.dumps({
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "timezone": "Europe/Moscow",
        "currency": account.currency,
        "vat": args.vat,
        "subscription_discount": "included",
        "goals": goals,
        "attribution": args.attribution,
        "missing_dates": [
            day.isoformat()
            for index in range((end - start).days + 1)
            if (day := start + timedelta(days=index)) not in reported_dates
        ],
        "rows": [
            {
                "date": row.day.isoformat(),
                "impressions": row.impressions,
                "clicks": row.clicks,
                "cost": str(row.cost) if row.cost is not None else None,
                "conversions": row.conversions,
            }
            for row in rows
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
