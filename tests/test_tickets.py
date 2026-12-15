import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import Role
from tests.helpers import add_member, bearer, signup_account

TICKETS = "/api/v1/tickets"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _create(client, account, **overrides) -> dict:
    payload = {"subject": "Cannot log in", "body": "The reset email never arrives."}
    payload.update(overrides)
    response = await client.post(
        TICKETS, json=payload, headers=bearer(account["access_token"])
    )
    assert response.status_code == 201, response.text
    return response.json()


def _auth(account) -> dict:
    return bearer(account["access_token"])


# --- create and read ---------------------------------------------------------


async def test_create_ticket(client):
    account = await signup_account(client)

    ticket = await _create(client, account, subject="  Printer is on fire  ")

    assert ticket["subject"] == "Printer is on fire"
    assert ticket["status"] == "open"
    assert ticket["assignee_id"] is None
    assert ticket["created_at"] and ticket["updated_at"]

    fetched = await client.get(f"{TICKETS}/{ticket['id']}", headers=_auth(account))
    assert fetched.status_code == 200
    assert fetched.json() == ticket


async def test_endpoints_require_authentication(client):
    assert (await client.get(TICKETS)).status_code == 401
    assert (
        await client.post(TICKETS, json={"subject": "x", "body": "y"})
    ).status_code == 401
    assert (await client.get(f"{TICKETS}/{uuid.uuid4()}")).status_code == 401


@pytest.mark.parametrize(
    "overrides",
    [{"subject": ""}, {"subject": "x" * 201}, {"body": ""}, {"assignee_id": "nope"}],
)
async def test_invalid_ticket_is_rejected(client, overrides):
    account = await signup_account(client)
    payload = {"subject": "Valid", "body": "Valid body"} | overrides
    response = await client.post(TICKETS, json=payload, headers=_auth(account))
    assert response.status_code == 422


async def test_unknown_ticket_is_404(client):
    account = await signup_account(client)
    response = await client.get(f"{TICKETS}/{uuid.uuid4()}", headers=_auth(account))
    assert response.status_code == 404


async def test_malformed_ticket_id_is_422(client):
    account = await signup_account(client)
    response = await client.get(f"{TICKETS}/not-a-uuid", headers=_auth(account))
    assert response.status_code == 422


# --- workspace isolation over HTTP -------------------------------------------


async def test_each_workspace_only_lists_its_own_tickets(client):
    alice = await signup_account(client)
    bob = await signup_account(client)
    await _create(client, alice, subject="alice-1")
    await _create(client, alice, subject="alice-2")
    await _create(client, bob, subject="bob-1")

    alice_list = (await client.get(TICKETS, headers=_auth(alice))).json()
    bob_list = (await client.get(TICKETS, headers=_auth(bob))).json()

    assert alice_list["total"] == 2
    assert {t["subject"] for t in alice_list["items"]} == {"alice-1", "alice-2"}
    assert bob_list["total"] == 1
    assert [t["subject"] for t in bob_list["items"]] == ["bob-1"]


async def test_other_workspace_cannot_read_change_or_delete_a_ticket(client):
    alice = await signup_account(client)
    bob = await signup_account(client)
    ticket = await _create(client, alice, subject="alice-private")
    url = f"{TICKETS}/{ticket['id']}"

    # Every attempt by Bob looks exactly like the ticket does not exist.
    assert (await client.get(url, headers=_auth(bob))).status_code == 404
    patch = await client.patch(url, json={"subject": "hacked"}, headers=_auth(bob))
    assert patch.status_code == 404
    assert (await client.delete(url, headers=_auth(bob))).status_code == 404

    # And Alice's ticket is untouched.
    still_there = await client.get(url, headers=_auth(alice))
    assert still_there.status_code == 200
    assert still_there.json()["subject"] == "alice-private"


async def test_ticket_cannot_be_assigned_across_workspaces(client):
    alice = await signup_account(client)
    bob = await signup_account(client)
    ticket = await _create(client, alice)

    # Bob is a real user, but not a member of Alice's workspace.
    created = await client.post(
        TICKETS,
        json={"subject": "s", "body": "b", "assignee_id": bob["user_id"]},
        headers=_auth(alice),
    )
    assert created.status_code == 422

    patched = await client.patch(
        f"{TICKETS}/{ticket['id']}",
        json={"assignee_id": bob["user_id"]},
        headers=_auth(alice),
    )
    assert patched.status_code == 422


