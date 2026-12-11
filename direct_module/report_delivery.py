"""Local report storage, run tracking, and Telegram delivery."""

import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import Field, PositiveInt, field_validator, model_validator

from .errors import ModuleError
from .report_layout import ReportLayout
from .schemas import Input, Name


class Timer(Input):
    name: Name
    report_id: PositiveInt
    at: time
    timezone: str = Field(max_length=80)
    weekdays: list[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    recipient: str
    enabled: bool = False

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Укажите часовой пояс IANA, например Europe/Moscow.") from None
        return value

    @field_validator("recipient")
    @classmethod
    def validate_recipient(cls, value):
        if not re.fullmatch(r"-?[1-9][0-9]{0,18}", value):
            raise ValueError("Укажите числовой ID согласованного Telegram-чата.")
        return value

    @model_validator(mode="after")
    def check_schedule(self):
        if self.at.tzinfo or self.at.second or self.at.microsecond:
            raise ValueError("Укажите время в формате ЧЧ:ММ и отдельный часовой пояс.")
        if len(set(self.weekdays)) != len(self.weekdays) or not all(0 <= n < 7 for n in self.weekdays):
            raise ValueError("Укажите уникальные дни недели от 0 до 6.")
        return self

    def occurrence(self, now: datetime, activated: datetime) -> datetime | None:
        zone = ZoneInfo(self.timezone)
        local_day = now.astimezone(zone).date()
        for day in (local_day, local_day - timedelta(days=1)):
            local = datetime.combine(day, self.at, zone)
            due = local.astimezone(UTC)
            if (
                day.weekday() in self.weekdays and
                max(now - timedelta(hours=24), activated) < due <= now and
                due.astimezone(zone).replace(tzinfo=None) == local.replace(tzinfo=None)
            ):
                return due
        return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY, specification TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS timers (
    id INTEGER PRIMARY KEY, specification TEXT NOT NULL, activated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_runs (
    id INTEGER PRIMARY KEY,
    report_id INTEGER NOT NULL,
    timer_id INTEGER NOT NULL,
    specification TEXT NOT NULL,
    recipient TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    state TEXT NOT NULL,
    diagnostic TEXT,
    attempts INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    UNIQUE (report_id, start, end, recipient),
    UNIQUE (timer_id, scheduled_at)
);
"""

RUN_FIELDS = "id, report_id, timer_id, scheduled_at, start, end, state, diagnostic, attempts, updated_at"


class ReportStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA)
            with db:
                yield db

    def list(self) -> dict:
        with self.connect() as db:
            reports = db.execute("SELECT id, specification FROM reports ORDER BY id").fetchall()
            timers = db.execute("SELECT id, specification FROM timers ORDER BY id").fetchall()
            runs = db.execute(f"SELECT {RUN_FIELDS} FROM report_runs ORDER BY id DESC LIMIT 50").fetchall()
        return {
            "reports": [
                {"id": row["id"], **ReportLayout.model_validate_json(row["specification"]).model_dump()}
                for row in reports
            ],
            "timers": [
                {"id": row["id"], **Timer.model_validate_json(row["specification"]).model_dump(mode="json")}
                for row in timers
            ],
            "runs": [dict(row) for row in runs],
        }

    def save_report(self, layout: ReportLayout, identifier: int | None):
        return self._save("reports", layout.model_dump_json(), identifier)

    def save_timer(self, timer: Timer, identifier: int | None, now: datetime):
        self.report(timer.report_id)
        return self._save("timers", timer.model_dump_json(), identifier, now.isoformat())

    def _save(self, table, specification, identifier, activated=None):
        with self.connect() as db:
            extra = ", activated" if activated is not None else ""
            values = (specification,) if activated is None else (specification, activated)
            if identifier is None:
                db.execute(
                    f"INSERT INTO {table} (specification{extra}) VALUES ({','.join('?' for _ in values)})",
                    values,
                )
                identifier = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            elif table == "timers":
                changed = db.execute(
                    "UPDATE timers SET specification=?, activated=? WHERE id=?", (*values, identifier),
                )
                if not changed.rowcount:
                    raise ModuleError("not_found", "Таймер не найден.", 404)
            elif not db.execute("UPDATE reports SET specification=? WHERE id=?", (*values, identifier)).rowcount:
                raise ModuleError("not_found", "Отчёт не найден.", 404)
        return {"id": identifier}

    def report(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT specification FROM reports WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ModuleError("not_found", "Отчёт не найден.", 404)
        return ReportLayout.model_validate_json(row["specification"])

    def timer(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT specification FROM timers WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ModuleError("not_found", "Таймер не найден.", 404)
        return Timer.model_validate_json(row["specification"])

    def scheduled(self, now):
        with self.connect() as db:
            rows = db.execute("SELECT id, specification, activated FROM timers ORDER BY id").fetchall()
        for row in rows:
            timer = Timer.model_validate_json(row["specification"])
            if timer.enabled and (due := timer.occurrence(now, datetime.fromisoformat(row["activated"]))):
                yield row["id"], timer, due

    def claim(self, timer_id, timer, scheduled_at, layout):
        start, end = layout.period.resolve(scheduled_at)
        updated = datetime.now(UTC).isoformat()
        with self.connect() as db:
            cursor = db.execute(
                """INSERT INTO report_runs
                   (report_id, timer_id, specification, recipient, scheduled_at, start, end, state, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'sending', ?)
                   ON CONFLICT DO NOTHING""",
                (timer.report_id, timer_id, layout.model_dump_json(), timer.recipient,
                 scheduled_at.isoformat(), start.isoformat(), end.isoformat(), updated),
            )
            row = db.execute(
                """SELECT * FROM report_runs WHERE (timer_id=? AND scheduled_at=?)
                   OR (report_id=? AND start=? AND end=? AND recipient=?)
                   ORDER BY (timer_id=? AND scheduled_at=?) DESC LIMIT 1""",
                (timer_id, scheduled_at.isoformat(), timer.report_id, start.isoformat(),
                 end.isoformat(), timer.recipient, timer_id, scheduled_at.isoformat()),
            ).fetchone()
        return row, cursor.rowcount == 1

    def claim_retry(self, identifier):
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE report_runs SET state='sending', diagnostic=NULL, attempts=attempts+1,
                   updated_at=? WHERE id=? AND state='failed'""",
                (datetime.now(UTC).isoformat(), identifier),
            )
            row = db.execute("SELECT * FROM report_runs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ModuleError("not_found", "Выпуск не найден.", 404)
        return row, cursor.rowcount == 1

    def finish(self, identifier, state, diagnostic):
        with self.connect() as db:
            db.execute(
                "UPDATE report_runs SET state=?, diagnostic=?, updated_at=? WHERE id=?",
                (state, diagnostic, datetime.now(UTC).isoformat(), identifier),
            )

    def result(self, identifier):
        with self.connect() as db:
            return dict(db.execute(f"SELECT {RUN_FIELDS} FROM report_runs WHERE id=?", (identifier,)).fetchone())


def telegram_send(image: bytes, recipient: str) -> tuple[str, str | None]:
    token = os.environ.get("DIRECT_MODULE_TELEGRAM_BOT_TOKEN", "")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        return "failed", "telegram_token_required"
    try:
        with httpx.Client(timeout=httpx.Timeout(30, connect=5), trust_env=False) as http:
            response = http.post(
                f"https://api.telegram.org/bot{token}/sendPhoto", data={"chat_id": recipient},
                files={"photo": ("report.png", image, "image/png")},
            )
        payload = response.json()
    except httpx.ConnectError:
        return "failed", "telegram_connect"
    except (httpx.RequestError, ValueError):
        return "uncertain", "telegram_result_unknown"
    if isinstance(payload, dict):
        if response.is_success and payload.get("ok") is True:
            return "sent", None
        if response.status_code in {400, 401, 403, 404, 429} and payload.get("ok") is False:
            return "failed", "telegram_rejected"
    return "uncertain", "telegram_result_unknown"


class Delivery:
    def __init__(self, store, render, send=telegram_send):
        self.store = store
        self.render = render
        self.send = send

    def run(self, timer_id, timer, scheduled_at):
        row, claimed = self.store.claim(timer_id, timer, scheduled_at, self.store.report(timer.report_id))
        return self._deliver(row, claimed)

    def retry(self, identifier):
        return self._deliver(*self.store.claim_retry(identifier))

    def _deliver(self, row, claimed):
        if claimed:
            try:
                layout = ReportLayout.model_validate_json(row["specification"])
                image = self.render(layout, datetime.fromisoformat(row["scheduled_at"]))
            except ModuleError as error:
                self.store.finish(row["id"], "failed", error.code)
            except Exception:
                self.store.finish(row["id"], "failed", "report_render_failed")
            else:
                try:
                    state, diagnostic = self.send(image, row["recipient"])
                except Exception:
                    state, diagnostic = "uncertain", "telegram_result_unknown"
                self.store.finish(row["id"], state, diagnostic)
        return self.store.result(row["id"])

    def tick(self, now):
        if not self.store.path.is_file():
            return
        for identifier, timer, due in self.store.scheduled(now):
            try:
                self.run(identifier, timer, due)
            except ModuleError:
                # A fixed date may be in the future at the scheduled instant.
                continue
