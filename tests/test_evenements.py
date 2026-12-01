from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.repositories.memory_demarche_repository import (
    InMemoryDemarcheRepository,
    get_demarche_repository,
)
from app.repositories.memory_evenement_repository import (
    InMemoryEvenementRepository,
    get_evenement_repository,
)
from app.repositories.memory_inscription_repository import (
    InMemoryInscriptionRepository,
    get_inscription_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.repositories.mysql_base import parse_naive_datetime
from app.repositories.mysql_evenement_repository import MySQLEvenementRepository
from app.repositories.mysql_inscription_repository import MySQLInscriptionRepository
from app.schemas.demarche import StatutDemarche, TypeDemarche
from app.schemas.evenement import (
    EvenementCreate,
    EvenementFilters,
    EvenementUpdate,
    FormatEvenement,
    PublicCible,
    StatutInscription,
    TypeEvenement,
    to_naive_local,
)
from app.schemas.user import TypeProfil, UserRead
from app.services.evenement_service import EvenementService
from tests.helpers import (
    StubConnection,
    StubCursor,
    make_user,
    overridden_client,
    register_and_login,
)

IN_TEN_DAYS = datetime.combine(date.today() + timedelta(days=10), datetime.min.time()).replace(
    hour=14
)


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "titre": "  Atelier CV minute  ",
        "description": "Améliorer son CV avec un conseiller.",
        "type_evenement": "emploi",
        "format_evenement": "atelier",
        "date_debut": IN_TEN_DAYS.isoformat(),
        "date_fin": (IN_TEN_DAYS + timedelta(hours=2)).isoformat(),
        "lieu": "Maison de Quartier, Saint-Denis",
        "informations_acces": "Métro 13",
        "intervenants": [" Conseillère emploi ", ""],
        "nb_places_max": 2,
        "public_cible": "jeunes",
    }
    payload.update(overrides)
    return payload


def _create(**overrides: Any) -> EvenementCreate:
    return EvenementCreate.model_validate(_payload(**overrides))


# --------------------------------------------------------------------------- schemas


def test_evenement_schema_normalization_and_validation() -> None:
    created = _create(description="   ", informations_acces=None)
    assert created.titre == "Atelier CV minute"
    assert created.description is None
    assert created.intervenants == ["Conseillère emploi"]
    assert created.format_evenement == FormatEvenement.ATELIER

    aware = _create(date_debut="2030-01-10T10:00:00+00:00", date_fin=None)
    assert aware.date_debut.tzinfo is None
    assert to_naive_local(datetime(2030, 1, 1, tzinfo=UTC)).tzinfo is None

    with pytest.raises(ValidationError):
        _create(date_fin=(IN_TEN_DAYS - timedelta(hours=1)).isoformat())
    with pytest.raises(ValidationError):
        _create(nb_places_max=0)
    with pytest.raises(ValidationError):
        _create(type_evenement="sport")
    with pytest.raises(ValidationError):
        _create(titre="   ")

    update = EvenementUpdate.model_validate({"titre": "  Nouveau  ", "intervenants": ["A", " "]})
    assert update.titre == "Nouveau"
    assert update.intervenants == ["A"]


async def test_evenement_read_computed_fields() -> None:
    record = await InMemoryEvenementRepository(seed=False).create(
        _create(nb_places_max=2), created_by=1
    )
    assert record.places_restantes == 2
    assert record.complet is False
    full = record.model_copy(update={"nb_inscrits": 3})
    assert full.places_restantes == 0
    assert full.complet is True
    assert full.model_dump()["complet"] is True


# --------------------------------------------------------------------------- memory repos


async def test_in_memory_evenement_repository_crud() -> None:
    seeded = InMemoryEvenementRepository()
    items = await seeded.list_all()
    assert len(items) >= 5
    assert items == sorted(items, key=lambda e: e.date_debut)
    assert {e.type_evenement for e in items} >= {TypeEvenement.EMPLOI, TypeEvenement.CULTURE}

    repo = InMemoryEvenementRepository(seed=False)
    created = await repo.create(_create(), created_by=7)
    assert created.id_evenement == 1
    assert created.created_by == 7
    assert await repo.get_by_id(1) == created

    updated = await repo.update(1, EvenementUpdate(titre="Forum", nb_places_max=50))
    assert updated is not None
    assert updated.titre == "Forum"
    assert updated.nb_places_max == 50
    assert await repo.update(99, EvenementUpdate(titre="x")) is None

    assert await repo.delete(1) is True
    assert await repo.delete(1) is False


