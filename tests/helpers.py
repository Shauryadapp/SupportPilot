import uuid

from httpx import AsyncClient

from app.core.security import create_access_token
from app.db.session import SessionLocal, tenant_session
from app.models import Membership, Role, Tenant, User


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def signup_account(client: AsyncClient) -> dict:
    """Create a fresh workspace with an owner. Returns credentials, ids and token."""
    unique = uuid.uuid4().hex[:10]
    payload = {
        "email": f"user-{unique}@example.com",
        "password": "a-good-password",
        "tenant_name": f"Workspace {unique}",
        "tenant_slug": f"acme-{unique}",
    }
    response = await client.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 201, response.text
    return {**payload, **response.json()}


async def add_member(tenant_id: uuid.UUID | str, role: Role) -> dict:
    """Add another member with the given role straight in the database.

    Returns their user id and a valid token for the workspace.
    """
    tenant_id = uuid.UUID(str(tenant_id))
    user_id = uuid.uuid4()
    async with SessionLocal() as session, session.begin():
        session.add(
            User(
                id=user_id,
                email=f"{user_id.hex[:12]}@example.com",
                password_hash="not-a-real-hash",
            )
        )
    async with tenant_session(tenant_id) as session:
        session.add(Membership(tenant_id=tenant_id, user_id=user_id, role=role))
    return {
        "user_id": user_id,
        "token": create_access_token(user_id, tenant_id, role.value),
    }


async def make_tenant(name: str = "t") -> uuid.UUID:
    """Create a bare tenant (no users) and return its id."""
    async with SessionLocal() as session, session.begin():
        tenant = Tenant(name=name, slug=f"{name}-{uuid.uuid4().hex[:10]}")
        session.add(tenant)
    return tenant.id


def make_pdf(text: str) -> bytes:
    """Build a tiny valid one-page PDF containing `text` (empty text gives a blank page)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode() if text else b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_start}\n%%EOF\n"
    ).encode()
    return bytes(out)


async def upload_document(
    client: AsyncClient, account: dict, content: str, name: str = "faq.txt"
) -> dict:
    """Upload a text document as the account's owner. It is already `ready` in tests."""
    response = await client.post(
        "/api/v1/documents",
        files={"file": (name, content.encode(), "text/plain")},
        headers=bearer(account["access_token"]),
    )
    assert response.status_code == 202, response.text
    return response.json()
