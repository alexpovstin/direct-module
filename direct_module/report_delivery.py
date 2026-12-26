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
    confirmation: str | None = Field(default=None, max_length=64)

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
CREATE TABLE IF NOT EXISTS run_approvals (
    run_id INTEGER PRIMARY KEY, confirmation TEXT NOT NULL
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
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'preparing', ?)
                   ON CONFLICT DO NOTHING""",
                (timer.report_id, timer_id, layout.model_dump_json(), timer.recipient,
                 scheduled_at.isoformat(), start.isoformat(), end.isoformat(), updated),
            )
            if cursor.rowcount and timer.confirmation:
                db.execute("INSERT INTO run_approvals VALUES (?, ?)", (cursor.lastrowid, timer.confirmation))
            row = db.execute(
                """SELECT * FROM report_runs WHERE (timer_id=? AND scheduled_at=?)
                   OR (report_id=? AND start=? AND end=? AND recipient=?)
                   ORDER BY (timer_id=? AND scheduled_at=?) DESC LIMIT 1""",
                (timer_id, scheduled_at.isoformat(), timer.report_id, start.isoformat(),
                 end.isoformat(), timer.recipient, timer_id, scheduled_at.isoformat()),
            ).fetchone()
        return row, cursor.rowcount == 1

    def pending_retry(self, identifier):
        with self.connect() as db:
            return db.execute(
                """SELECT r.*, a.confirmation FROM report_runs r
                   LEFT JOIN run_approvals a ON a.run_id=r.id
                   WHERE r.id=? AND r.state='failed'""", (identifier,),
            ).fetchone()

    def claim_retry(self, identifier):
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE report_runs SET state='preparing', diagnostic=NULL, attempts=attempts+1,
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
            row = db.execute(f"SELECT {RUN_FIELDS} FROM report_runs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ModuleError("not_found", "Выпуск не найден.", 404)
        return dict(row)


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


def approval_required():
    return ModuleError(
        "approval_required",
        "Проверьте организацию, доступ, версию отчёта и чат. Согласуйте таймер заново.", 409,
    )


class Delivery:
    def __init__(self, store, render, send=telegram_send, *, validate=None):
        self.store = store
        self.render = render
        self.send = send
        self.validate = validate

    @contextmanager
    def exclusive(self):
        # A separate SQLite lock leaves the journal readable during rendering.
        # The OS releases it even if the process exits without cleanup.
        lock = self.store.path.with_suffix(".lock.sqlite3")
        with closing(sqlite3.connect(lock, timeout=0)) as db:
            try:
                db.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError as error:
                raise ModuleError("delivery_busy", "Дождитесь завершения выпуска.", 409) from error
            yield

    def recover(self):
        if not self.store.path.is_file():
            return
        with self.exclusive(), self.store.connect() as db:
            db.execute(
                """UPDATE report_runs SET diagnostic='interrupted_' || state,
                   state='review', updated_at=? WHERE state IN ('preparing', 'sending')""",
                (datetime.now(UTC).isoformat(),),
            )

    def _check(self, timer_id, timer, layout):
        if self.validate:
            if self.store.timer(timer_id) != timer or self.store.report(timer.report_id) != layout:
                raise approval_required()
            self.validate(timer, layout)
        elif layout.account_id is not None:
            raise approval_required()

    def run(self, timer_id, timer, scheduled_at):
        with self.exclusive():
            layout = self.store.report(timer.report_id)
            self._check(timer_id, timer, layout)
            row, claimed = self.store.claim(timer_id, timer, scheduled_at, layout)
            return self._deliver(row, claimed, timer)

    def retry(self, identifier):
        with self.exclusive():
            row = self.store.pending_retry(identifier)
            if row is None:
                return self.store.result(identifier)
            timer = self.store.timer(row["timer_id"])
            if (timer.recipient != row["recipient"] or timer.report_id != row["report_id"]
                    or timer.confirmation != row["confirmation"]):
                raise approval_required()
            self._check(row["timer_id"], timer, ReportLayout.model_validate_json(row["specification"]))
            return self._deliver(*self.store.claim_retry(identifier), timer)

    def _deliver(self, row, claimed, timer):
        if claimed:
            try:
                layout = ReportLayout.model_validate_json(row["specification"])
                image = self.render(layout, datetime.fromisoformat(row["scheduled_at"]))
                self._check(row["timer_id"], timer, layout)
            except ModuleError as error:
                self.store.finish(row["id"], "failed", error.code)
            except Exception:
                self.store.finish(row["id"], "failed", "report_render_failed")
            else:
                self.store.finish(row["id"], "sending", None)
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