async def test_in_memory_inscription_repository() -> None:
    repo = InMemoryInscriptionRepository()
    first = await repo.create(1, 10)
    second = await repo.create(2, 10)
    await repo.create(1, 11)
    assert first.statut_inscription == StatutInscription.CONFIRMEE

    assert [i.id_inscription for i in await repo.list_by_user(10)] == [
        second.id_inscription,
        first.id_inscription,
    ]
    assert await repo.get_active(1, 10) == first
    assert await repo.count_active([1, 2, 3]) == {1: 2, 2: 1, 3: 0}

    cancelled = await repo.update_status(first.id_inscription, StatutInscription.ANNULEE)
    assert cancelled is not None
    assert cancelled.statut_inscription == StatutInscription.ANNULEE
    assert await repo.get_active(1, 10) is None
    assert await repo.count_active([1]) == {1: 1}
    assert await repo.update_status(999, StatutInscription.ANNULEE) is None

    assert await repo.delete_by_evenement(1) == 2
    assert await repo.count_active([1]) == {1: 0}


def test_repository_providers_switch_to_mysql(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_evenement_repository(), InMemoryEvenementRepository)
    assert isinstance(get_inscription_repository(), InMemoryInscriptionRepository)
    monkeypatch.setattr(settings, "DATABASE_HOST", "localhost")
    assert isinstance(get_evenement_repository(), MySQLEvenementRepository)
    assert isinstance(get_inscription_repository(), MySQLInscriptionRepository)


# --------------------------------------------------------------------------- service


@pytest.fixture
def service_parts() -> tuple[
    EvenementService, InMemoryEvenementRepository, InMemoryDemarcheRepository
]:
    evenements = InMemoryEvenementRepository(seed=False)
    demarches = InMemoryDemarcheRepository()
    service = EvenementService(evenements, InMemoryInscriptionRepository(), demarches)
    return service, evenements, demarches


async def test_service_filters(service_parts: Any) -> None:
    service, repo, _ = service_parts
    partner = make_user(1, TypeProfil.PARTENAIRE)
    tomorrow = datetime.combine(date.today() + timedelta(days=1), datetime.min.time())
    await repo.create(_create(date_debut=tomorrow.replace(hour=9).isoformat(), date_fin=None), 1)
    await repo.create(
        _create(
            titre="Concert solidaire",
            type_evenement="culture",
            format_evenement="autre",
            public_cible="tous",
            intervenants=["Orchestre de Bondy"],
            date_debut=(tomorrow + timedelta(days=20)).isoformat(),
            date_fin=None,
        ),
        1,
    )
    await repo.create(
        _create(
            titre="Atelier passé",
            date_debut=(tomorrow - timedelta(days=5)).isoformat(),
            date_fin=(tomorrow - timedelta(days=5, hours=-1)).isoformat(),
        ),
        1,
    )
    assert partner.type_profil == TypeProfil.PARTENAIRE

    assert len(await service.list_evenements()) == 3
    culture = await service.list_evenements(EvenementFilters(type_evenement=TypeEvenement.CULTURE))
    assert [e.titre for e in culture] == ["Concert solidaire"]
    forum = await service.list_evenements(EvenementFilters(format_evenement=FormatEvenement.FORUM))
    assert forum == []
    jeunes = await service.list_evenements(EvenementFilters(public_cible=PublicCible.JEUNES))
    assert len(jeunes) == 3  # "tous" events are always included
    porteurs = await service.list_evenements(
        EvenementFilters(public_cible=PublicCible.PORTEURS_PROJETS)
    )
    assert [e.titre for e in porteurs] == ["Concert solidaire"]
    window = await service.list_evenements(
        EvenementFilters(date_min=tomorrow.date(), date_max=tomorrow.date())
    )
    assert [e.titre for e in window] == ["Atelier CV minute"]
    upcoming = await service.list_evenements(EvenementFilters(a_venir=True))
    assert "Atelier passé" not in [e.titre for e in upcoming]
    searched = await service.list_evenements(EvenementFilters(search="  ORCHESTRE "))
    assert [e.titre for e in searched] == ["Concert solidaire"]


