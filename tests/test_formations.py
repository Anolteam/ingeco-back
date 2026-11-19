from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.exceptions import NotFoundException
from app.core.security import create_access_token
from app.main import create_app
from app.repositories.memory_formation_repository import (
    InMemoryFormationRepository,
    get_formation_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.schemas.formation import FormationCreate, FormationUpdate, PreinscriptionCreate
from app.schemas.user import TypeProfil, UserRegister

FORMATION_PAYLOAD = {
    "titre": "Initiation informatique",
    "description": "Prendre en main les outils numériques du quotidien.",
    "objectifs": "Savoir envoyer un e-mail et utiliser un navigateur.",
    "prerequis": "Aucun prérequis",
    "duree": "21 heures",
    "prise_en_charge_financiere": "Atelier gratuit pour les participants.",
    "categorie": "remise_a_niveau",
}
PREINSCRIPTION_PAYLOAD = {
    "nom": "  Dupont  ",
    "prenom": "  Camille  ",
    "email": "  Camille.Dupont@Example.com  ",
    "telephone": "  0600000000  ",
    "message": "  Je souhaite découvrir les outils numériques.  ",
}
BASE_URL = "/api/v1/formations"


def auth_headers(profile: TypeProfil = TypeProfil.ADMIN) -> dict[str, str]:
    user_id = list(TypeProfil).index(profile) + 1
    return {"Authorization": f"Bearer {create_access_token(subject=user_id)}"}


@pytest.fixture
def formation_repo() -> InMemoryFormationRepository:
    return InMemoryFormationRepository()


@pytest.fixture
async def formation_client(
    formation_repo: InMemoryFormationRepository,
) -> AsyncGenerator[AsyncClient, None]:
    user_repo = InMemoryUserRepository()
    for profile in TypeProfil:
        await user_repo.create(
            UserRegister(
                nom="Test",
                prenom="Formation",
                email=f"{profile.value}@example.com",
                type_profil=profile,
                mot_de_passe="FormationTest123!",  # noqa: S106
            ),
            password_hash="unused-in-token-tests",  # noqa: S106
        )
    application = create_app()
    application.dependency_overrides[get_formation_repository] = lambda: formation_repo
    application.dependency_overrides[get_user_repository] = lambda: user_repo
    try:
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as client:
            yield client
    finally:
        application.dependency_overrides.clear()


async def test_public_catalogue_and_filters(formation_client: AsyncClient) -> None:
    empty = await formation_client.get(BASE_URL)
    assert empty.status_code == 200
    assert empty.json()["data"] == []

    for categorie, titre in (
        ("formation", "Parcours professionnel"),
        ("competences_cles", "Communication et travail en équipe"),
        ("remise_a_niveau", "Initiation informatique"),
    ):
        created = await formation_client.post(
            BASE_URL,
            json={**FORMATION_PAYLOAD, "categorie": categorie, "titre": titre},
            headers=auth_headers(),
        )
        assert created.status_code == 201

    catalogue = (await formation_client.get(BASE_URL)).json()["data"]
    assert len(catalogue) == 3
    assert catalogue[0]["id_formation"] == 3
    assert catalogue[0]["prerequis"] == FORMATION_PAYLOAD["prerequis"]
    assert catalogue[0]["prise_en_charge_financiere"]

    filtered = await formation_client.get(BASE_URL, params={"categorie": "competences_cles"})
    assert [item["id_formation"] for item in filtered.json()["data"]] == [2]
    searched = await formation_client.get(BASE_URL, params={"search": "  ÉQUIPE  "})
    assert [item["id_formation"] for item in searched.json()["data"]] == [2]
    description_search = await formation_client.get(BASE_URL, params={"search": "navigateur"})
    assert len(description_search.json()["data"]) == 3
    combined = await formation_client.get(
        BASE_URL, params={"categorie": "formation", "search": "équipe"}
    )
    assert combined.json()["data"] == []
    assert len((await formation_client.get(BASE_URL, params={"search": "  "})).json()["data"]) == 3

    detail = await formation_client.get(f"{BASE_URL}/3")
    assert detail.status_code == 200
    assert detail.json()["data"] == catalogue[0]
    assert (await formation_client.get(f"{BASE_URL}/999")).status_code == 404
    assert (await formation_client.get(f"{BASE_URL}/0")).status_code == 422
    assert (
        await formation_client.get(BASE_URL, params={"categorie": "inconnu"})
    ).status_code == 422


async def test_admin_updates_and_deletes_a_formation(formation_client: AsyncClient) -> None:
    headers = auth_headers()
    created = await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)
    original = created.json()["data"]
    formation_url = f"{BASE_URL}/{original['id_formation']}"
    updated = await formation_client.patch(
        formation_url, json={"titre": "  Initiation au numérique  "}, headers=headers
    )
    assert updated.status_code == 200
    data = updated.json()["data"]
    assert data["titre"] == "Initiation au numérique"
    assert data["objectifs"] == original["objectifs"]
    assert data["created_at"] == original["created_at"]
    assert data["updated_at"] >= original["updated_at"]
    assert (await formation_client.get(formation_url)).json()["data"] == data

    assert (await formation_client.delete(formation_url, headers=headers)).status_code == 200
    assert (await formation_client.get(formation_url)).status_code == 404
    assert (await formation_client.delete(formation_url, headers=headers)).status_code == 404
    assert (
        await formation_client.patch(formation_url, json={"titre": "Absent"}, headers=headers)
    ).status_code == 404


