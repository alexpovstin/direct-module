"""Local commands for the daily history pilot."""

import argparse
import json
import sys
from datetime import date

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .db import open_engine, transaction
from .errors import ModuleError
from .history import check_goal_conversions, history_status, sync_history
from .models import Account, Connection, Permission
from .secrets import EncryptedSecrets
from .yandex_common import YandexTransport
from .yandex_v5 import DirectV5


def positive_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19 or not 0 < int(value) < 2**63:
        raise argparse.ArgumentTypeError("Нужен положительный числовой ID.")
    return int(value)


def expected_conversions(value: str) -> tuple[int, int]:
    goal, _, count = value.partition("=")
    if not count.isascii() or not count.isdecimal() or len(count) > 20:
        raise argparse.ArgumentTypeError("Укажите ID цели и число из кабинета в формате ID=ЧИСЛО.")
    return positive_id(goal), int(count)


def main() -> int:
    parser = argparse.ArgumentParser(description="Дневная история Яндекс Директа в SQLite")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("accounts", help="показать аккаунты с разрешением на чтение расходов")
    sync = commands.add_parser("sync", help="загрузить или обновить историю")
    status = commands.add_parser("status", help="показать полноту истории")
    check = commands.add_parser("check-goals", help="сверить конверсии с API за один день")
    for command in (sync, status, check):
        command.add_argument("--account", type=positive_id, required=True, help="локальный ID аккаунта")
    sync.add_argument("--goal", action="append", type=positive_id, help="ID цели, можно повторять")
    sync.add_argument("--vat", choices=("included", "excluded"), help="режим НДС")
    sync.add_argument("--attribution", type=str.upper, help="модель атрибуции, для новой истории AUTO")
    sync.add_argument("--from", dest="date_from", type=date.fromisoformat, help="начало периода YYYY-MM-DD")
    sync.add_argument("--to", dest="date_to", type=date.fromisoformat, help="конец периода YYYY-MM-DD")
    status.add_argument("--date", type=date.fromisoformat, help="показать значения за выбранный день")
    check.add_argument("--date", type=date.fromisoformat, required=True, help="дата отчёта YYYY-MM-DD")
    check.add_argument(
        "--expect", type=expected_conversions, action="append", required=True, metavar="ID=ЧИСЛО",
        help="ID цели и число конверсий в кабинете, можно повторять для разных целей",
    )
    args = parser.parse_args()
    period = None
    if args.command == "sync":
        if (args.date_from is None) != (args.date_to is None):
            parser.error("Укажите обе даты через --from и --to.")
        if args.date_from is not None:
            period = (args.date_from, args.date_to)
    if args.command == "check-goals":
        expected = dict(args.expect)
        if len(expected) != len(args.expect):
            parser.error("Укажите каждую цель один раз.")

    engine = None
    try:
        settings = Settings.from_env()
        if not settings.database.is_file():
            raise ModuleError("database_missing", "Локальная база Direct Module не найдена.")
        engine = open_engine(settings.database, read_only=args.command != "sync")
        if args.command in {"sync", "check-goals"}:
            with httpx.Client(timeout=httpx.Timeout(10, connect=5), trust_env=False) as http:
                direct = DirectV5(YandexTransport(http))
                secrets = EncryptedSecrets(settings.master_key)
                if args.command == "sync":
                    result = sync_history(
                        engine, secrets, direct, args.account,
                        goals=tuple(args.goal) if args.goal else None, vat=args.vat,
                        attribution=args.attribution, period=period,
                    )
                else:
                    result = check_goal_conversions(engine, secrets, direct, args.account, args.date, expected)
        else:
            with transaction(engine) as session:
                if args.command == "status":
                    result = history_status(session, args.account, day=args.date)
                else:
                    rows = session.execute(
                        select(Account.id, Account.login, Connection.name)
                        .join(Connection, Connection.id == Account.connection_id)
                        .join(Permission, Permission.target_id == Account.id)
                        .where(Permission.principal == "local", Permission.operation == "get_spending")
                        .order_by(Account.id),
                    )
                    result = {"accounts": [
                        {"account": account_id, "login": login, "connection": name}
                        for account_id, login, name in rows
                    ]}
    except ModuleError as error:
        print(json.dumps(error.public(), ensure_ascii=False), file=sys.stderr)
        return 1
    except (OSError, SQLAlchemyError):
        print(
            "Не удалось открыть или обновить SQLite. Проверьте путь к базе и применённые миграции.",
            file=sys.stderr,
        )
        return 1
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(args.command == "sync" and (not result["active"] or bool(result["missing_report_days"])))


if __name__ == "__main__":
    raise SystemExit(main())