async def test_service_publication_rbac(service_parts: Any) -> None:
    service, _, _ = service_parts
    usager = make_user(1)
    partner = make_user(2, TypeProfil.PARTENAIRE)
    other_partner = make_user(3, TypeProfil.PARTENAIRE)
    admin = make_user(4, TypeProfil.ADMIN)

    with pytest.raises(ForbiddenException):
        await service.create_evenement(_create(), usager)
    created = await service.create_evenement(_create(), partner)
    assert created.created_by == 2

    with pytest.raises(NotFoundException):
        await service.get_evenement(999)
    with pytest.raises(ForbiddenException):
        await service.update_evenement(
            created.id_evenement, EvenementUpdate(titre="x"), other_partner
        )
    with pytest.raises(ForbiddenException):
        await service.delete_evenement(created.id_evenement, usager)

    updated = await service.update_evenement(
        created.id_evenement, EvenementUpdate(lieu="Bobigny"), partner
    )
    assert updated.lieu == "Bobigny"

    with pytest.raises(ValidationException) as invalid:
        await service.update_evenement(
            created.id_evenement,
            EvenementUpdate(date_fin=IN_TEN_DAYS - timedelta(days=1)),
            admin,
        )
    assert invalid.value.details

    await service.inscrire(created.id_evenement, usager)
    await service.inscrire(created.id_evenement, other_partner)
    with pytest.raises(ConflictException):
        await service.update_evenement(
            created.id_evenement, EvenementUpdate(nb_places_max=1), admin
        )

    await service.delete_evenement(created.id_evenement, admin)
    with pytest.raises(NotFoundException):
        await service.get_evenement(created.id_evenement)
    assert await service.list_mes_inscriptions(usager) == []


async def test_service_registration_flow(service_parts: Any) -> None:
    service, repo, demarches = service_parts
    karim = make_user(10)
    valerie = make_user(11)
    moussa = make_user(12)
    event = await repo.create(_create(nb_places_max=2), created_by=1)

    inscription = await service.inscrire(event.id_evenement, karim)
    assert inscription.statut_inscription == StatutInscription.CONFIRMEE
    history = await demarches.list_by_user(10)
    assert len(history) == 1
    assert history[0].type_demarche == TypeDemarche.INSCRIPTION_EVENEMENT
    assert history[0].reference_id == event.id_evenement
    assert history[0].statut_demarche == StatutDemarche.VALIDEE

    with pytest.raises(ConflictException):
        await service.inscrire(event.id_evenement, karim)

    await service.inscrire(event.id_evenement, valerie)
    refreshed = await service.get_evenement(event.id_evenement)
    assert refreshed.nb_inscrits == 2
    assert refreshed.complet is True
    with pytest.raises(ConflictException):
        await service.inscrire(event.id_evenement, moussa)

    cancelled = await service.annuler_inscription(event.id_evenement, karim)
    assert cancelled.statut_inscription == StatutInscription.ANNULEE
    with pytest.raises(NotFoundException):
        await service.annuler_inscription(event.id_evenement, karim)
    await service.inscrire(event.id_evenement, moussa)
    assert [i.statut_inscription for i in await service.list_mes_inscriptions(karim)] == [
        StatutInscription.ANNULEE
    ]

    with pytest.raises(NotFoundException):
        await service.inscrire(999, karim)

    past = await repo.create(
        _create(date_debut=(datetime.now() - timedelta(hours=1)).isoformat(), date_fin=None), 1
    )
    with pytest.raises(ValidationException):
        await service.inscrire(past.id_evenement, karim)


async def test_service_without_demarche_repository() -> None:
    repo = InMemoryEvenementRepository(seed=False)
    service = EvenementService(repo, InMemoryInscriptionRepository())
    event = await repo.create(_create(), created_by=1)
    inscription = await service.inscrire(event.id_evenement, make_user(5))
    assert inscription.id_evenement == event.id_evenement


