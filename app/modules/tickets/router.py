import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.core.security import TokenData
from app.models import Role, TicketStatus
from app.modules.auth.dependencies import ActiveMember, require_roles
from app.modules.tickets import service
from app.modules.tickets.schemas import (
    TicketCreate,
    TicketList,
    TicketOut,
    TicketUpdate,
)

router = APIRouter(prefix="/tickets", tags=["tickets"])

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
_BAD_ASSIGNEE = HTTPException(
    422,
    "Assignee must be a member of this workspace",
)


@router.post("", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
async def create_ticket(body: TicketCreate, member: ActiveMember) -> TicketOut:
    try:
        ticket = await service.create_ticket(
            member.tenant_id,
            subject=body.subject,
            body=body.body,
            assignee_id=body.assignee_id,
        )
    except service.InvalidAssigneeError:
        raise _BAD_ASSIGNEE from None
    return TicketOut.model_validate(ticket)


@router.get("", response_model=TicketList)
async def list_tickets(
    member: ActiveMember,
    status_filter: Annotated[TicketStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TicketList:
    items, total = await service.list_tickets(
        member.tenant_id, status=status_filter, limit=limit, offset=offset
    )
    return TicketList(
        items=[TicketOut.model_validate(t) for t in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{ticket_id}", response_model=TicketOut)
async def get_ticket(ticket_id: uuid.UUID, member: ActiveMember) -> TicketOut:
    try:
        ticket = await service.get_ticket(member.tenant_id, ticket_id)
    except service.TicketNotFoundError:
        raise _NOT_FOUND from None
    return TicketOut.model_validate(ticket)


@router.patch("/{ticket_id}", response_model=TicketOut)
async def update_ticket(
    ticket_id: uuid.UUID, body: TicketUpdate, member: ActiveMember
) -> TicketOut:
    try:
        ticket = await service.update_ticket(
            member.tenant_id, ticket_id, body.model_dump(exclude_unset=True)
        )
    except service.TicketNotFoundError:
        raise _NOT_FOUND from None
    except service.InvalidAssigneeError:
        raise _BAD_ASSIGNEE from None
    return TicketOut.model_validate(ticket)


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ticket(
    ticket_id: uuid.UUID,
    member: Annotated[TokenData, Depends(require_roles(Role.owner, Role.admin))],
) -> Response:
    try:
        await service.delete_ticket(member.tenant_id, ticket_id)
    except service.TicketNotFoundError:
        raise _NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