# --- list: pagination and filtering ------------------------------------------


async def test_list_is_paginated_newest_first(client):
    account = await signup_account(client)
    for name in ("t1", "t2", "t3"):
        await _create(client, account, subject=name)

    page1 = (await client.get(f"{TICKETS}?limit=2", headers=_auth(account))).json()
    page2 = (
        await client.get(f"{TICKETS}?limit=2&offset=2", headers=_auth(account))
    ).json()

    assert page1["total"] == page2["total"] == 3
    assert [t["subject"] for t in page1["items"]] == ["t3", "t2"]
    assert [t["subject"] for t in page2["items"]] == ["t1"]


async def test_list_can_filter_by_status(client):
    account = await signup_account(client)
    first = await _create(client, account, subject="will-be-resolved")
    await _create(client, account, subject="stays-open")
    await client.patch(
        f"{TICKETS}/{first['id']}", json={"status": "resolved"}, headers=_auth(account)
    )

    resolved = (
        await client.get(f"{TICKETS}?status=resolved", headers=_auth(account))
    ).json()
    open_ = (await client.get(f"{TICKETS}?status=open", headers=_auth(account))).json()

    assert [t["subject"] for t in resolved["items"]] == ["will-be-resolved"]
    assert [t["subject"] for t in open_["items"]] == ["stays-open"]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "status=bogus"])
async def test_bad_list_parameters_are_rejected(client, query):
    account = await signup_account(client)
    response = await client.get(f"{TICKETS}?{query}", headers=_auth(account))
    assert response.status_code == 422


# --- update ------------------------------------------------------------------


async def test_partial_update_changes_only_what_is_sent(client):
    account = await signup_account(client)
    ticket = await _create(client, account, subject="before", body="keep this body")

    response = await client.patch(
        f"{TICKETS}/{ticket['id']}",
        json={"subject": "after", "status": "pending_human"},
        headers=_auth(account),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["subject"] == "after"
    assert body["status"] == "pending_human"
    assert body["body"] == "keep this body"
    assert body["updated_at"] >= ticket["updated_at"]


async def test_assign_and_unassign(client):
    account = await signup_account(client)
    agent = await add_member(account["tenant_id"], Role.agent)
    ticket = await _create(client, account)
    url = f"{TICKETS}/{ticket['id']}"

    assigned = await client.patch(
        url, json={"assignee_id": str(agent["user_id"])}, headers=_auth(account)
    )
    assert assigned.status_code == 200
    assert assigned.json()["assignee_id"] == str(agent["user_id"])

    unassigned = await client.patch(
        url, json={"assignee_id": None}, headers=_auth(account)
    )
    assert unassigned.status_code == 200
    assert unassigned.json()["assignee_id"] is None


@pytest.mark.parametrize(
    "payload",
    [{}, {"subject": None}, {"status": None}, {"status": "bogus"}, {"subject": ""}],
)
async def test_bad_updates_are_rejected(client, payload):
    account = await signup_account(client)
    ticket = await _create(client, account)
    response = await client.patch(
        f"{TICKETS}/{ticket['id']}", json=payload, headers=_auth(account)
    )
    assert response.status_code == 422


# --- delete and roles --------------------------------------------------------


async def test_agents_cannot_delete_but_can_work_tickets(client):
    account = await signup_account(client)
    agent = await add_member(account["tenant_id"], Role.agent)
    agent_headers = bearer(agent["token"])
    ticket = await _create(client, account)
    url = f"{TICKETS}/{ticket['id']}"

    # Agents can read and update...
    assert (await client.get(url, headers=agent_headers)).status_code == 200
    updated = await client.patch(
        url, json={"status": "resolved"}, headers=agent_headers
    )
    assert updated.status_code == 200
    # ...but not delete.
    assert (await client.delete(url, headers=agent_headers)).status_code == 403
    assert (await client.get(url, headers=_auth(account))).status_code == 200


@pytest.mark.parametrize("role", [Role.admin, Role.owner])
async def test_admins_and_owners_can_delete(client, role):
    account = await signup_account(client)
    member = await add_member(account["tenant_id"], role)
    ticket = await _create(client, account)
    url = f"{TICKETS}/{ticket['id']}"

    response = await client.delete(url, headers=bearer(member["token"]))

    assert response.status_code == 204
    assert (await client.get(url, headers=_auth(account))).status_code == 404