# --------------------------------------------------------------------------- HTTP API


class _CurrentUser:
    def __init__(self) -> None:
        self.user: UserRead = make_user(1)

    def __call__(self) -> UserRead:
        return self.user


@pytest.fixture
async def api() -> AsyncGenerator[tuple[AsyncClient, _CurrentUser], None]:
    current = _CurrentUser()
    evenements = InMemoryEvenementRepository(seed=False)
    inscriptions = InMemoryInscriptionRepository()
    demarches = InMemoryDemarcheRepository()
    async with overridden_client(
        {
            get_evenement_repository: lambda: evenements,
            get_inscription_repository: lambda: inscriptions,
            get_demarche_repository: lambda: demarches,
            get_current_user: current,
        }
    ) as client:
        yield client, current


async def test_api_publication_and_listing(api: tuple[AsyncClient, _CurrentUser]) -> None:
    client, current = api

    current.user = make_user(1)
    forbidden = await client.post("/api/v1/evenements", json=_payload())
    assert forbidden.status_code == 403
    assert forbidden.json()["success"] is False

    current.user = make_user(2, TypeProfil.PARTENAIRE)
    created = await client.post("/api/v1/evenements", json=_payload())
    assert created.status_code == 201
    body = created.json()["data"]
    assert body["titre"] == "Atelier CV minute"
    assert body["places_restantes"] == 2
    event_id = body["id_evenement"]

    invalid = await client.post("/api/v1/evenements", json=_payload(type_evenement="sport"))
    assert invalid.status_code == 422

    listing = await client.get(
        "/api/v1/evenements",
        params={
            "type_evenement": "emploi",
            "date_min": IN_TEN_DAYS.date().isoformat(),
            "date_max": IN_TEN_DAYS.date().isoformat(),
            "a_venir": "true",
        },
    )
    assert listing.status_code == 200
    assert [e["id_evenement"] for e in listing.json()["data"]] == [event_id]
    empty = await client.get("/api/v1/evenements", params={"type_evenement": "culture"})
    assert empty.json()["data"] == []

    detail = await client.get(f"/api/v1/evenements/{event_id}")
    assert detail.status_code == 200
    assert (await client.get("/api/v1/evenements/999")).status_code == 404

    patched = await client.patch(f"/api/v1/evenements/{event_id}", json={"lieu": "Pantin"})
    assert patched.status_code == 200
    assert patched.json()["data"]["lieu"] == "Pantin"
    bad_patch = await client.patch(f"/api/v1/evenements/{event_id}", json={"titre": None})
    assert bad_patch.status_code == 422

    current.user = make_user(3, TypeProfil.PARTENAIRE)
    assert (await client.delete(f"/api/v1/evenements/{event_id}")).status_code == 403
    current.user = make_user(4, TypeProfil.ADMIN)
    deleted = await client.delete(f"/api/v1/evenements/{event_id}")
    assert deleted.status_code == 200
    assert deleted.json()["data"] is None


async def test_api_one_click_registration(api: tuple[AsyncClient, _CurrentUser]) -> None:
    client, current = api
    current.user = make_user(2, TypeProfil.ADMIN)
    event_id = (await client.post("/api/v1/evenements", json=_payload(nb_places_max=1))).json()[
        "data"
    ]["id_evenement"]

    current.user = make_user(10)
    registered = await client.post(f"/api/v1/evenements/{event_id}/inscription")
    assert registered.status_code == 201
    assert registered.json()["data"]["statut_inscription"] == "confirmee"
    assert (await client.post(f"/api/v1/evenements/{event_id}/inscription")).status_code == 409

    mine = await client.get("/api/v1/evenements/inscriptions")
    assert mine.status_code == 200
    assert [i["id_evenement"] for i in mine.json()["data"]] == [event_id]

    history = await client.get("/api/v1/demarches")
    assert history.json()["data"][0]["type_demarche"] == "inscription_evenement"

    current.user = make_user(11)
    full = await client.post(f"/api/v1/evenements/{event_id}/inscription")
    assert full.status_code == 409
    assert (await client.delete(f"/api/v1/evenements/{event_id}/inscription")).status_code == 404

    current.user = make_user(10)
    cancelled = await client.delete(f"/api/v1/evenements/{event_id}/inscription")
    assert cancelled.status_code == 200
    assert cancelled.json()["data"]["statut_inscription"] == "annulee"


