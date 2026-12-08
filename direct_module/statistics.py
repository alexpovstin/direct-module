"""Guided, read-only comparison with a saved Direct account on the local PC."""

import json
import re
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .catalog import account_credentials, require_grant, require_row
from .db import open_engine
from .errors import ModuleError
from .finance import direct_today, reporting_period
from .models import Account, Connection
from .secrets import EncryptedSecrets
from .test_reporting import METRICS, REASONS, update_check
from .yandex_common import YandexTransport
from .yandex_v5 import DailyStatistics, DirectV5, report_days

METRIC_LABELS = {
    "impressions": "Показы",
    "clicks": "Клики",
    "cost": "Расход",
    "conversions": "Конверсии",
}
VAT_OPTIONS = ("excluded", "included")
PERIOD_LABELS = {"yesterday": "Вчера", "last7": "Последние 7 завершённых дней"}


def choose(question: str, *options: str) -> int | None:
    print(f"\n{question}")
    for number, option in enumerate(options, start=1):
        print(f"  {number}. {option}")
    while True:
        answer = input("Номер варианта (Enter — пропустить): ").strip()
        if not answer:
            return None
        if answer.isascii() and answer.isdecimal() and len(answer) <= len(str(len(options))):
            number = int(answer)
            if 1 <= number <= len(options):
                return number
        print("Выберите номер из списка.")


def report_error(result: dict, key: str, error: ModuleError) -> None:
    reason = error.code if error.code in REASONS else "local_error"
    status = "unconfirmed" if reason == "report_pending" else "failed"
    update_check(result, key, status, reason)
    print(error.message)
    if error.retry_after_seconds is not None:
        print(f"Повторите запуск не раньше чем через {error.retry_after_seconds} с.")


def read_vat(
    direct: DirectV5,
    token: str,
    login: str | None,
    start: date,
    end: date,
    currency: str,
    result: dict,
) -> str | None:
    print(
        "\nОткройте веб-кабинет Яндекс Директа под тем же рекламным аккаунтом.\n"
        "https://direct.yandex.ru/\n"
        "В меню «Статистика» откройте «Мастер отчётов». Этот отчёт нужен для сверки с выгрузкой.\n"
        f"Выберите {start} — {end} по Москве, группировку по дням и показатель «Расход».\n"
        "Проверьте подпись колонки и её настройки. Нам нужно учесть НДС так же, как в кабинете."
    )
    choice = choose(
        "Как в отчёте показан «Расход»?",
        "В отчёте указано «без НДС».",
        "В отчёте указано «с НДС».",
        "Пометки нет. Показать суммы в обоих режимах.",
    )
    if choice == 3:
        try:
            excluded, included = [
                direct.spending(token, login, start, end, vat) for vat in VAT_OPTIONS
            ]
        except ModuleError as error:
            report_error(result, "vat", error)
            return None
        print(f"\nДата         Без НДС ({currency})   С НДС ({currency})")
        for day in excluded:
            print(f"{day}   {value_text(excluded[day])}   {value_text(included[day])}")
        choice = choose(
            "Найдите в кабинете день с ненулевым расходом и сравните его с обеими колонками. "
            "Используйте ту же дату, валюту и фильтры. Если режим определить не удалось, нажмите Enter.",
            "Совпадает только колонка «Без НДС».",
            "Совпадает только колонка «С НДС».",
        )
    if choice is None:
        update_check(result, "vat", "unconfirmed", "settings_unknown")
        return None
    update_check(result, "vat", "passed")
    return VAT_OPTIONS[choice - 1]


