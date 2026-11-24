from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.schemas.user import TypeProfil, UserRead

SAMPLE_PASSWORD = "StrongPassword123!"  # noqa: S105


class StubCursor:
    def __init__(
        self,
        rows: list[Any] | None = None,
        one_row: Any = None,
        lastrowid: int = 1,
        rowcount: int = 1,
        error: Exception | None = None,
    ) -> None:
        self.queries: list[tuple[str, tuple[Any, ...]]] = []
        self._rows = rows or []
        self._one_row = one_row
        self.lastrowid = lastrowid
        self.rowcount = rowcount
        self._error = error
        self.closed = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.queries.append((sql, params))
        if self._error is not None:
            raise self._error

    def fetchall(self) -> list[Any]:
        return self._rows

    def fetchone(self) -> Any:
        return self._one_row

    def close(self) -> None:
        self.closed = True


class StubConnection:
    def __init__(self, cursor: StubCursor) -> None:
        self._stub_cursor = cursor
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self) -> StubCursor:
        return self._stub_cursor

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


@asynccontextmanager
async def overridden_client(overrides: dict[Any, Any]) -> AsyncIterator[AsyncClient]:
    application = create_app()
    application.dependency_overrides.update(overrides)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
        ) as client:
            yield client
    finally:
        application.dependency_overrides.clear()


def make_user(user_id: int, type_profil: TypeProfil = TypeProfil.USAGER) -> UserRead:
    return UserRead(
        id_utilisateur=user_id,
        nom="Test",
        prenom="User",
        email=f"user{user_id}@example.com",
        type_profil=type_profil,
        date_creation=date(2026, 11, 18),
    )


async def login_and_get_data(
    client: AsyncClient,
    email: str,
    password: str = SAMPLE_PASSWORD,
) -> dict[str, Any]:
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "mot_de_passe": password},
    )
    assert login_resp.status_code == 200
    data: dict[str, Any] = login_resp.json()["data"]
    return data


async def register_and_login(
    client: AsyncClient,
    email: str,
    password: str = SAMPLE_PASSWORD,
) -> str:
    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "nom": "Dupont",
            "prenom": "Claire",
            "email": email,
            "mot_de_passe": password,
            "consentement_rgpd": True,
        },
    )
    assert reg_resp.status_code == 201
    token_data = await login_and_get_data(client, email, password)
    return str(token_data["access_token"])