@pytest.mark.parametrize(
    "profile", [TypeProfil.USAGER, TypeProfil.CHAUFFEUR, TypeProfil.PARTENAIRE]
)
async def test_non_admin_cannot_manage_catalogue_or_read_requests(
    formation_client: AsyncClient, profile: TypeProfil
) -> None:
    headers = auth_headers(profile)
    assert (
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)
    ).status_code == 403
    assert (
        await formation_client.patch(f"{BASE_URL}/1", json={"titre": "Interdit"}, headers=headers)
    ).status_code == 403
    assert (await formation_client.delete(f"{BASE_URL}/1", headers=headers)).status_code == 403
    response = await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)
    assert response.status_code == 403
    assert response.json()["success"] is False
    assert "data" not in response.json()


@pytest.mark.parametrize("authorization", [None, "Bearer invalid.jwt", "Basic abc"])
async def test_management_requires_authentication(
    formation_client: AsyncClient, authorization: str | None
) -> None:
    headers = {"Authorization": authorization} if authorization else {}
    assert (
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)
    ).status_code == 401
    assert (
        await formation_client.patch(f"{BASE_URL}/1", json={"titre": "Interdit"}, headers=headers)
    ).status_code == 401
    assert (await formation_client.delete(f"{BASE_URL}/1", headers=headers)).status_code == 401
    assert (
        await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)
    ).status_code == 401


async def test_public_preinscription_and_admin_consultation(formation_client: AsyncClient) -> None:
    headers = auth_headers()
    assert (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ] == []
    for _ in range(2):
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)

    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD
    )
    assert response.status_code == 201
    request_data = response.json()["data"]
    assert request_data["id_formation"] == 1
    assert request_data["nom"] == "Dupont"
    assert request_data["prenom"] == "Camille"
    assert request_data["email"] == "camille.dupont@example.com"
    assert request_data["telephone"] == "0600000000"
    assert request_data["message"] == PREINSCRIPTION_PAYLOAD["message"].strip()

    duplicate = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json={**PREINSCRIPTION_PAYLOAD, "email": "camille.dupont@example.com"},
    )
    assert duplicate.status_code == 409
    other = await formation_client.post(
        f"{BASE_URL}/2/preinscriptions",
        json={**PREINSCRIPTION_PAYLOAD, "telephone": "  ", "message": None},
    )
    assert other.status_code == 201
    assert other.json()["data"]["telephone"] is None
    assert other.json()["data"]["message"] is None
    all_requests = await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)
    assert len(all_requests.json()["data"]) == 2
    filtered = await formation_client.get(
        f"{BASE_URL}/preinscriptions", params={"formation_id": 1}, headers=headers
    )
    assert filtered.json()["data"] == [request_data]

    # Deletion must not silently destroy contact requests or leave dangling references.
    deletion = await formation_client.delete(f"{BASE_URL}/1", headers=headers)
    assert deletion.status_code == 409
    assert (await formation_client.get(f"{BASE_URL}/1")).status_code == 200
    assert (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ] == all_requests.json()["data"]

    assert (
        await formation_client.post(f"{BASE_URL}/999/preinscriptions", json=PREINSCRIPTION_PAYLOAD)
    ).status_code == 404
    assert (
        await formation_client.get(
            f"{BASE_URL}/preinscriptions", params={"formation_id": 999}, headers=headers
        )
    ).status_code == 404


@pytest.mark.parametrize("field", list(FORMATION_PAYLOAD))
@pytest.mark.parametrize("invalid_value", [None, "   "])
async def test_invalid_formation_fields_do_not_modify_catalogue(
    formation_client: AsyncClient, field: str, invalid_value: str | None
) -> None:
    headers = auth_headers()
    invalid = await formation_client.post(
        BASE_URL, json={**FORMATION_PAYLOAD, field: invalid_value}, headers=headers
    )
    assert invalid.status_code == 422
    assert (await formation_client.get(BASE_URL)).json()["data"] == []

    original = (
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)
    ).json()["data"]
    update = await formation_client.patch(
        f"{BASE_URL}/1", json={field: invalid_value}, headers=headers
    )
    assert update.status_code == 422
    assert (await formation_client.get(f"{BASE_URL}/1")).json()["data"] == original


@pytest.mark.parametrize("payload", [{}, {"id_formation": 999}, {"categorie": "inconnue"}])
async def test_invalid_patch_is_rejected(formation_client: AsyncClient, payload: dict) -> None:
    response = await formation_client.patch(f"{BASE_URL}/1", json=payload, headers=auth_headers())
    assert response.status_code == 422


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"nom": "  "},
        {"prenom": "  "},
        {"email": "invalide"},
        {"email": None},
        {"telephone": "0" * 21},
        {"message": "x" * 2001},
        {"id_formation": 999},
    ],
)
async def test_invalid_preinscription_is_not_saved(
    formation_client: AsyncClient, invalid_fields: dict
) -> None:
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json={**PREINSCRIPTION_PAYLOAD, **invalid_fields}
    )
    assert response.status_code == 422
    assert (
        await formation_client.get(f"{BASE_URL}/preinscriptions", headers=auth_headers())
    ).json()["data"] == []


async def test_repository_rejects_orphan_requests_and_keeps_ids_unique(
    formation_repo: InMemoryFormationRepository,
) -> None:
    preinscription = PreinscriptionCreate(**PREINSCRIPTION_PAYLOAD)
    with pytest.raises(NotFoundException):
        await formation_repo.create_preinscription(999, preinscription)
    first = await formation_repo.create(FormationCreate(**FORMATION_PAYLOAD))
    assert await formation_repo.delete(first.id_formation)
    second = await formation_repo.create(FormationCreate(**FORMATION_PAYLOAD))
    assert second.id_formation > first.id_formation
    assert await formation_repo.update(first.id_formation, FormationUpdate(titre="Absent")) is None


def test_repository_provider_uses_shared_prototype_storage() -> None:
    assert get_formation_repository() is get_formation_repository()