def read_conversions() -> tuple[tuple[int, ...], str | None, str]:
    choice = choose(
        "В том же «Мастере отчётов» добавьте показатель «Конверсии» и проверьте его настройки.\n"
        "Цель — действие пользователя, например отправка заявки. Модель атрибуции определяет, "
        "к какому переходу отнести конверсию. Сверяем показатели с одинаковыми целями и моделью.\n"
        "Если настройки определить не удалось, нажмите Enter. Остальные показатели можно сверить.",
        "Сверить общие конверсии с настройками по умолчанию в API и кабинете.",
        "Сверить выбранные цели с одной моделью атрибуции.",
    )
    if choice == 1:
        return (), None, "default"
    if choice is None:
        return (), None, "unconfirmed"
    while True:
        parts = input("Введите ID целей через пробел (Enter — пропустить): ").split()
        if not parts:
            return (), None, "unconfirmed"
        if all(re.fullmatch(r"[1-9][0-9]{0,18}", part) for part in parts):
            goals = tuple(map(int, parts))
            if len(set(goals)) == len(goals) and all(goal < 2**63 for goal in goals):
                break
        print("Введите уникальные положительные ID целей.")
    print("Коды моделей Reports API описаны на https://yandex.ru/dev/direct/doc/ru/spec")
    while True:
        model = input("Введите код модели (например LC, Enter — пропустить): ").strip().upper()
        if not model:
            return goals, None, "unconfirmed"
        if re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", model):
            return goals, model, "selected"
        print("Введите код латиницей.")


def value_text(value: object) -> str:
    return "—" if value is None else str(value)


def show_report(
    rows: list[DailyStatistics], start: date, end: date, currency: str, vat: str
) -> None:
    vat_label = "с НДС" if vat == "included" else "без НДС"
    print(f"Дата   Показы   Клики   Расход ({currency}, {vat_label})   Конверсии")
    by_date = {row.day: row for row in rows}
    for day in report_days(start, end):
        row = by_date.get(day)
        if row is None:
            print(f"{day}   Строка отсутствует")
            continue
        conversions = ", ".join(
            f"{column}={value_text(value)}" for column, value in row.conversions.items()
        )
        print(f"{day}   {value_text(row.impressions)}   {value_text(row.clicks)}   "
              f"{value_text(row.cost)}   {conversions}")
    print("— означает, что Яндекс не передал значение. 0 означает ноль.")


def compare_metrics(
    result: dict, period: str, rows: list[DailyStatistics], *,
    date_scope: str, vat_known: bool, goals_known: bool,
) -> None:
    for metric in METRICS:
        key = f"{period}_{metric}"
        if (metric == "cost" and not vat_known) or (metric == "conversions" and not goals_known):
            update_check(result, key, "unconfirmed", "settings_unknown")
            continue
        values = (
            [value for row in rows for value in row.conversions.values()]
            if metric == "conversions" else [getattr(row, metric) for row in rows]
        )
        if all(value is None for value in values):
            update_check(result, key, "unconfirmed", "no_values")
            continue
        choice = choose(
            f"{METRIC_LABELS[metric]} {date_scope}. Значение в консоли и в кабинете совпадает?"
            if period == "yesterday"
            else f"{METRIC_LABELS[metric]} {date_scope}. Значения в консоли и в кабинете совпадают?",
            "Да, совпадение подтверждено с учётом точности отображения.",
            "Есть расхождение.",
        )
        if choice == 1:
            update_check(result, key, "passed")
        elif choice == 2:
            reason = choose(
                "Какое объяснение удалось подтвердить?",
                "Различается округление.",
                "Статистика обновилась между выгрузками.",
                "Различаются настройки отчётов.",
            )
            causes = {1: "rounding", 2: "data_updated", 3: "different_settings"}
            update_check(result, key, "failed", causes.get(reason, "difference_unexplained"))
        else:
            update_check(result, key, "unconfirmed")


