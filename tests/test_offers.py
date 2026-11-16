import json
from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import ForbiddenException, NotFoundException
from app.main import create_app
from app.repositories.memory_offer_repository import (
    InMemoryOfferRepository,
    get_offer_repository,
)
from app.repositories.memory_user_repository import (
    InMemoryUserRepository,
    get_user_repository,
)
from app.repositories.mysql_offer_repository import MySQLOfferRepository
from app.repositories.mysql_user_repository import MySQLUserRepository
from app.schemas.offer import OfferCreate, OfferUpdate, StatutOffre, TypeContrat
from app.schemas.user import TypeProfil, UserRead
from app.services.offer_service import OfferService

SAMPLE_PASSWORD = "StrongPassword123!"  # noqa: S105

SAMPLE_OFFER_PAYLOAD = {
    "intitule_poste": "Développeur web junior",
    "description": "Développement React et FastAPI au sein d'une structure d'insertion.",
    "type_contrat": "CDI",
    "nom_entreprise": "Tech Insertion 93",
    "localisation": "Saint-Ouen-sur-Seine (93)",
    "salaire": "2 200 € brut / mois",
    "niveau_etude_requis": "Bac+2",
    "contact_recruteur": "recrutement@tech93.fr",
    "tags": ["React", "FastAPI", "Insertion"],
}


@pytest.fixture
def offer_repo() -> InMemoryOfferRepository:
    return InMemoryOfferRepository()


@pytest.fixture
def empty_offer_repo() -> InMemoryOfferRepository:
    return InMemoryOfferRepository(seed=False)


@pytest.fixture
def user_repo() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
async def offers_client(
    offer_repo: InMemoryOfferRepository,
    user_repo: InMemoryUserRepository,
) -> AsyncGenerator[AsyncClient, None]:
    application = create_app()
    application.dependency_overrides[get_offer_repository] = lambda: offer_repo
    application.dependency_overrides[get_user_repository] = lambda: user_repo
    try:
        async with AsyncClient(
            transport=ASGITransport(app=application),
            base_url="http://test",
        ) as test_client:
            yield test_client
    finally:
        application.dependency_overrides.clear()


def _make_user(user_id: int, type_profil: TypeProfil) -> UserRead:
    return UserRead(
        id_utilisateur=user_id,
        nom="Test",
        prenom="User",
        email=f"user{user_id}@example.com",
        type_profil=type_profil,
        date_creation=date(2026, 11, 16),
    )


async def _register_and_login(
    client: AsyncClient,
    email: str,
    type_profil: str,
    chauffeur_profile: dict | None = None,
) -> tuple[str, dict]:
    reg_payload: dict = {
        "nom": "Dupont",
        "prenom": "Claire",
        "email": email,
        "type_profil": type_profil,
        "mot_de_passe": SAMPLE_PASSWORD,
    }
    if chauffeur_profile is not None:
        reg_payload["chauffeur_profile"] = chauffeur_profile

    reg_resp = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_resp.status_code == 201

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "mot_de_passe": SAMPLE_PASSWORD},
    )
    assert login_resp.status_code == 200
    token_data = login_resp.json()["data"]
    return token_data["access_token"], token_data["user"]


