from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.exceptions import ForbiddenException, NotFoundException, ValidationException
from app.repositories.memory_actualite_repository import (
    InMemoryActualiteRepository,
    get_actualite_repository,
)
from app.repositories.mysql_actualite_repository import MySQLActualiteRepository
from app.schemas.actualite import ActualiteCreate, ActualiteUpdate, CategorieActualite
from app.schemas.user import TypeProfil, UserRead
from app.services.actualite_service import ActualiteService
from tests.helpers import StubConnection, StubCursor, make_user, overridden_client


def _payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "titre": "  La logistique recrute  ",
        "contenu": "Des postes sans diplôme à Saint-Denis.",
        "categorie": "alerte_recrutement",
        "image_url": "https://example.org/photo.jpg",
        "source": " INGECO ",
    }
    payload.update(overrides)
    return payload


def test_actualite_schema_validation() -> None:
    created = ActualiteCreate.model_validate(_payload(image_url="  "))
    assert created.titre == "La logistique recrute"
    assert created.image_url is None
    assert created.source == "INGECO"
    assert ActualiteCreate.model_validate(_payload(image_url="/img/a.png")).image_url

    with pytest.raises(ValidationError):
        ActualiteCreate.model_validate(_payload(image_url="javascript:alert(1)"))
    with pytest.raises(ValidationError):
        ActualiteCreate.model_validate(_payload(contenu="   "))
    with pytest.raises(ValidationError):
        ActualiteCreate.model_validate(_payload(categorie="sport"))

    assert ActualiteUpdate.model_validate({"source": "  "}).source is None


async def test_in_memory_actualite_repository() -> None:
    seeded = await InMemoryActualiteRepository().list_all()
    assert len(seeded) >= 3
    dates = [a.date_publication for a in seeded]
    assert dates == sorted(dates, reverse=True)

    repo = InMemoryActualiteRepository(seed=False)
    created = await repo.create(ActualiteCreate.model_validate(_payload()), created_by=3)
    assert created.id_actualite == 1
    assert await repo.get_by_id(1) == created
    updated = await repo.update(1, ActualiteUpdate(titre="Nouveau titre"))
    assert updated is not None
    assert updated.titre == "Nouveau titre"
    assert await repo.update(2, ActualiteUpdate(titre="x")) is None
    assert await repo.delete(1) is True
    assert await repo.delete(1) is False


def test_actualite_repository_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_actualite_repository(), InMemoryActualiteRepository)
    monkeypatch.setattr(settings, "DATABASE_HOST", "localhost")
    assert isinstance(get_actualite_repository(), MySQLActualiteRepository)


async def test_actualite_service() -> None:
    service = ActualiteService(InMemoryActualiteRepository(seed=False))
    usager = make_user(1)
    partner = make_user(2, TypeProfil.PARTENAIRE)
    other = make_user(3, TypeProfil.PARTENAIRE)
    admin = make_user(4, TypeProfil.ADMIN)

    with pytest.raises(ForbiddenException):
        await service.create_actualite(ActualiteCreate.model_validate(_payload()), usager)
    alert = await service.create_actualite(ActualiteCreate.model_validate(_payload()), partner)
    await service.create_actualite(
        ActualiteCreate.model_validate(
            _payload(titre="Ateliers numériques", categorie="article", source=None)
        ),
        admin,
    )

    assert len(await service.list_actualites()) == 2
    alerts = await service.list_actualites(categorie=CategorieActualite.ALERTE_RECRUTEMENT)
    assert [a.titre for a in alerts] == ["La logistique recrute"]
    assert [a.titre for a in await service.list_actualites(search=" NUMÉRIQUES ")] == [
        "Ateliers numériques"
    ]
    assert len(await service.list_actualites(search="ingeco")) == 1

    with pytest.raises(NotFoundException):
        await service.get_actualite(99)
    with pytest.raises(ForbiddenException):
        await service.update_actualite(alert.id_actualite, ActualiteUpdate(titre="x"), other)
    with pytest.raises(ValidationException):
        await service.update_actualite(
            alert.id_actualite, ActualiteUpdate.model_validate({"titre": None}), partner
        )
    updated = await service.update_actualite(
        alert.id_actualite, ActualiteUpdate(contenu="Mise à jour"), partner
    )
    assert updated.contenu == "Mise à jour"

    with pytest.raises(ForbiddenException):
        await service.delete_actualite(alert.id_actualite, usager)
    await service.delete_actualite(alert.id_actualite, admin)
    with pytest.raises(NotFoundException):
        await service.get_actualite(alert.id_actualite)