def verify_statistics(
    database: Path,
    master_key: str | None,
    result: dict,
    *,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Called only by the local runner, or with an HTTP stub in synthetic tests."""
    if not database.is_file():
        update_check(result, "account_access", "failed", "database_missing")
        print("База Direct Module не найдена. Запустите проверку с тем же DIRECT_MODULE_DB, что панель.")
        return
    engine = open_engine(database, read_only=True)
    try:
        with Session(engine) as session:
            accounts = session.execute(
                select(Account.id, Account.login, Connection.name)
                .join(Connection, Connection.id == Account.connection_id)
                .order_by(Account.id)
            ).all()
        if not accounts:
            update_check(result, "account_access", "unconfirmed", "no_accounts")
            print("В базе пока нет добавленного рекламного аккаунта.")
            return
        choice = choose(
            "Выберите сохранённый аккаунт для чтения показов, кликов, расходов и конверсий.",
            *(f"{json.dumps(login, ensure_ascii=False)} ({json.dumps(name, ensure_ascii=False)})"
              for _, login, name in accounts),
        )
        if choice is None:
            return
        account_id = accounts[choice - 1].id
        with Session(engine) as session:
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            connection = require_row(session, Connection, account.connection_id)
        secrets = EncryptedSecrets(master_key)
        with httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(10, connect=5),
            trust_env=False,
            follow_redirects=False,
        ) as http:
            direct = DirectV5(YandexTransport(http))
            token, info, login = account_credentials(secrets, direct, connection, account)
            if info.kind not in {"CLIENT", "SUBCLIENT"}:
                raise ModuleError("unsupported_client_type", "Яндекс не подтвердил рекламодателя.")
            if info.currency is None:
                raise ModuleError("report_currency_unknown", "Яндекс не подтвердил валюту отчёта.")
            update_check(result, "account_access", "passed")
            start, end = reporting_period(direct_today())
            settings = result["settings"] = {
                "account_id": account_id, "currency": info.currency, "timezone": "Europe/Moscow",
                "date_from": start.isoformat(), "date_to": end.isoformat(),
            }
            print(f"Аккаунт подтверждён. Валюта {info.currency}. Даты по Москве.")
            vat = read_vat(direct, token, login, start, end, info.currency, result)
            settings["vat"] = vat
            goals, attribution, conversion_mode = read_conversions()
            settings.update(goals=goals, attribution=attribution, conversions=conversion_mode)
            goals_known = conversion_mode != "unconfirmed"
            update_check(
                result, "conversion_settings", "passed" if goals_known else "unconfirmed",
                None if goals_known else "settings_unknown",
            )
            for period, first in (("yesterday", end), ("last7", start)):
                try:
                    rows = direct.statistics(
                        token, login, first, end, vat or "excluded",
                        goals=goals if goals_known else (), attribution=attribution,
                    )
                except ModuleError as error:
                    report_error(result, f"{period}_report", error)
                    continue
                update_check(result, f"{period}_report", "passed")
                dates = str(end) if first == end else f"{first} — {end}"
                date_scope = f"за {end}" if first == end else "по каждой дате периода"
                print(
                    f"\n{PERIOD_LABELS[period]} ({dates} по Москве). "
                    f"В «Мастере отчётов» выставьте {dates}, разбивку по дням и показатели "
                    "«Показы», «Клики», «Расход» и «Конверсии»."
                )
                show_report(rows, first, end, info.currency, vat or "excluded")
                if vat is None:
                    print("Расход показан для справки, так как режим НДС не подтверждён.")
                if not goals_known:
                    print("Конверсии показаны для справки, так как их настройки не подтверждены.")
                scope = choose(
                    "В кабинете совпадают аккаунт, даты, группировка по дням и валюта? "
                    "Проверьте отсутствие фильтров по кампаниям и учёт скидки подписки.",
                    "Параметры совпадают.",
                )
                if scope == 1:
                    update_check(result, f"{period}_scope", "passed")
                    print(
                        f"Теперь сравните каждую метрику {date_scope}. "
                        "Если значение уже сверили и оно совпало, введите 1 на вопросе о метрике. "
                        "Enter оставляет её неподтверждённой."
                    )
                    compare_metrics(
                        result, period, rows, date_scope=date_scope,
                        vat_known=vat is not None, goals_known=goals_known,
                    )
                else:
                    update_check(result, f"{period}_scope", "unconfirmed", "scope_unconfirmed")
    except ModuleError as error:
        report_error(result, "account_access", error)
        if error.code == "permission_denied":
            print("Выдайте аккаунту разрешение на расходы для источника «Эта веб-панель».")
    except SQLAlchemyError:
        update_check(result, "account_access", "failed", "database_unavailable")
        print("Не удалось прочитать базу. Проверьте путь и запуск приложения с этой базой.")
    except RuntimeError:
        update_check(result, "account_access", "failed", "secret_storage_unavailable")
        print("Проверьте способ открытия хранилища токенов в настроенном приложении.")
    finally:
        engine.dispose()
