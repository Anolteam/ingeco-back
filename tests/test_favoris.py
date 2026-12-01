from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.repositories.memory_favori_repository import (
    InMemoryFavoriRepository,
    get_favori_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.repositories.mysql_favori_repository import MySQLFavoriRepository
from app.schemas.favori import FavoriCreate, TypeEntiteFavori
from app.schemas.user import TypeProfil
from app.services.favori_service import FavoriService
from tests.helpers import (
    StubConnection,
    StubCursor,
    make_user,
    overridden_client,
    register_and_login,
)


class _MySQLErrorWithErrno(Exception):  # noqa: N818
    def __init__(self, errno: int, message: str) -> None:
        super().__init__(message)
        self.errno = errno


@pytest.fixture
def favori_repo() -> InMemoryFavoriRepository:
    return InMemoryFavoriRepository()


@pytest.fixture
def user_repo() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
async def favoris_client(
    favori_repo: InMemoryFavoriRepository,
    user_repo: InMemoryUserRepository,
) -> AsyncGenerator[AsyncClient, None]:
    async with overridden_client(
        {get_favori_repository: lambda: favori_repo, get_user_repository: lambda: user_repo}
    ) as client:
        yield client


def test_favori_schemas_validation() -> None:
    for entity_type in (
        TypeEntiteFavori.EMPLOI,
        TypeEntiteFavori.FORMATION,
        TypeEntiteFavori.EVENEMENT,
        TypeEntiteFavori.ATELIER,
        TypeEntiteFavori.GUIDE_PRATIQUE,
    ):
        item = FavoriCreate(type_entite=entity_type, id_entite=12)
        assert item.type_entite == entity_type
        assert item.id_entite == 12

    with pytest.raises(ValidationError):
        FavoriCreate(type_entite=TypeEntiteFavori.EMPLOI, id_entite=0)

    with pytest.raises(ValidationError):
        FavoriCreate.model_validate({"type_entite": "invalide", "id_entite": 1})


@pytest.mark.asyncio
async def test_in_memory_favori_repository(favori_repo: InMemoryFavoriRepository) -> None:
    assert await favori_repo.list_by_user(1) == []
    assert await favori_repo.get_by_id(999) is None
    assert await favori_repo.exists(1, TypeEntiteFavori.EMPLOI, 10) is False
    assert await favori_repo.delete(999) is False

    fav1 = await favori_repo.create(
        1, FavoriCreate(type_entite=TypeEntiteFavori.EMPLOI, id_entite=10)
    )
    fav2 = await favori_repo.create(
        1, FavoriCreate(type_entite=TypeEntiteFavori.FORMATION, id_entite=20)
    )
    fav_other = await favori_repo.create(
        2, FavoriCreate(type_entite=TypeEntiteFavori.EMPLOI, id_entite=10)
    )
    assert fav1.id_favori == 1 and fav2.id_favori == 2 and fav_other.id_favori == 3
    assert await favori_repo.exists(1, TypeEntiteFavori.EMPLOI, 10) is True
    assert await favori_repo.get_by_id(1) == fav1

    with pytest.raises(ConflictException):
        await favori_repo.create(1, FavoriCreate(type_entite=TypeEntiteFavori.EMPLOI, id_entite=10))

    user1_all = await favori_repo.list_by_user(1)
    assert [item.id_favori for item in user1_all] == [2, 1]

    user1_formations = await favori_repo.list_by_user(1, type_entite=TypeEntiteFavori.FORMATION)
    assert [item.id_favori for item in user1_formations] == [2]

    assert await favori_repo.delete(1) is True
    assert await favori_repo.get_by_id(1) is None

    assert await favori_repo.delete_by_user(1) == 1
    assert await favori_repo.list_by_user(1) == []
    assert len(await favori_repo.list_by_user(2)) == 1


@pytest.mark.asyncio
async def test_favori_service_unit(favori_repo: InMemoryFavoriRepository) -> None:
    service = FavoriService(repository=favori_repo)
    owner = make_user(10)
    other = make_user(20)
    admin = make_user(30, type_profil=TypeProfil.ADMIN)

    created = await service.add_favori(
        owner.id_utilisateur,
        FavoriCreate(type_entite=TypeEntiteFavori.ATELIER, id_entite=5),
    )
    assert created.id_utilisateur == 10

    with pytest.raises(ConflictException):
        await service.add_favori(
            owner.id_utilisateur,
            FavoriCreate(type_entite=TypeEntiteFavori.ATELIER, id_entite=5),
        )

    listed = await service.list_favoris(owner.id_utilisateur, type_entite=TypeEntiteFavori.ATELIER)
    assert len(listed) == 1

    with pytest.raises(NotFoundException):
        await service.remove_favori(999, owner)

    for non_owner in (other, admin):
        with pytest.raises(ForbiddenException):
            await service.remove_favori(created.id_favori, non_owner)

    await service.remove_favori(created.id_favori, owner)
    assert await service.list_favoris(owner.id_utilisateur) == []


@pytest.mark.asyncio
async def test_api_favoris_end_to_end(favoris_client: AsyncClient) -> None:
    # Unauthenticated access -> 401
    assert (await favoris_client.get("/api/v1/favoris")).status_code == 401
    assert (
        await favoris_client.post("/api/v1/favoris", json={"type_entite": "emploi", "id_entite": 1})
    ).status_code == 401
    assert (await favoris_client.delete("/api/v1/favoris/1")).status_code == 401

    user1_headers = {
        "Authorization": f"Bearer {await register_and_login(favoris_client, 'u1@ingeco.fr')}"
    }
    user2_headers = {
        "Authorization": f"Bearer {await register_and_login(favoris_client, 'u2@ingeco.fr')}"
    }

    # Add favorites -> 201
    resp1 = await favoris_client.post(
        "/api/v1/favoris",
        json={"type_entite": "emploi", "id_entite": 42},
        headers=user1_headers,
    )
    assert resp1.status_code == 201 and resp1.json()["success"] is True
    fav1_id = resp1.json()["data"]["id_favori"]

    resp2 = await favoris_client.post(
        "/api/v1/favoris",
        json={"type_entite": "formation", "id_entite": 7},
        headers=user1_headers,
    )
    assert resp2.status_code == 201
    fav2_id = resp2.json()["data"]["id_favori"]

    # Duplicate -> 409; invalid payload -> 422
    dup_resp = await favoris_client.post(
        "/api/v1/favoris",
        json={"type_entite": "emploi", "id_entite": 42},
        headers=user1_headers,
    )
    assert dup_resp.status_code == 409 and dup_resp.json()["success"] is False

    bad_resp = await favoris_client.post(
        "/api/v1/favoris",
        json={"type_entite": "guide_pratique", "id_entite": 0},
        headers=user1_headers,
    )
    assert bad_resp.status_code == 422

    # List and filter
    list_all = await favoris_client.get("/api/v1/favoris", headers=user1_headers)
    assert list_all.status_code == 200
    assert [item["id_favori"] for item in list_all.json()["data"]] == [fav2_id, fav1_id]

    list_filtered = await favoris_client.get(
        "/api/v1/favoris?type_entite=formation", headers=user1_headers
    )
    assert list_filtered.status_code == 200
    assert [item["id_favori"] for item in list_filtered.json()["data"]] == [fav2_id]

    assert (await favoris_client.get("/api/v1/favoris", headers=user2_headers)).json()["data"] == []

    # Ownership & missing resource checks
    assert (
        await favoris_client.delete(f"/api/v1/favoris/{fav1_id}", headers=user2_headers)
    ).status_code == 403
    assert (
        await favoris_client.delete("/api/v1/favoris/99999", headers=user1_headers)
    ).status_code == 404

    del_resp = await favoris_client.delete(f"/api/v1/favoris/{fav1_id}", headers=user1_headers)
    assert del_resp.status_code == 200 and del_resp.json()["data"] is None

    after_del = await favoris_client.get("/api/v1/favoris", headers=user1_headers)
    assert [item["id_favori"] for item in after_del.json()["data"]] == [fav2_id]


@pytest.mark.asyncio
async def test_mysql_favori_repository_reads() -> None:
    tuple_row = (1, 10, "emploi", 55, datetime(2026, 11, 18, 9, 30))
    list_cursor = StubCursor(rows=[tuple_row])
    list_conn = StubConnection(list_cursor)
    listed = await MySQLFavoriRepository(lambda: list_conn).list_by_user(10)
    assert len(listed) == 1 and listed[0].type_entite == TypeEntiteFavori.EMPLOI
    assert listed[0].date_ajout.tzinfo == UTC
    assert list_cursor.closed and list_conn.closed

    dict_row = {
        "id_favori": 2,
        "id_utilisateur": 10,
        "type_entite": "formation",
        "id_entite": 88,
        "date_ajout": "2026-11-18T10:15:00+00:00",
    }
    filtered = await MySQLFavoriRepository(
        lambda: StubConnection(StubCursor(rows=[dict_row]))
    ).list_by_user(10, type_entite=TypeEntiteFavori.FORMATION)
    assert len(filtered) == 1 and filtered[0].id_entite == 88

    date_row = {**dict_row, "id_favori": 3, "date_ajout": date(2026, 11, 18)}
    found = await MySQLFavoriRepository(
        lambda: StubConnection(StubCursor(one_row=date_row))
    ).get_by_id(3)
    assert found is not None and found.date_ajout == datetime(2026, 11, 18, 0, 0, tzinfo=UTC)

    none_row = {**dict_row, "id_favori": 4, "date_ajout": None}
    found_none_dt = await MySQLFavoriRepository(
        lambda: StubConnection(StubCursor(one_row=none_row))
    ).get_by_id(4)
    assert found_none_dt is not None and isinstance(found_none_dt.date_ajout, datetime)

    empty_repo = MySQLFavoriRepository(lambda: StubConnection(StubCursor(one_row=None)))
    assert await empty_repo.get_by_id(404) is None
    assert await empty_repo.exists(10, TypeEntiteFavori.EMPLOI, 1) is False

    exists_repo = MySQLFavoriRepository(lambda: StubConnection(StubCursor(one_row=(1,))))
    assert await exists_repo.exists(10, TypeEntiteFavori.EMPLOI, 1) is True


@pytest.mark.asyncio
async def test_mysql_favori_repository_writes_and_errors() -> None:
    create_cursor = StubCursor(one_row=None, lastrowid=25)
    create_conn = StubConnection(create_cursor)
    created = await MySQLFavoriRepository(lambda: create_conn).create(
        10, FavoriCreate(type_entite=TypeEntiteFavori.EVENEMENT, id_entite=15)
    )
    assert created.id_favori == 25 and created.id_utilisateur == 10
    assert create_conn.commits == 1 and len(create_cursor.queries) == 2

    dup_check_conn = StubConnection(StubCursor(one_row=(1,)))
    with pytest.raises(ConflictException):
        await MySQLFavoriRepository(lambda: dup_check_conn).create(
            10, FavoriCreate(type_entite=TypeEntiteFavori.EVENEMENT, id_entite=15)
        )
    assert dup_check_conn.rollbacks == 1 and dup_check_conn.closed is True

    for err in (
        _MySQLErrorWithErrno(1062, "Duplicate entry"),
        Exception(1062, "Duplicate"),
        Exception("UNIQUE constraint failed: FAVORI"),
    ):
        err_conn = StubConnection(StubCursor(error=err))
        with pytest.raises(ConflictException):
            await MySQLFavoriRepository(lambda c=err_conn: c).create(
                10, FavoriCreate(type_entite=TypeEntiteFavori.ATELIER, id_entite=1)
            )
        assert err_conn.rollbacks == 1 and err_conn.closed is True

    generic_err_conn = StubConnection(StubCursor(error=RuntimeError("DB unavailable")))
    with pytest.raises(RuntimeError, match="DB unavailable"):
        await MySQLFavoriRepository(lambda: generic_err_conn).create(
            10, FavoriCreate(type_entite=TypeEntiteFavori.ATELIER, id_entite=1)
        )
    assert generic_err_conn.rollbacks == 1

    del_conn = StubConnection(StubCursor(rowcount=1))
    assert await MySQLFavoriRepository(lambda: del_conn).delete(25) is True
    assert del_conn.commits == 1

    miss_del_conn = StubConnection(StubCursor(rowcount=0))
    assert await MySQLFavoriRepository(lambda: miss_del_conn).delete(999) is False

    del_user_conn = StubConnection(StubCursor(rowcount=3))
    assert await MySQLFavoriRepository(lambda: del_user_conn).delete_by_user(10) == 3
    assert del_user_conn.commits == 1


def test_favori_repository_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_HOST", "db")
    assert isinstance(get_favori_repository(), MySQLFavoriRepository)

    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_favori_repository(), InMemoryFavoriRepository)