def test_offer_schemas_validation() -> None:
    created = OfferCreate(
        intitule_poste="  Développeur Python  ",
        description="  Poste backend FastAPI en Seine-Saint-Denis. ",
        type_contrat=TypeContrat.CDI,
        nom_entreprise="  Ingeco Tech  ",
        localisation="  Saint-Denis (93) ",
        salaire="  2 400 € brut  ",
        niveau_etude_requis="  Bac+2 ",
        contact_recruteur="  rh@ingecotech.fr  ",
        tags=["  Python  ", "", "  FastAPI "],
    )
    assert created.intitule_poste == "Développeur Python"
    assert created.description == "Poste backend FastAPI en Seine-Saint-Denis."
    assert created.nom_entreprise == "Ingeco Tech"
    assert created.localisation == "Saint-Denis (93)"
    assert created.salaire == "2 400 € brut"
    assert created.niveau_etude_requis == "Bac+2"
    assert created.contact_recruteur == "rh@ingecotech.fr"
    assert created.tags == ["Python", "FastAPI"]
    assert created.statut == StatutOffre.ACTIVE

    with pytest.raises(ValidationError):
        OfferCreate(
            intitule_poste="   ",
            description="Description valide",
            nom_entreprise="Entreprise",
            localisation="Bobigny (93)",
        )

    with pytest.raises(ValidationError):
        OfferUpdate(intitule_poste="   ")

    update = OfferUpdate(
        intitule_poste="  Nouveau titre  ",
        salaire="   ",
        statut=StatutOffre.CLOSED,
    )
    assert update.intitule_poste == "Nouveau titre"
    assert update.salaire is None
    assert update.statut == StatutOffre.CLOSED


@pytest.mark.asyncio
async def test_in_memory_offer_repository(
    offer_repo: InMemoryOfferRepository,
    empty_offer_repo: InMemoryOfferRepository,
) -> None:
    seeded = await offer_repo.list_all()
    assert len(seeded) == 3

    assert await empty_offer_repo.list_all() == []
    assert await empty_offer_repo.get_by_id(999) is None
    assert await empty_offer_repo.update(999, OfferUpdate(intitule_poste="X")) is None
    assert await empty_offer_repo.delete(999) is False

    created = await empty_offer_repo.create(
        OfferCreate(
            intitule_poste="Agent d'accueil",
            description="Accueil du public à Montreuil.",
            type_contrat=TypeContrat.CDD,
            nom_entreprise="Mairie de Montreuil",
            localisation="Montreuil (93)",
        ),
        created_by=10,
    )
    assert created.id_offre == 1
    assert created.created_by == 10

    fetched = await empty_offer_repo.get_by_id(1)
    assert fetched is not None
    assert fetched.intitule_poste == "Agent d'accueil"

    updated = await empty_offer_repo.update(1, OfferUpdate(localisation="Pantin (93)"))
    assert updated is not None
    assert updated.localisation == "Pantin (93)"
    assert updated.intitule_poste == "Agent d'accueil"

    assert await empty_offer_repo.delete(1) is True
    assert await empty_offer_repo.get_by_id(1) is None


@pytest.mark.asyncio
async def test_offer_service_rbac_and_filters(offer_repo: InMemoryOfferRepository) -> None:
    service = OfferService(repository=offer_repo)

    all_offers = await service.list_offers()
    assert len(all_offers) == 3

    cdi_offers = await service.list_offers(type_contrat=TypeContrat.CDI)
    assert len(cdi_offers) == 1
    assert cdi_offers[0].type_contrat == TypeContrat.CDI

    bobigny_offers = await service.list_offers(localisation="bobigny")
    assert len(bobigny_offers) == 1
    assert "Bobigny" in bobigny_offers[0].localisation

    tag_search = await service.list_offers(search="16-25 ans")
    assert len(tag_search) == 1
    assert tag_search[0].nom_entreprise == "Tech Insertion Bobigny"

    with pytest.raises(NotFoundException):
        await service.get_offer(9999)

    partenaire_one = _make_user(10, TypeProfil.PARTENAIRE)
    partenaire_two = _make_user(20, TypeProfil.PARTENAIRE)
    usager = _make_user(30, TypeProfil.USAGER)
    admin = _make_user(40, TypeProfil.ADMIN)

    payload = OfferCreate(
        intitule_poste="Animateur numérique",
        description="Accompagnement aux outils informatiques.",
        type_contrat=TypeContrat.CDI,
        nom_entreprise="Espace 93",
        localisation="Aubervilliers (93)",
    )

    with pytest.raises(ForbiddenException):
        await service.create_offer(payload, usager)

    created = await service.create_offer(payload, partenaire_one)
    assert created.created_by == 10

    with pytest.raises(ForbiddenException):
        await service.update_offer(
            created.id_offre, OfferUpdate(intitule_poste="Hack"), partenaire_two
        )

    with pytest.raises(ForbiddenException):
        await service.delete_offer(created.id_offre, partenaire_two)

    with pytest.raises(NotFoundException):
        await service.update_offer(9999, OfferUpdate(intitule_poste="Missing"), admin)

    with pytest.raises(NotFoundException):
        await service.delete_offer(9999, admin)

    updated_by_creator = await service.update_offer(
        created.id_offre, OfferUpdate(intitule_poste="Médiateur numérique"), partenaire_one
    )
    assert updated_by_creator.intitule_poste == "Médiateur numérique"

    updated_by_admin = await service.update_offer(
        created.id_offre, OfferUpdate(statut=StatutOffre.CLOSED), admin
    )
    assert updated_by_admin.statut == StatutOffre.CLOSED

    await service.delete_offer(created.id_offre, admin)
    with pytest.raises(NotFoundException):
        await service.get_offer(created.id_offre)