class _CurrentUser:
    def __init__(self) -> None:
        self.user: UserRead = make_user(1)

    def __call__(self) -> UserRead:
        return self.user


@pytest.fixture
async def api() -> AsyncGenerator[tuple[AsyncClient, _CurrentUser], None]:
    current = _CurrentUser()
    repo = InMemoryActualiteRepository(seed=False)
    async with overridden_client(
        {get_actualite_repository: lambda: repo, get_current_user: current}
    ) as client:
        yield client, current


async def test_actualites_api(api: tuple[AsyncClient, _CurrentUser]) -> None:
    client, current = api
    assert (await client.post("/api/v1/actualites", json=_payload())).status_code == 403

    current.user = make_user(2, TypeProfil.PARTENAIRE)
    created = await client.post("/api/v1/actualites", json=_payload())
    assert created.status_code == 201
    news_id = created.json()["data"]["id_actualite"]
    assert (await client.post("/api/v1/actualites", json=_payload(titre=""))).status_code == 422

    listing = await client.get("/api/v1/actualites", params={"categorie": "alerte_recrutement"})
    assert [a["id_actualite"] for a in listing.json()["data"]] == [news_id]
    assert (await client.get("/api/v1/actualites", params={"search": "zzz"})).json()["data"] == []
    assert (await client.get(f"/api/v1/actualites/{news_id}")).status_code == 200
    assert (await client.get("/api/v1/actualites/999")).status_code == 404

    patched = await client.patch(f"/api/v1/actualites/{news_id}", json={"categorie": "article"})
    assert patched.json()["data"]["categorie"] == "article"
    deleted = await client.delete(f"/api/v1/actualites/{news_id}")
    assert deleted.status_code == 200


async def test_mysql_actualite_repository() -> None:
    row = {
        "id_actualite": 2,
        "titre": "Actualité Territoriale #2",
        "contenu": "Les acteurs locaux se mobilisent.",
        "categorie": "emploi",
        "image_url": "https://images.example.org/a.jpg",
        "date_publication": datetime(2030, 3, 1, 8),
    }
    cursor = StubCursor(
        rows=[
            row,
            (3, "Titre", "Contenu", "territoire", None, "2030-02-01 10:00:00"),
            {
                **row,
                "id_actualite": 4,
                "categorie": "nouveaute_partenaire",
                "date_publication": None,
            },
        ]
    )
    items = await MySQLActualiteRepository(lambda: StubConnection(cursor)).list_all()
    assert [a.categorie for a in items] == [
        CategorieActualite.ALERTE_RECRUTEMENT,
        CategorieActualite.ARTICLE,
        CategorieActualite.NOUVEAUTE_PARTENAIRE,
    ]
    assert "ORDER BY date_publication DESC" in cursor.queries[0][0]

    found = await MySQLActualiteRepository(
        lambda: StubConnection(StubCursor(one_row=row))
    ).get_by_id(2)
    assert found is not None
    assert (
        await MySQLActualiteRepository(lambda: StubConnection(StubCursor(one_row=None))).get_by_id(
            2
        )
        is None
    )

    meta: dict[int, dict[str, Any]] = {}
    create_conn = StubConnection(StubCursor(lastrowid=12))
    created = await MySQLActualiteRepository(lambda: create_conn, meta_store=meta).create(
        ActualiteCreate.model_validate(_payload()), created_by=5
    )
    assert created.id_actualite == 12
    assert meta[12] == {"source": "INGECO", "created_by": 5}

    conns = iter(
        [
            StubConnection(StubCursor(one_row={**row, "id_actualite": 12})),
            StubConnection(StubCursor()),
        ]
    )
    updated = await MySQLActualiteRepository(lambda: next(conns), meta_store=meta).update(
        12, ActualiteUpdate(titre="Titre modifié")
    )
    assert updated is not None
    assert updated.titre == "Titre modifié"
    assert updated.created_by == 5
    assert (
        await MySQLActualiteRepository(lambda: StubConnection(StubCursor(one_row=None))).update(
            12, ActualiteUpdate(titre="x")
        )
        is None
    )

    del_repo = MySQLActualiteRepository(
        lambda: StubConnection(StubCursor(rowcount=1)), meta_store=meta
    )
    assert await del_repo.delete(12) is True
    assert 12 not in meta
    assert (
        await MySQLActualiteRepository(lambda: StubConnection(StubCursor(rowcount=0))).delete(12)
        is False
    )
