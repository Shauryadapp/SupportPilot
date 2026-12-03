import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.db.session import SessionLocal, tenant_session
from app.models import Tenant, Ticket


async def _make_tenant(name: str) -> uuid.UUID:
    async with SessionLocal() as session, session.begin():
        tenant = Tenant(name=name, slug=f"{name}-{uuid.uuid4().hex[:8]}")
        session.add(tenant)
    return tenant.id


async def _add_ticket(tenant_id: uuid.UUID, subject: str) -> None:
    async with tenant_session(tenant_id) as session:
        session.add(Ticket(tenant_id=tenant_id, subject=subject, body="body"))


async def test_tenant_only_sees_own_tickets():
    a, b = await _make_tenant("a"), await _make_tenant("b")
    await _add_ticket(a, "ticket-for-a")
    await _add_ticket(b, "ticket-for-b")

    async with tenant_session(a) as session:
        subjects = (await session.scalars(select(Ticket.subject))).all()

    assert "ticket-for-a" in subjects
    assert "ticket-for-b" not in subjects


async def test_no_tenant_context_returns_nothing():
    a = await _make_tenant("a")
    await _add_ticket(a, "visible-only-with-context")

    async with SessionLocal() as session:
        rows = (await session.scalars(select(Ticket))).all()

    assert rows == []


async def test_cannot_write_into_another_tenant():
    a, b = await _make_tenant("a"), await _make_tenant("b")

    with pytest.raises(DBAPIError):
        async with tenant_session(a) as session:
            session.add(Ticket(tenant_id=b, subject="sneaky", body="x"))
            await session.flush()