async def test_api_registration_requires_authentication() -> None:
    evenements = InMemoryEvenementRepository()
    inscriptions = InMemoryInscriptionRepository()
    users = InMemoryUserRepository()
    async with overridden_client(
        {
            get_evenement_repository: lambda: evenements,
            get_inscription_repository: lambda: inscriptions,
            get_user_repository: lambda: users,
        }
    ) as client:
        public = await client.get("/api/v1/evenements")
        assert public.status_code == 200
        assert len(public.json()["data"]) >= 5
        assert (await client.post("/api/v1/evenements/1/inscription")).status_code == 401
        assert (await client.get("/api/v1/evenements/inscriptions")).status_code == 401
        token = await register_and_login(client, "karim.agenda@example.com")
        auth = await client.get(
            "/api/v1/evenements/inscriptions", headers={"Authorization": f"Bearer {token}"}
        )
        assert auth.status_code == 200
        assert auth.json()["data"] == []


# --------------------------------------------------------------------------- MySQL adapters


def _event_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id_evenement": 4,
        "titre": "Job-Dating Logistique #4",
        "description": "Événement territorial.",
        "type_evenement": "forum_emploi",
        "date_debut": datetime(2030, 11, 20, 14),
        "date_fin": "2030-11-20 17:30:00",
        "lieu": "Maison de Quartier, Bondy",
        "nb_places_max": 40,
        "public_cible": "jeunes",
    }
    row.update(overrides)
    return row


def test_parse_naive_datetime() -> None:
    assert parse_naive_datetime(None) is None
    assert parse_naive_datetime("") is None
    assert parse_naive_datetime(date(2030, 1, 2)) == datetime(2030, 1, 2)
    assert parse_naive_datetime("2030-01-02T10:00:00") == datetime(2030, 1, 2, 10)
    aware = datetime(2030, 1, 2, 10, tzinfo=timezone(timedelta(hours=2)))
    assert parse_naive_datetime(aware).tzinfo is None  # type: ignore[union-attr]


async def test_mysql_evenement_repository_reads() -> None:
    cursor = StubCursor(
        rows=[
            _event_row(),
            _event_row(id_evenement=5, type_evenement="culture", public_cible="inconnu"),
            _event_row(id_evenement=6, type_evenement="???", nb_places_max=None),
            tuple(_event_row(id_evenement=7, type_evenement="atelier_cv").values()),
        ]
    )
    items = await MySQLEvenementRepository(lambda: StubConnection(cursor)).list_all()
    assert "ORDER BY date_debut ASC" in cursor.queries[0][0]
    assert items[0].type_evenement == TypeEvenement.EMPLOI
    assert items[0].format_evenement == FormatEvenement.FORUM
    assert items[0].date_fin == datetime(2030, 11, 20, 17, 30)
    assert items[1].type_evenement == TypeEvenement.CULTURE
    assert items[1].public_cible == PublicCible.TOUS
    assert items[2].format_evenement == FormatEvenement.AUTRE
    assert items[2].nb_places_max == 20
    assert items[3].format_evenement == FormatEvenement.ATELIER

    found = await MySQLEvenementRepository(
        lambda: StubConnection(StubCursor(one_row=_event_row()))
    ).get_by_id(4)
    assert found is not None
    assert found.id_evenement == 4
    missing = await MySQLEvenementRepository(
        lambda: StubConnection(StubCursor(one_row=None))
    ).get_by_id(4)
    assert missing is None


