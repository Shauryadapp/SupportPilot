"""Ticket operations. Every function runs inside a tenant-scoped transaction.

Each query also filters by tenant_id explicitly. Row-Level Security is the safety net
(see ADR 0001); the explicit filter is the first layer and helps the query planner.
"""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import tenant_session
from app.models import Membership, Ticket, TicketStatus


class TicketNotFoundError(Exception):
    pass


class InvalidAssigneeError(Exception):
    """The assignee is not a member of this workspace."""


async def _ensure_member(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    found = await session.scalar(
        select(Membership.id).where(
            Membership.tenant_id == tenant_id, Membership.user_id == user_id
        )
    )
    if found is None:
        raise InvalidAssigneeError


async def _get(
    session: AsyncSession, tenant_id: uuid.UUID, ticket_id: uuid.UUID
) -> Ticket:
    ticket = await session.scalar(
        select(Ticket).where(Ticket.id == ticket_id, Ticket.tenant_id == tenant_id)
    )
    if ticket is None:
        raise TicketNotFoundError
    return ticket


async def create_ticket(
    tenant_id: uuid.UUID,
    *,
    subject: str,
    body: str,
    assignee_id: uuid.UUID | None,
) -> Ticket:
    async with tenant_session(tenant_id) as session:
        if assignee_id is not None:
            await _ensure_member(session, tenant_id, assignee_id)
        ticket = Ticket(
            tenant_id=tenant_id, subject=subject, body=body, assignee_id=assignee_id
        )
        session.add(ticket)
        await session.flush()
        await session.refresh(ticket)  # load server-generated timestamps
    return ticket


async def list_tickets(
    tenant_id: uuid.UUID,
    *,
    status: TicketStatus | None,
    limit: int,
    offset: int,
) -> tuple[list[Ticket], int]:
    conditions = [Ticket.tenant_id == tenant_id]
    if status is not None:
        conditions.append(Ticket.status == status)

    async with tenant_session(tenant_id) as session:
        total = await session.scalar(
            select(func.count()).select_from(Ticket).where(*conditions)
        )
        rows = await session.scalars(
            select(Ticket)
            .where(*conditions)
            .order_by(Ticket.created_at.desc(), Ticket.id)
            .limit(limit)
            .offset(offset)
        )
        items = list(rows)
    return items, total or 0


async def get_ticket(tenant_id: uuid.UUID, ticket_id: uuid.UUID) -> Ticket:
    async with tenant_session(tenant_id) as session:
        return await _get(session, tenant_id, ticket_id)


async def update_ticket(
    tenant_id: uuid.UUID, ticket_id: uuid.UUID, changes: dict[str, Any]
) -> Ticket:
    async with tenant_session(tenant_id) as session:
        ticket = await _get(session, tenant_id, ticket_id)
        if changes.get("assignee_id") is not None:
            await _ensure_member(session, tenant_id, changes["assignee_id"])
        for field, value in changes.items():
            setattr(ticket, field, value)
        await session.flush()
        await session.refresh(ticket)
    return ticket


async def delete_ticket(tenant_id: uuid.UUID, ticket_id: uuid.UUID) -> None:
    async with tenant_session(tenant_id) as session:
        ticket = await _get(session, tenant_id, ticket_id)
        await session.delete(ticket)
