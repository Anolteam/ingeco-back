from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import ForbiddenException, NotFoundException
from app.core.security import hash_password
from app.repositories.memory_demarche_repository import (
    InMemoryDemarcheRepository,
    get_demarche_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.repositories.mysql_demarche_repository import MySQLDemarcheRepository
from app.schemas.demarche import (
    DemarcheCreate,
    DemarcheUpdate,
    StatutDemarche,
    TypeDemarche,
)
from app.schemas.user import TypeProfil, UserRegister
from app.services.demarche_service import DemarcheService
from tests.helpers import (
    SAMPLE_PASSWORD,
    StubConnection,
    StubCursor,
    make_user,
    overridden_client,
    register_and_login,
)


@pytest.fixture
def demarche_repo() -> InMemoryDemarcheRepository:
    return InMemoryDemarcheRepository()


@pytest.fixture
def user_repo() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
async def demarches_client(
    demarche_repo: InMemoryDemarcheRepository,
    user_repo: InMemoryUserRepository,
) -> AsyncGenerator[AsyncClient, None]:
    async with overridden_client(
        {get_demarche_repository: lambda: demarche_repo, get_user_repository: lambda: user_repo}
    ) as client:
        yield client


def test_demarche_schemas_validation() -> None:
    created = DemarcheCreate(
        type_demarche=TypeDemarche.CANDIDATURE_EMPLOI,
        reference_id=15,
    )
    assert created.type_demarche == TypeDemarche.CANDIDATURE_EMPLOI
    assert created.reference_id == 15

    no_ref = DemarcheCreate.model_validate(
        {"type_demarche": "orientation_projet", "statut_demarche": "validee"}
    )
    assert no_ref.reference_id is None
    assert not hasattr(no_ref, "statut_demarche")

    updated = DemarcheUpdate(statut_demarche=StatutDemarche.VALIDEE)
    assert updated.statut_demarche == StatutDemarche.VALIDEE

    with pytest.raises(ValidationError):
        DemarcheCreate(type_demarche=TypeDemarche.DEMANDE_DEPANNAGE, reference_id=0)
    with pytest.raises(ValidationError):
        DemarcheUpdate.model_validate({"statut_demarche": "inconnu"})


@pytest.mark.asyncio
async def test_in_memory_demarche_repository(
    demarche_repo: InMemoryDemarcheRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Real writes can share a timestamp; control time to test ordering after updates.
    current_time = datetime(2026, 1, 1, tzinfo=UTC)

    class AdvancingClock:
        @staticmethod
        def now(_tz: object = None) -> datetime:
            nonlocal current_time
            current_time += timedelta(seconds=1)
            return current_time

    monkeypatch.setattr("app.repositories.memory_demarche_repository.datetime", AdvancingClock)

    assert await demarche_repo.list_by_user(1) == []
    assert await demarche_repo.get_by_id(999) is None
    assert await demarche_repo.update_status(999, StatutDemarche.VALIDEE) is None

    d1 = await demarche_repo.create(
        1,
        DemarcheCreate(type_demarche=TypeDemarche.CANDIDATURE_EMPLOI, reference_id=10),
    )
    d2_created = await demarche_repo.create(
        1,
        DemarcheCreate(type_demarche=TypeDemarche.PREINSCRIPTION_FORMATION),
    )
    assert d1.statut_demarche == StatutDemarche.EN_ATTENTE
    assert d2_created.statut_demarche == StatutDemarche.EN_ATTENTE
    d2 = await demarche_repo.update_status(d2_created.id_demarche, StatutDemarche.EN_COURS)
    assert d2 is not None
    await demarche_repo.create(
        2,
        DemarcheCreate(type_demarche=TypeDemarche.RESERVATION_ESPACE, reference_id=3),
    )

    ordered = await demarche_repo.list_by_user(1)
    assert [item.id_demarche for item in ordered] == [d2.id_demarche, d1.id_demarche]

    by_type = await demarche_repo.list_by_user(1, type_demarche=TypeDemarche.CANDIDATURE_EMPLOI)
    assert [item.id_demarche for item in by_type] == [d1.id_demarche]

    by_status = await demarche_repo.list_by_user(1, statut_demarche=StatutDemarche.EN_COURS)
    assert [item.id_demarche for item in by_status] == [d2.id_demarche]

    updated = await demarche_repo.update_status(d1.id_demarche, StatutDemarche.TERMINEE)
    assert updated is not None and updated.statut_demarche == StatutDemarche.TERMINEE
    reordered = await demarche_repo.list_by_user(1)
    assert [item.id_demarche for item in reordered] == [d1.id_demarche, d2.id_demarche]

    assert await demarche_repo.delete_by_user(1) == 2
    assert await demarche_repo.list_by_user(1) == []
    assert len(await demarche_repo.list_by_user(2)) == 1


@pytest.mark.asyncio
async def test_demarche_service_unit(demarche_repo: InMemoryDemarcheRepository) -> None:
    service = DemarcheService(repository=demarche_repo)
    owner = make_user(10)
    other = make_user(20)
    admin = make_user(30, type_profil=TypeProfil.ADMIN)

    created = await service.create_demarche(
        owner.id_utilisateur,
        DemarcheCreate(type_demarche=TypeDemarche.DEMANDE_DEPANNAGE, reference_id=4),
    )
    assert created.statut_demarche == StatutDemarche.EN_ATTENTE
    assert (await service.get_demarche(created.id_demarche, owner)) == created

    with pytest.raises(NotFoundException):
        await service.get_demarche(999, owner)
    with pytest.raises(ForbiddenException):
        await service.get_demarche(created.id_demarche, other)
    with pytest.raises(ForbiddenException):
        await service.get_demarche(created.id_demarche, admin)

    with pytest.raises(NotFoundException):
        await service.update_demarche_status(
            999, DemarcheUpdate(statut_demarche=StatutDemarche.VALIDEE), owner
        )
    with pytest.raises(ForbiddenException):
        await service.update_demarche_status(
            created.id_demarche, DemarcheUpdate(statut_demarche=StatutDemarche.VALIDEE), other
        )
    for forbidden_owner_status in (StatutDemarche.VALIDEE, StatutDemarche.REJETEE):
        with pytest.raises(ForbiddenException):
            await service.update_demarche_status(
                created.id_demarche, DemarcheUpdate(statut_demarche=forbidden_owner_status), owner
            )

    owner_upd = await service.update_demarche_status(
        created.id_demarche, DemarcheUpdate(statut_demarche=StatutDemarche.EN_COURS), owner
    )
    assert owner_upd.statut_demarche == StatutDemarche.EN_COURS

    admin_upd = await service.update_demarche_status(
        created.id_demarche, DemarcheUpdate(statut_demarche=StatutDemarche.VALIDEE), admin
    )
    assert admin_upd.statut_demarche == StatutDemarche.VALIDEE

    listed = await service.list_demarches(
        owner.id_utilisateur, statut_demarche=StatutDemarche.VALIDEE
    )
    assert len(listed) == 1


@pytest.mark.asyncio
async def test_api_demarches_end_to_end(demarches_client: AsyncClient) -> None:
    # Unauthenticated access -> 401
    assert (await demarches_client.get("/api/v1/demarches")).status_code == 401
    assert (await demarches_client.get("/api/v1/demarches/1")).status_code == 401
    assert (
        await demarches_client.post(
            "/api/v1/demarches", json={"type_demarche": "candidature_emploi"}
        )
    ).status_code == 401
    assert (
        await demarches_client.patch("/api/v1/demarches/1", json={"statut_demarche": "validee"})
    ).status_code == 401

    u1_headers = {
        "Authorization": f"Bearer {await register_and_login(demarches_client, 'u1@ingeco.fr')}"
    }
    u2_headers = {
        "Authorization": f"Bearer {await register_and_login(demarches_client, 'u2@ingeco.fr')}"
    }

    # Create procedures -> 201 (forced en_attente); invalid payload -> 422
    r1 = await demarches_client.post(
        "/api/v1/demarches",
        json={"type_demarche": "candidature_emploi", "reference_id": 12},
        headers=u1_headers,
    )
    assert r1.status_code == 201 and r1.json()["data"]["statut_demarche"] == "en_attente"
    d1_id = r1.json()["data"]["id_demarche"]

    r2 = await demarches_client.post(
        "/api/v1/demarches",
        json={
            "type_demarche": "preinscription_formation",
            "reference_id": 8,
            "statut_demarche": "validee",
        },
        headers=u1_headers,
    )
    assert r2.status_code == 201 and r2.json()["data"]["statut_demarche"] == "en_attente"
    d2_id = r2.json()["data"]["id_demarche"]

    assert (
        await demarches_client.post(
            "/api/v1/demarches",
            json={"type_demarche": "candidature_emploi", "reference_id": 0},
            headers=u1_headers,
        )
    ).status_code == 422

    # Chronological descending list and filters
    listed = await demarches_client.get("/api/v1/demarches", headers=u1_headers)
    assert listed.status_code == 200
    assert [item["id_demarche"] for item in listed.json()["data"]] == [d2_id, d1_id]

    filtered = await demarches_client.get(
        "/api/v1/demarches?type_demarche=candidature_emploi&statut_demarche=en_attente",
        headers=u1_headers,
    )
    assert filtered.status_code == 200
    assert [item["id_demarche"] for item in filtered.json()["data"]] == [d1_id]

    # Single read, ownership 403, missing 404
    assert (
        await demarches_client.get(f"/api/v1/demarches/{d1_id}", headers=u1_headers)
    ).status_code == 200
    assert (
        await demarches_client.get(f"/api/v1/demarches/{d1_id}", headers=u2_headers)
    ).status_code == 403
    assert (
        await demarches_client.get("/api/v1/demarches/99999", headers=u1_headers)
    ).status_code == 404

    # Non-owner PATCH -> 403; owner cannot validate/reject -> 403; missing -> 404
    assert (
        await demarches_client.patch(
            f"/api/v1/demarches/{d1_id}",
            json={"statut_demarche": "en_cours"},
            headers=u2_headers,
        )
    ).status_code == 403
    for admin_only_status in ("validee", "rejetee"):
        assert (
            await demarches_client.patch(
                f"/api/v1/demarches/{d1_id}",
                json={"statut_demarche": admin_only_status},
                headers=u1_headers,
            )
        ).status_code == 403
    assert (
        await demarches_client.patch(
            "/api/v1/demarches/99999",
            json={"statut_demarche": "en_cours"},
            headers=u1_headers,
        )
    ).status_code == 404

    patched = await demarches_client.patch(
        f"/api/v1/demarches/{d1_id}",
        json={"statut_demarche": "terminee"},
        headers=u1_headers,
    )
    assert patched.status_code == 200 and patched.json()["data"]["statut_demarche"] == "terminee"

    relisted = await demarches_client.get("/api/v1/demarches", headers=u1_headers)
    assert [item["id_demarche"] for item in relisted.json()["data"]] == [d1_id, d2_id]


@pytest.mark.asyncio
async def test_api_demarches_admin_patch_allowed_but_get_forbidden(
    demarches_client: AsyncClient,
    user_repo: InMemoryUserRepository,
) -> None:
    token = await register_and_login(demarches_client, "owner@ingeco.fr")
    created = await demarches_client.post(
        "/api/v1/demarches",
        json={"type_demarche": "reservation_espace", "reference_id": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    demarche_id = created.json()["data"]["id_demarche"]

    admin_reg = UserRegister.model_construct(
        nom="Admin",
        prenom="Ingeco",
        email="admin@ingeco.fr",
        type_profil=TypeProfil.ADMIN,
        mot_de_passe=SAMPLE_PASSWORD,
        consentement_rgpd=True,
    )
    await user_repo.create(admin_reg, hash_password(SAMPLE_PASSWORD))
    login_resp = await demarches_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@ingeco.fr", "mot_de_passe": SAMPLE_PASSWORD},
    )
    assert login_resp.status_code == 200
    admin_headers = {"Authorization": f"Bearer {login_resp.json()['data']['access_token']}"}

    assert (
        await demarches_client.get(f"/api/v1/demarches/{demarche_id}", headers=admin_headers)
    ).status_code == 403
    for status_val in ("validee", "rejetee", "terminee"):
        admin_patch = await demarches_client.patch(
            f"/api/v1/demarches/{demarche_id}",
            json={"statut_demarche": status_val},
            headers=admin_headers,
        )
        assert admin_patch.status_code == 200
        assert admin_patch.json()["data"]["statut_demarche"] == status_val


@pytest.mark.asyncio
async def test_mysql_demarche_repository_reads() -> None:
    tuple_row = (1, 10, "candidature_emploi", 44, "en_attente", datetime(2026, 11, 18, 9, 0))
    list_cursor = StubCursor(rows=[tuple_row])
    list_conn = StubConnection(list_cursor)
    listed = await MySQLDemarcheRepository(lambda: list_conn).list_by_user(10)
    assert len(listed) == 1 and listed[0].reference_id == 44
    assert listed[0].date_mise_a_jour.tzinfo == UTC
    assert list_cursor.closed and list_conn.closed

    dict_row = {
        "id_demarche": 2,
        "id_utilisateur": 10,
        "type_demarche": "orientation_projet",
        "reference_id": None,
        "statut_demarche": "en_cours",
        "date_mise_a_jour": "2026-11-18T11:30:00+00:00",
    }
    filt_cursor = StubCursor(rows=[dict_row])
    filtered = await MySQLDemarcheRepository(lambda: StubConnection(filt_cursor)).list_by_user(
        10,
        type_demarche=TypeDemarche.ORIENTATION_PROJET,
        statut_demarche=StatutDemarche.EN_COURS,
    )
    assert len(filtered) == 1 and filtered[0].reference_id is None
    assert "type_demarche = %s AND statut_demarche = %s" in filt_cursor.queries[0][0]

    date_row = {**dict_row, "id_demarche": 3, "date_mise_a_jour": date(2026, 11, 18)}
    found_date = await MySQLDemarcheRepository(
        lambda: StubConnection(StubCursor(one_row=date_row))
    ).get_by_id(3)
    assert found_date is not None
    assert found_date.date_mise_a_jour == datetime(2026, 11, 18, 0, 0, tzinfo=UTC)

    none_dt_row = {**dict_row, "id_demarche": 4, "date_mise_a_jour": None}
    found_none_dt = await MySQLDemarcheRepository(
        lambda: StubConnection(StubCursor(one_row=none_dt_row))
    ).get_by_id(4)
    assert found_none_dt is not None and isinstance(found_none_dt.date_mise_a_jour, datetime)

    empty_repo = MySQLDemarcheRepository(lambda: StubConnection(StubCursor(one_row=None)))
    assert await empty_repo.get_by_id(404) is None
    assert await empty_repo.update_status(404, StatutDemarche.VALIDEE) is None


@pytest.mark.asyncio
async def test_mysql_demarche_repository_writes_and_errors() -> None:
    create_cursor = StubCursor(lastrowid=19)
    create_conn = StubConnection(create_cursor)
    created = await MySQLDemarcheRepository(lambda: create_conn).create(
        10, DemarcheCreate(type_demarche=TypeDemarche.DEMANDE_DEPANNAGE, reference_id=9)
    )
    assert created.id_demarche == 19 and create_conn.commits == 1

    existing_row = {
        "id_demarche": 19,
        "id_utilisateur": 10,
        "type_demarche": "demande_depannage",
        "reference_id": 9,
        "statut_demarche": "en_attente",
        "date_mise_a_jour": datetime.now(UTC) - timedelta(minutes=5),
    }
    conns = iter(
        [
            StubConnection(StubCursor(one_row=existing_row)),
            StubConnection(StubCursor()),
        ]
    )
    updated = await MySQLDemarcheRepository(lambda: next(conns)).update_status(
        19, StatutDemarche.VALIDEE
    )
    assert updated is not None and updated.statut_demarche == StatutDemarche.VALIDEE

    del_conn = StubConnection(StubCursor(rowcount=2))
    assert await MySQLDemarcheRepository(lambda: del_conn).delete_by_user(10) == 2
    assert del_conn.commits == 1

    err_conn = StubConnection(StubCursor(error=RuntimeError("MySQL down")))
    with pytest.raises(RuntimeError, match="MySQL down"):
        await MySQLDemarcheRepository(lambda: err_conn).create(
            10, DemarcheCreate(type_demarche=TypeDemarche.RESERVATION_ESPACE)
        )
    assert err_conn.rollbacks == 1 and err_conn.closed is True


def test_demarche_repository_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_HOST", "db")
    assert isinstance(get_demarche_repository(), MySQLDemarcheRepository)

    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_demarche_repository(), InMemoryDemarcheRepository)
