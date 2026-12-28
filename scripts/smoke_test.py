"""End-to-end smoke test for a running SupportPilot server.

Usage:
    python scripts/smoke_test.py                      # http://127.0.0.1:8000
    python scripts/smoke_test.py https://your-app.onrender.com

It creates two throwaway workspaces with random names, walks through every API and
prints PASS or FAIL for each check. The exit code is 0 only if everything passed.
"""

import sys
import time
import uuid

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
API = f"{BASE}/api/v1"

results: list[tuple[str, bool]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    suffix = f"  -> {detail}" if not ok and detail else ""
    print(f"{'PASS' if ok else 'FAIL'}  {name}{suffix}")


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def signup(client: httpx.Client, label: str, run: str) -> dict:
    payload = {
        "email": f"{label}-{run}@example.com",
        "password": "a-good-password",
        "tenant_name": f"{label.title()} Support {run}",
        "tenant_slug": f"{label}-{run}",
    }
    response = client.post(f"{API}/auth/signup", json=payload)
    check(f"signup {label}: 201 Created", response.status_code == 201, response.text)
    return {**payload, **(response.json() if response.status_code == 201 else {})}


def run_checks(client: httpx.Client) -> None:
    run = uuid.uuid4().hex[:8]

    # --- health ---
    response = client.get(f"{BASE}/health")
    check("health: 200 and status ok", response.status_code == 200, response.text)

    # --- signup ---
    alice = signup(client, "alice", run)
    bob = signup(client, "bob", run)
    if "access_token" not in alice or "access_token" not in bob:
        print("\nSignup failed, so the remaining checks cannot run.")
        return

    duplicate = client.post(
        f"{API}/auth/signup",
        json={**alice, "tenant_slug": f"other-{run}"},
    )
    check(
        "signup: same email again is 409", duplicate.status_code == 409, duplicate.text
    )

    short_password = client.post(
        f"{API}/auth/signup",
        json={**alice, "email": f"new-{run}@example.com", "password": "short"},
    )
    check("signup: short password is 422", short_password.status_code == 422)

    # --- login ---
    credentials = {
        "email": alice["email"],
        "password": alice["password"],
        "tenant_slug": alice["tenant_slug"],
    }
    login = client.post(f"{API}/auth/login", json=credentials)
    check(
        "login: correct details give 200 and owner role",
        login.status_code == 200 and login.json().get("role") == "owner",
        login.text,
    )
    token = login.json().get("access_token", alice["access_token"])

    wrong_password = client.post(
        f"{API}/auth/login", json={**credentials, "password": "wrong-password"}
    )
    check("login: wrong password is 401", wrong_password.status_code == 401)

    other_workspace = client.post(
        f"{API}/auth/login", json={**credentials, "tenant_slug": bob["tenant_slug"]}
    )
    check(
        "login: real user, wrong workspace is 401", other_workspace.status_code == 401
    )
    check(
        "login: all failures return the same message",
        wrong_password.text == other_workspace.text,
    )

    # --- current user ---
    check("me: no token is 401", client.get(f"{API}/auth/me").status_code == 401)
    me = client.get(f"{API}/auth/me", headers=auth(token))
    check(
        "me: with token returns your email",
        me.status_code == 200 and me.json().get("email") == alice["email"],
        me.text,
    )

    # --- tickets: full life cycle ---
    check("tickets: no token is 401", client.get(f"{API}/tickets").status_code == 401)

    created = client.post(
        f"{API}/tickets",
        json={"subject": "Smoke test ticket", "body": "Created by the smoke test."},
        headers=auth(token),
    )
    check(
        "tickets: create returns 201 and status open",
        created.status_code == 201 and created.json().get("status") == "open",
        created.text,
    )
    ticket_id = created.json().get("id", "")
    url = f"{API}/tickets/{ticket_id}"

    listing = client.get(f"{API}/tickets", headers=auth(token))
    check(
        "tickets: list contains the new ticket",
        listing.status_code == 200
        and any(t["id"] == ticket_id for t in listing.json().get("items", [])),
        listing.text,
    )

    check(
        "tickets: get one returns 200",
        client.get(url, headers=auth(token)).status_code == 200,
    )

    patched = client.patch(url, json={"status": "resolved"}, headers=auth(token))
    check(
        "tickets: update status to resolved",
        patched.status_code == 200 and patched.json().get("status") == "resolved",
        patched.text,
    )

    resolved = client.get(f"{API}/tickets?status=resolved", headers=auth(token))
    check(
        "tickets: filter by status finds it",
        any(t["id"] == ticket_id for t in resolved.json().get("items", [])),
    )

    empty_create = client.post(
        f"{API}/tickets", json={"subject": "", "body": "x"}, headers=auth(token)
    )
    check("tickets: empty subject is 422", empty_create.status_code == 422)

    # --- isolation: Bob must not see or touch Alice's ticket ---
    bob_token = bob["access_token"]
    bob_list = client.get(f"{API}/tickets", headers=auth(bob_token))
    check(
        "isolation: Bob's ticket list is empty",
        bob_list.status_code == 200 and bob_list.json().get("total") == 0,
        bob_list.text,
    )
    check(
        "isolation: Bob cannot read Alice's ticket (404)",
        client.get(url, headers=auth(bob_token)).status_code == 404,
    )
    check(
        "isolation: Bob cannot edit Alice's ticket (404)",
        client.patch(
            url, json={"subject": "hacked"}, headers=auth(bob_token)
        ).status_code
        == 404,
    )
    check(
        "isolation: Bob cannot delete Alice's ticket (404)",
        client.delete(url, headers=auth(bob_token)).status_code == 404,
    )
    intact = client.get(url, headers=auth(token))
    check(
        "isolation: Alice's ticket is untouched",
        intact.status_code == 200
        and intact.json().get("subject") == "Smoke test ticket",
    )

    # --- delete (owner) ---
    check(
        "tickets: owner can delete (204)",
        client.delete(url, headers=auth(token)).status_code == 204,
    )
    check(
        "tickets: deleted ticket is 404",
        client.get(url, headers=auth(token)).status_code == 404,
    )

    run_knowledge_checks(client, token, bob_token)


def run_knowledge_checks(client: httpx.Client, token: str, bob_token: str) -> None:
    """Upload a document, wait for it to be processed, then search and ask about it."""
    sample = b"Refunds take five business days to arrive. Shipping is free above fifty dollars."
    uploaded = client.post(
        f"{API}/documents",
        files={"file": ("refunds.txt", sample, "text/plain")},
        headers=auth(token),
    )
    check(
        "documents: upload is accepted (202)",
        uploaded.status_code == 202,
        uploaded.text,
    )
    document_id = uploaded.json().get("id", "")
    url = f"{API}/documents/{document_id}"

    status = ""
    for _ in range(45):  # real embedding providers can take a few seconds
        status = client.get(url, headers=auth(token)).json().get("status", "")
        if status in ("ready", "failed"):
            break
        time.sleep(1)
    check(
        "documents: processing finishes as ready",
        status == "ready",
        f"status was {status!r}",
    )

    found = client.post(
        f"{API}/search", json={"query": "how long do refunds take"}, headers=auth(token)
    )
    hits = found.json().get("hits", [])
    check(
        "search: finds the uploaded document",
        found.status_code == 200
        and bool(hits)
        and hits[0]["filename"] == "refunds.txt",
        found.text,
    )

    asked = client.post(
        f"{API}/ask",
        json={"question": "How long do refunds take?"},
        headers=auth(token),
    )
    body = asked.json()
    check(
        "ask: answers from the document with sources",
        asked.status_code == 200
        and body.get("answered") is True
        and any(src["filename"] == "refunds.txt" for src in body.get("sources", [])),
        asked.text,
    )

    # Bob has no documents, so he must get no answer and none of Alice's text.
    bob_asked = client.post(
        f"{API}/ask",
        json={"question": "How long do refunds take?"},
        headers=auth(bob_token),
    )
    bob_body = bob_asked.json()
    check(
        "isolation: Bob's question gets no answer and no sources",
        bob_asked.status_code == 200
        and bob_body.get("answered") is False
        and bob_body.get("sources") == [],
        bob_asked.text,
    )
    check(
        "isolation: Bob cannot read Alice's document (404)",
        client.get(url, headers=auth(bob_token)).status_code == 404,
    )

    check(
        "documents: owner can delete it (204)",
        client.delete(url, headers=auth(token)).status_code == 204,
    )


def main() -> int:
    print(f"Smoke testing {BASE}\n")
    try:
        with httpx.Client(timeout=60) as client:
            run_checks(client)
    except httpx.ConnectError:
        print(f"Could not connect to {BASE}.")
        print("Is the server running (uvicorn app.main:app --reload) and is Docker up?")
        return 2
    except httpx.HTTPError as exc:
        print(f"\nThe connection broke during the test: {type(exc).__name__}: {exc}")
        print("Check the terminal running the server for an error.")
        return 2

    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if results and passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
