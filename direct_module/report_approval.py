"""Bind a local operator's timer approval to the exact publication scope."""

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .catalog import permitted
from .models import Account, AuditEntry, Organization
from .report_delivery import Timer, approval_required
from .report_layout import ReportLayout


def approval(engine, timer: Timer, layout: ReportLayout) -> dict:
    identity = None
    source = "Демонстрационные данные"
    if layout.account_id:
        with Session(engine) as session:
            account = session.get(Account, layout.account_id)
            if not account or not account.organization_id or not permitted(
                session, "local", "get_spending", account.id
            ):
                raise approval_required()
            org = session.get(Organization, account.organization_id)
            if not org:
                raise approval_required()
            revision = session.scalar(select(func.max(AuditEntry.id)).where(
                AuditEntry.operation == "delivery_scope_changed", AuditEntry.target_id == account.id,
            ))
            identity = [org.id, account.connection_id, account.yandex_client_id, account.login, revision]
            source = f"{org.name} · {account.login}"
    # Content fingerprint, not a credential. Only the local admin can approve.
    material = [identity, timer.report_id, timer.recipient, layout.model_dump(mode="json")]
    digest = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    return {"source": source, "report": layout.name, "confirmation": digest}


def validate_approval(engine, timer: Timer, layout: ReportLayout):
    expected = approval(engine, timer, layout)["confirmation"]
    if timer.confirmation != expected:
        raise approval_required()