@pytest.mark.asyncio
async def test_api_offers_public_read_and_filters(offers_client: AsyncClient) -> None:
    list_resp = await offers_client.get("/api/v1/offers")
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["success"] is True
    assert len(body["data"]) == 3

    filtered_resp = await offers_client.get(
        "/api/v1/offers",
        params={"type_contrat": "Alternance", "search": "numérique"},
    )
    assert filtered_resp.status_code == 200
    filtered = filtered_resp.json()["data"]
    assert len(filtered) == 1
    assert filtered[0]["type_contrat"] == "Alternance"

    one_resp = await offers_client.get(f"/api/v1/offers/{filtered[0]['id_offre']}")
    assert one_resp.status_code == 200
    assert one_resp.json()["data"]["id_offre"] == filtered[0]["id_offre"]

    missing_resp = await offers_client.get("/api/v1/offers/99999")
    assert missing_resp.status_code == 404


@pytest.mark.asyncio
async def test_api_offers_create_permissions(offers_client: AsyncClient) -> None:
    partenaire_token, partenaire_user = await _register_and_login(
        offers_client, "partner1@ingeco.fr", "partenaire"
    )
    usager_token, _ = await _register_and_login(offers_client, "usager@ingeco.fr", "usager")
    chauffeur_token, _ = await _register_and_login(
        offers_client,
        "chauffeur@ingeco.fr",
        "chauffeur",
        {"num_permis": "B-93-001"},
    )
    admin_token, admin_user = await _register_and_login(offers_client, "admin@ingeco.fr", "admin")

    # Unauthenticated creation -> 401
    unauth_create = await offers_client.post("/api/v1/offers", json=SAMPLE_OFFER_PAYLOAD)
    assert unauth_create.status_code == 401

    # Usager & Chauffeur cannot create -> 403
    for blocked_token in (usager_token, chauffeur_token):
        resp = await offers_client.post(
            "/api/v1/offers",
            json=SAMPLE_OFFER_PAYLOAD,
            headers={"Authorization": f"Bearer {blocked_token}"},
        )
        assert resp.status_code == 403

    # Partenaire creates offer -> 201
    create_resp = await offers_client.post(
        "/api/v1/offers",
        json=SAMPLE_OFFER_PAYLOAD,
        headers={"Authorization": f"Bearer {partenaire_token}"},
    )
    assert create_resp.status_code == 201
    created = create_resp.json()["data"]
    assert created["created_by"] == partenaire_user["id_utilisateur"]
    assert created["intitule_poste"] == "Développeur web junior"

    # Admin creates offer -> 201
    admin_create = await offers_client.post(
        "/api/v1/offers",
        json={**SAMPLE_OFFER_PAYLOAD, "intitule_poste": "Offre Admin"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_create.status_code == 201
    assert admin_create.json()["data"]["created_by"] == admin_user["id_utilisateur"]

    # Invalid payload -> 422
    bad_create = await offers_client.post(
        "/api/v1/offers",
        json={**SAMPLE_OFFER_PAYLOAD, "intitule_poste": "   "},
        headers={"Authorization": f"Bearer {partenaire_token}"},
    )
    assert bad_create.status_code == 422


@pytest.mark.asyncio
async def test_api_offers_update_and_delete_permissions(offers_client: AsyncClient) -> None:
    partenaire1_token, _ = await _register_and_login(
        offers_client, "creator1@ingeco.fr", "partenaire"
    )
    partenaire2_token, _ = await _register_and_login(
        offers_client, "creator2@ingeco.fr", "partenaire"
    )
    usager_token, _ = await _register_and_login(offers_client, "viewer@ingeco.fr", "usager")
    admin_token, _ = await _register_and_login(offers_client, "superadmin@ingeco.fr", "admin")

    create_resp = await offers_client.post(
        "/api/v1/offers",
        json=SAMPLE_OFFER_PAYLOAD,
        headers={"Authorization": f"Bearer {partenaire1_token}"},
    )
    assert create_resp.status_code == 201
    offer_id = create_resp.json()["data"]["id_offre"]

    # Another partenaire or usager cannot PUT, PATCH, or DELETE -> 403
    for other_token in (partenaire2_token, usager_token):
        assert (
            await offers_client.put(
                f"/api/v1/offers/{offer_id}",
                json={"intitule_poste": "Tentative"},
                headers={"Authorization": f"Bearer {other_token}"},
            )
        ).status_code == 403
        assert (
            await offers_client.patch(
                f"/api/v1/offers/{offer_id}",
                json={"intitule_poste": "Tentative"},
                headers={"Authorization": f"Bearer {other_token}"},
            )
        ).status_code == 403
        assert (
            await offers_client.delete(
                f"/api/v1/offers/{offer_id}",
                headers={"Authorization": f"Bearer {other_token}"},
            )
        ).status_code == 403

    # Creator can PUT and PATCH their own offer -> 200
    put_creator = await offers_client.put(
        f"/api/v1/offers/{offer_id}",
        json={"intitule_poste": "Développeur Full-Stack Junior", "salaire": "2 350 € brut"},
        headers={"Authorization": f"Bearer {partenaire1_token}"},
    )
    assert put_creator.status_code == 200
    assert put_creator.json()["data"]["intitule_poste"] == "Développeur Full-Stack Junior"

    patch_creator = await offers_client.patch(
        f"/api/v1/offers/{offer_id}",
        json={"localisation": "Pantin (93)"},
        headers={"Authorization": f"Bearer {partenaire1_token}"},
    )
    assert patch_creator.status_code == 200
    assert patch_creator.json()["data"]["localisation"] == "Pantin (93)"

    # Admin can update and delete an offer created by someone else -> 200
    admin_patch = await offers_client.patch(
        f"/api/v1/offers/{offer_id}",
        json={"statut": "closed"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_patch.status_code == 200
    assert admin_patch.json()["data"]["statut"] == "closed"

    admin_del = await offers_client.delete(
        f"/api/v1/offers/{offer_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_del.status_code == 200
    assert (await offers_client.get(f"/api/v1/offers/{offer_id}")).status_code == 404

    # Creator can delete their own offer -> 200
    p2_resp = await offers_client.post(
        "/api/v1/offers",
        json={**SAMPLE_OFFER_PAYLOAD, "intitule_poste": "Offre Partenaire 2"},
        headers={"Authorization": f"Bearer {partenaire2_token}"},
    )
    assert p2_resp.status_code == 201
    p2_offer_id = p2_resp.json()["data"]["id_offre"]

    creator_del = await offers_client.delete(
        f"/api/v1/offers/{p2_offer_id}",
        headers={"Authorization": f"Bearer {partenaire2_token}"},
    )
    assert creator_del.status_code == 200
    assert (await offers_client.get(f"/api/v1/offers/{p2_offer_id}")).status_code == 404


class _StubCursor:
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


class _StubConnection:
    def __init__(self, cursor: _StubCursor) -> None:
        self._stub_cursor = cursor
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self) -> _StubCursor:
        return self._stub_cursor

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_in_memory_offer_repository_dataset_loading(tmp_path: Path) -> None:
    dataset_file = tmp_path / "dataset.json"
    dataset_file.write_text(
        json.dumps(
            {
                "OFFRE_EMPLOI": [
                    {
                        "id_offre": 1,
                        "intitule_poste": "Animateur jeunesse",
                        "description": "Animation de quartier.",
                        "salaire": "1 850 € brut",
                        "niveau_etude_requis": "Sans diplôme",
                        "type_contrat": "CDI",
                        "localisation": "Drancy (93)",
                        "date_publication": "2026-10-15",
                        "date_fermeture_candidature": "2026-12-31",
                        "nom_entreprise": "Seine Rénovation",
                        "contact_recruteur": "rh@seine93.fr",
                    },
                    {
                        "id_offre": 2,
                        "intitule_poste": "Assistant administratif",
                        "description": "Gestion administrative.",
                        "salaire": "2 000 € brut",
                        "niveau_etude_requis": "Bac+2",
                        "type_contrat": "CDD",
                        "localisation": "Bobigny (93)",
                        "date_publication": "2026-10-16",
                        "date_fermeture_candidature": None,
                        "nom_entreprise": "Tech Insertion",
                        "contact_recruteur": None,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    loaded_repo = InMemoryOfferRepository(load_from_dataset=True, dataset_path=dataset_file)
    offers = await loaded_repo.list_all()
    assert [o.id_offre for o in offers] == [2, 1]
    created = await loaded_repo.create(
        OfferCreate(
            intitule_poste="Nouvelle offre",
            description="Description",
            type_contrat=TypeContrat.STAGE,
            nom_entreprise="Ingeco",
            localisation="Pantin (93)",
        ),
        created_by=9,
    )
    assert created.id_offre == 3

    fallback_repo = InMemoryOfferRepository(
        load_from_dataset=True, dataset_path=tmp_path / "missing.json"
    )
    assert len(await fallback_repo.list_all()) == 3


@pytest.mark.asyncio
async def test_mysql_offer_repository_reads() -> None:
    sample_tuple = (
        10,
        "Technicien fibre",
        "Déploiement fibre optique en Seine-Saint-Denis.",
        "2 150 € brut",
        "CAP/BEP",
        "CDI",
        "Sevran (93)",
        date(2026, 10, 15),
        date(2026, 12, 31),
        "Fibre 93",
        "jobs@fibre93.fr",
    )
    list_cursor = _StubCursor(rows=[sample_tuple])
    list_conn = _StubConnection(list_cursor)
    listed = await MySQLOfferRepository(lambda: list_conn).list_all()
    assert len(listed) == 1
    assert listed[0].id_offre == 10
    assert listed[0].tags == ["CDI", "CAP/BEP"]
    assert list_cursor.closed and list_conn.closed

    dict_row = {
        "id_offre": 11,
        "intitule_poste": "Développeur Python",
        "description": "Backend FastAPI.",
        "salaire": None,
        "niveau_etude_requis": None,
        "type_contrat": "Alternance",
        "localisation": "Pantin (93)",
        "date_publication": datetime(2026, 10, 15, tzinfo=UTC),
        "date_fermeture_candidature": "2026-12-31",
        "nom_entreprise": "Ingeco Tech",
        "contact_recruteur": None,
    }
    found = await MySQLOfferRepository(
        lambda: _StubConnection(_StubCursor(one_row=dict_row))
    ).get_by_id(11)
    assert found is not None
    assert found.id_offre == 11
    assert found.date_fermeture_candidature == date(2026, 12, 31)

    empty_repo = MySQLOfferRepository(lambda: _StubConnection(_StubCursor(one_row=None)))
    assert await empty_repo.get_by_id(404) is None
    assert await empty_repo.update(404, OfferUpdate(intitule_poste="None")) is None


@pytest.mark.asyncio
async def test_mysql_offer_repository_writes_and_errors() -> None:
    meta: dict[int, dict[str, Any]] = {}
    create_conn = _StubConnection(_StubCursor(lastrowid=55))
    created = await MySQLOfferRepository(lambda: create_conn, meta_store=meta).create(
        OfferCreate(
            intitule_poste="Médiateur",
            description="Accompagnement terrain.",
            type_contrat=TypeContrat.CDD,
            nom_entreprise="Maison 93",
            localisation="Bondy (93)",
            tags=["Insertion"],
        ),
        created_by=7,
    )
    assert created.id_offre == 55
    assert created.created_by == 7
    assert create_conn.commits == 1

    dict_row = {
        "id_offre": 11,
        "intitule_poste": "Développeur Python",
        "description": "Backend FastAPI.",
        "salaire": None,
        "niveau_etude_requis": None,
        "type_contrat": "Alternance",
        "localisation": "Pantin (93)",
        "date_publication": None,
        "date_fermeture_candidature": None,
        "nom_entreprise": "Ingeco Tech",
        "contact_recruteur": None,
    }
    update_conn = _StubConnection(_StubCursor(one_row=dict_row))
    updated = await MySQLOfferRepository(lambda: update_conn, meta_store=meta).update(
        11,
        OfferUpdate(intitule_poste="Développeur Senior", statut=StatutOffre.CLOSED),
    )
    assert updated is not None
    assert updated.intitule_poste == "Développeur Senior"
    assert updated.statut == StatutOffre.CLOSED
    assert update_conn.commits == 1

    del_conn = _StubConnection(_StubCursor(rowcount=1))
    assert await MySQLOfferRepository(lambda: del_conn, meta_store=meta).delete(55) is True
    assert del_conn.commits == 1

    err_conn = _StubConnection(_StubCursor(error=RuntimeError("MySQL unavailable")))
    with pytest.raises(RuntimeError, match="MySQL unavailable"):
        await MySQLOfferRepository(lambda: err_conn).create(
            OfferCreate(
                intitule_poste="Err",
                description="Desc",
                nom_entreprise="Corp",
                localisation="Bobigny (93)",
            ),
            created_by=1,
        )
    assert err_conn.rollbacks == 1
    assert err_conn.closed is True

    upd_err_conn = _StubConnection(_StubCursor(one_row=dict_row))

    def _upd_conn_factory() -> _StubConnection:
        if upd_err_conn.commits == 0 and not upd_err_conn.closed:
            return upd_err_conn
        return _StubConnection(_StubCursor(error=RuntimeError("Update failed")))

    with pytest.raises(RuntimeError, match="Update failed"):
        await MySQLOfferRepository(_upd_conn_factory).update(11, OfferUpdate(intitule_poste="Fail"))

    del_err_conn = _StubConnection(_StubCursor(error=RuntimeError("Delete failed")))
    with pytest.raises(RuntimeError, match="Delete failed"):
        await MySQLOfferRepository(lambda: del_err_conn).delete(11)
    assert del_err_conn.rollbacks == 1


def test_repository_factory_uses_mysql_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_HOST", "db")
    assert isinstance(get_offer_repository(), MySQLOfferRepository)
    assert isinstance(get_user_repository(), MySQLUserRepository)

    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_offer_repository(), InMemoryOfferRepository)
    assert isinstance(get_user_repository(), InMemoryUserRepository)