async def test_mysql_evenement_repository_writes() -> None:
    meta: dict[int, dict[str, Any]] = {}
    create_cursor = StubCursor(lastrowid=42)
    create_conn = StubConnection(create_cursor)
    created = await MySQLEvenementRepository(lambda: create_conn, meta_store=meta).create(
        _create(format_evenement="masterclass"), created_by=9
    )
    assert created.id_evenement == 42
    assert create_conn.commits == 1
    assert "INSERT INTO EVENEMENT_AGENDA" in create_cursor.queries[0][0]
    assert meta[42]["format_evenement"] == FormatEvenement.MASTERCLASS
    assert meta[42]["created_by"] == 9

    stored_row = _event_row(id_evenement=42, type_evenement="emploi")
    conns = iter(
        [
            StubConnection(StubCursor(one_row=stored_row)),
            StubConnection(StubCursor()),
        ]
    )
    repo = MySQLEvenementRepository(lambda: next(conns), meta_store=meta)
    updated = await repo.update(42, EvenementUpdate(titre="Masterclass IA"))
    assert updated is not None
    assert updated.titre == "Masterclass IA"
    assert updated.format_evenement == FormatEvenement.MASTERCLASS
    assert updated.created_by == 9

    none_repo = MySQLEvenementRepository(lambda: StubConnection(StubCursor(one_row=None)))
    assert await none_repo.update(1, EvenementUpdate(titre="x")) is None

    del_repo = MySQLEvenementRepository(
        lambda: StubConnection(StubCursor(rowcount=1)), meta_store=meta
    )
    assert await del_repo.delete(42) is True
    assert 42 not in meta
    zero_repo = MySQLEvenementRepository(lambda: StubConnection(StubCursor(rowcount=0)))
    assert await zero_repo.delete(42) is False

    err_conn = StubConnection(StubCursor(error=RuntimeError("MySQL down")))
    with pytest.raises(RuntimeError):
        await MySQLEvenementRepository(lambda: err_conn).delete(1)
    assert err_conn.rollbacks == 1
    assert err_conn.closed is True


async def test_mysql_inscription_repository() -> None:
    row = {
        "id_inscription": 3,
        "id_evenement": 4,
        "id_utilisateur": 10,
        "date_inscription": datetime(2030, 1, 1, 9),
        "statut_inscription": "present",
    }
    list_cursor = StubCursor(rows=[row, (8, 4, 10, None, "annulee")])
    listed = await MySQLInscriptionRepository(lambda: StubConnection(list_cursor)).list_by_user(10)
    assert [i.id_inscription for i in listed] == [3, 8]
    assert list_cursor.queries[0][1] == (10,)

    active_cursor = StubCursor(one_row=row)
    active = await MySQLInscriptionRepository(lambda: StubConnection(active_cursor)).get_active(
        4, 10
    )
    assert active is not None
    assert active.statut_inscription == StatutInscription.PRESENT
    assert active_cursor.queries[0][1] == (4, 10, "confirmee", "present")
    none_active = await MySQLInscriptionRepository(
        lambda: StubConnection(StubCursor(one_row=None))
    ).get_active(4, 10)
    assert none_active is None

    count_cursor = StubCursor(rows=[(4, 3), {"id_evenement": 5, "COUNT(*)": 1}])
    counts = await MySQLInscriptionRepository(lambda: StubConnection(count_cursor)).count_active(
        [4, 5, 6]
    )
    assert counts == {4: 3, 5: 1, 6: 0}
    assert count_cursor.queries[0][1] == (4, 5, 6, "confirmee", "present")
    assert await MySQLInscriptionRepository(lambda: None).count_active([]) == {}

    create_conn = StubConnection(StubCursor(lastrowid=77))
    created = await MySQLInscriptionRepository(lambda: create_conn).create(4, 10)
    assert created.id_inscription == 77
    assert create_conn.commits == 1

    conns = iter([StubConnection(StubCursor(one_row=row)), StubConnection(StubCursor())])
    cancelled = await MySQLInscriptionRepository(lambda: next(conns)).update_status(
        3, StatutInscription.ANNULEE
    )
    assert cancelled is not None
    assert cancelled.statut_inscription == StatutInscription.ANNULEE
    missing = await MySQLInscriptionRepository(
        lambda: StubConnection(StubCursor(one_row=None))
    ).update_status(3, StatutInscription.ANNULEE)
    assert missing is None

    deleted = await MySQLInscriptionRepository(
        lambda: StubConnection(StubCursor(rowcount=5))
    ).delete_by_evenement(4)
    assert deleted == 5
