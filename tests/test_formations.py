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
SEEDED_PROFILES = (
    TypeProfil.USAGER,
    TypeProfil.CHAUFFEUR,
    TypeProfil.PARTENAIRE,
    TypeProfil.ADMIN,
    TypeProfil.USAGER,
)


def auth_headers(
    profile: TypeProfil = TypeProfil.ADMIN, *, user_id: int | None = None
) -> dict[str, str]:
    account_id = user_id if user_id is not None else SEEDED_PROFILES.index(profile) + 1
    return {"Authorization": f"Bearer {create_access_token(subject=account_id)}"}


@pytest.fixture
def formation_repo() -> InMemoryFormationRepository:
    return InMemoryFormationRepository()


@pytest.fixture
async def formation_client(
    formation_repo: InMemoryFormationRepository,
) -> AsyncGenerator[AsyncClient, None]:
    user_repo = InMemoryUserRepository()
    for user_id, profile in enumerate(SEEDED_PROFILES, start=1):
        # Seed privileged accounts directly; public registration rejects these roles.
        user_factory = (
            UserRegister.model_construct
            if profile in (TypeProfil.ADMIN, TypeProfil.MODERATEUR)
            else UserRegister
        )
        await user_repo.create(
            user_factory(
                nom="Test",
                prenom="Formation",
                email=f"{profile.value}{user_id}@example.com",
                type_profil=profile,
                mot_de_passe="FormationTest123!",  # noqa: S106
                consentement_rgpd=True,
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
    assert (
        await formation_client.patch(
            f"{BASE_URL}/preinscriptions/1", json={"statut": "refusee"}, headers=headers
        )
    ).status_code == 403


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
    assert (
        await formation_client.post(
            f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=headers
        )
    ).status_code == 401
    assert (
        await formation_client.patch(
            f"{BASE_URL}/preinscriptions/1", json={"statut": "en_cours"}, headers=headers
        )
    ).status_code == 401
    for method in ("GET", "DELETE"):
        assert (
            await formation_client.request(
                method, f"{BASE_URL}/1/ma-preinscription", headers=headers
            )
        ).status_code == 401


async def test_authenticated_preinscription_and_admin_consultation(
    formation_client: AsyncClient,
) -> None:
    headers = auth_headers()
    user_headers = auth_headers(TypeProfil.USAGER)
    assert (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ] == []
    for _ in range(2):
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)

    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=user_headers
    )
    assert response.status_code == 201
    request_data = response.json()["data"]
    assert request_data["id_formation"] == 1
    assert request_data["nom"] == "Dupont"
    assert request_data["prenom"] == "Camille"
    assert request_data["email"] == "camille.dupont@example.com"
    assert request_data["telephone"] == "0600000000"
    assert request_data["message"] == PREINSCRIPTION_PAYLOAD["message"].strip()
    assert request_data["id_utilisateur"] == 1
    assert request_data["statut"] == "nouvelle"
    assert request_data["updated_at"] == request_data["created_at"]
    assert "note_interne" not in request_data

    duplicate = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json={
            "nom": "Autre",
            "prenom": "Personne",
            "email": "autre.personne@example.com",
            "telephone": "0700000000",
            "message": "Toutes les coordonnées ont changé.",
        },
        headers=user_headers,
    )
    assert duplicate.status_code == 409
    other = await formation_client.post(
        f"{BASE_URL}/2/preinscriptions",
        json={**PREINSCRIPTION_PAYLOAD, "telephone": "  ", "message": None},
        headers=user_headers,
    )
    assert other.status_code == 201
    assert other.json()["data"]["telephone"] is None
    assert other.json()["data"]["message"] is None
    all_requests = await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)
    assert len(all_requests.json()["data"]) == 2
    filtered = await formation_client.get(
        f"{BASE_URL}/preinscriptions", params={"formation_id": 1}, headers=headers
    )
    assert filtered.json()["data"] == [{**request_data, "note_interne": None}]

    # Deletion must not silently destroy contact requests or leave dangling references.
    deletion = await formation_client.delete(f"{BASE_URL}/1", headers=headers)
    assert deletion.status_code == 409
    assert (await formation_client.get(f"{BASE_URL}/1")).status_code == 200
    assert (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ] == all_requests.json()["data"]

    assert (
        await formation_client.post(
            f"{BASE_URL}/999/preinscriptions",
            json=PREINSCRIPTION_PAYLOAD,
            headers=user_headers,
        )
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
        {"id_utilisateur": 5},
        {"statut": "traitee"},
        {"note_interne": "Tentative de note"},
    ],
)
async def test_invalid_preinscription_is_not_saved(
    formation_client: AsyncClient, invalid_fields: dict
) -> None:
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json={**PREINSCRIPTION_PAYLOAD, **invalid_fields},
        headers=auth_headers(TypeProfil.USAGER),
    )
    assert response.status_code == 422
    assert (
        await formation_client.get(f"{BASE_URL}/preinscriptions", headers=auth_headers())
    ).json()["data"] == []


async def test_different_accounts_can_use_the_same_contact_email(
    formation_client: AsyncClient,
) -> None:
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    for user_id in (1, 5):
        response = await formation_client.post(
            f"{BASE_URL}/1/preinscriptions",
            json=PREINSCRIPTION_PAYLOAD,
            headers=auth_headers(user_id=user_id),
        )
        assert response.status_code == 201
        assert response.json()["data"]["id_utilisateur"] == user_id
    requests = (
        await formation_client.get(f"{BASE_URL}/preinscriptions", headers=auth_headers())
    ).json()["data"]
    assert len(requests) == 2
    assert {item["id_utilisateur"] for item in requests} == {1, 5}


async def test_admin_follows_up_requests_and_can_clear_internal_notes(
    formation_client: AsyncClient,
) -> None:
    admin_headers = auth_headers()
    user_headers = auth_headers(TypeProfil.USAGER)
    for _ in range(2):
        await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=admin_headers)
    original = (
        await formation_client.post(
            f"{BASE_URL}/1/preinscriptions",
            json=PREINSCRIPTION_PAYLOAD,
            headers=user_headers,
        )
    ).json()["data"]
    request_url = f"{BASE_URL}/preinscriptions/{original['id_preinscription']}"
    updated = await formation_client.patch(
        request_url,
        json={"statut": "en_cours", "note_interne": "  Personne contactée, rendez-vous prévu.  "},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    data = updated.json()["data"]
    assert data["statut"] == "en_cours"
    assert data["note_interne"] == "Personne contactée, rendez-vous prévu."
    assert data["updated_at"] >= original["updated_at"]
    for field in (
        "id_preinscription",
        "id_formation",
        "id_utilisateur",
        "nom",
        "email",
        "created_at",
    ):
        assert data[field] == original[field]
    response = await formation_client.get(f"{BASE_URL}/preinscriptions", headers=admin_headers)
    assert response.json()["data"] == [data]
    for params, expected in (
        ({"statut": "nouvelle"}, []),
        ({"statut": "en_cours"}, [data]),
        ({"statut": "en_cours", "formation_id": 1}, [data]),
        ({"statut": "en_cours", "formation_id": 2}, []),
    ):
        response = await formation_client.get(
            f"{BASE_URL}/preinscriptions", params=params, headers=admin_headers
        )
        assert response.status_code == 200
        assert response.json()["data"] == expected

    # Updating the note alone must preserve the status, and null explicitly clears the note.
    for note, expected in (("  À rappeler  ", "À rappeler"), (None, None), ("   ", None)):
        response = await formation_client.patch(
            request_url, json={"note_interne": note}, headers=admin_headers
        )
        assert response.status_code == 200
        assert response.json()["data"]["statut"] == "en_cours"
        assert response.json()["data"]["note_interne"] == expected
    await formation_client.patch(
        request_url, json={"note_interne": "Suivi interne terminé"}, headers=admin_headers
    )
    completed = await formation_client.patch(
        request_url, json={"statut": "traitee"}, headers=admin_headers
    )
    assert completed.status_code == 200
    assert completed.json()["data"]["statut"] == "traitee"
    assert completed.json()["data"]["note_interne"] == "Suivi interne terminé"

    # Processing a request must not allow the same account to resubmit it.
    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json={**PREINSCRIPTION_PAYLOAD, "email": "encore.autre@example.com"},
        headers=user_headers,
    )
    assert response.status_code == 409
    for profile in (TypeProfil.USAGER, TypeProfil.CHAUFFEUR, TypeProfil.PARTENAIRE):
        response = await formation_client.patch(
            request_url,
            json={"statut": "nouvelle", "note_interne": "Remplacée"},
            headers=auth_headers(profile),
        )
        assert response.status_code == 403
        assert "note_interne" not in response.json()
    assert (
        await formation_client.get(f"{BASE_URL}/preinscriptions", headers=admin_headers)
    ).json()["data"] == [completed.json()["data"]]

    # A different account submitting its own request must receive no internal notes.
    response = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json=PREINSCRIPTION_PAYLOAD,
        headers=auth_headers(user_id=5),
    )
    assert response.status_code == 201
    assert "note_interne" not in response.json()["data"]
    assert "Suivi interne terminé" not in response.text
    assert "note_interne" not in (await formation_client.get(BASE_URL)).text


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"statut": None},
        {"statut": "admis"},
        {"statut": "retiree"},
        {"note_interne": "x" * 2001},
        {"id_utilisateur": 5},
        {"id_formation": 2},
        {"email": "modifie@example.com"},
        {"nom": "Autre nom"},
    ],
)
async def test_invalid_follow_up_does_not_change_request(
    formation_client: AsyncClient, payload: dict
) -> None:
    headers = auth_headers()
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=headers)
    await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json=PREINSCRIPTION_PAYLOAD,
        headers=auth_headers(TypeProfil.USAGER),
    )
    original = (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ]
    response = await formation_client.patch(
        f"{BASE_URL}/preinscriptions/1", json=payload, headers=headers
    )
    assert response.status_code == 422
    assert (await formation_client.get(f"{BASE_URL}/preinscriptions", headers=headers)).json()[
        "data"
    ] == original


async def test_admin_follow_up_rejects_missing_requests_and_invalid_filters(
    formation_client: AsyncClient,
) -> None:
    headers = auth_headers()
    response = await formation_client.patch(
        f"{BASE_URL}/preinscriptions/999", json={"statut": "en_cours"}, headers=headers
    )
    assert response.status_code == 404
    assert response.json()["success"] is False
    assert (
        await formation_client.patch(
            f"{BASE_URL}/preinscriptions/0", json={"statut": "en_cours"}, headers=headers
        )
    ).status_code == 422
    assert (
        await formation_client.get(
            f"{BASE_URL}/preinscriptions", params={"statut": "inconnu"}, headers=headers
        )
    ).status_code == 422


async def test_formation_request_is_scoped_to_the_connected_account(
    formation_client: AsyncClient,
) -> None:
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    empty = await formation_client.get(
        f"{BASE_URL}/1/ma-preinscription", headers=auth_headers(TypeProfil.USAGER)
    )
    assert empty.status_code == 200
    assert empty.json()["data"] is None
    for user_id in (1, 5):
        created = await formation_client.post(
            f"{BASE_URL}/1/preinscriptions",
            json=PREINSCRIPTION_PAYLOAD,
            headers=auth_headers(user_id=user_id),
        )
        assert created.status_code == 201
    await formation_client.patch(
        f"{BASE_URL}/preinscriptions/1",
        json={"note_interne": "Ne doit pas être exposé au demandeur"},
        headers=auth_headers(),
    )
    for user_id, request_id in ((1, 1), (5, 2)):
        response = await formation_client.get(
            f"{BASE_URL}/1/ma-preinscription",
            params={"id_utilisateur": 5, "user_id": 5},
            headers=auth_headers(user_id=user_id),
        )
        assert response.status_code == 200
        assert response.json()["data"]["id_preinscription"] == request_id
        assert response.json()["data"]["id_utilisateur"] == user_id
        assert "note_interne" not in response.text
        assert "Ne doit pas" not in response.text
    assert (
        await formation_client.get(f"{BASE_URL}/1/ma-preinscription", headers=auth_headers())
    ).json()["data"] is None


@pytest.mark.parametrize("initial_status", ["nouvelle", "en_cours"])
async def test_owner_can_withdraw_and_resubmit_without_erasing_history(
    formation_client: AsyncClient, initial_status: str
) -> None:
    headers = auth_headers(TypeProfil.USAGER)
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    original = (
        await formation_client.post(
            f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=headers
        )
    ).json()["data"]
    await formation_client.patch(
        f"{BASE_URL}/preinscriptions/1",
        json={"statut": initial_status, "note_interne": "Note à conserver"},
        headers=auth_headers(),
    )
    response = await formation_client.delete(f"{BASE_URL}/1/ma-preinscription", headers=headers)
    assert response.status_code == 200
    withdrawn = response.json()["data"]
    assert withdrawn["statut"] == "retiree"
    assert withdrawn["id_preinscription"] == original["id_preinscription"]
    assert withdrawn["created_at"] == original["created_at"]
    assert withdrawn["updated_at"] >= original["updated_at"]
    assert "note_interne" not in withdrawn
    assert (await formation_client.get(f"{BASE_URL}/1/ma-preinscription", headers=headers)).json()[
        "data"
    ] == withdrawn
    assert (
        await formation_client.delete(f"{BASE_URL}/1/ma-preinscription", headers=headers)
    ).json()["data"] == withdrawn
    history = await formation_client.get(
        f"{BASE_URL}/preinscriptions", params={"statut": "retiree"}, headers=auth_headers()
    )
    assert history.json()["data"] == [{**withdrawn, "note_interne": "Note à conserver"}]

    new_request = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=headers
    )
    assert new_request.status_code == 201
    assert new_request.json()["data"]["id_preinscription"] > withdrawn["id_preinscription"]
    assert new_request.json()["data"]["statut"] == "nouvelle"
    assert (await formation_client.get(f"{BASE_URL}/1/ma-preinscription", headers=headers)).json()[
        "data"
    ] == new_request.json()["data"]
    assert (
        await formation_client.post(
            f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=headers
        )
    ).status_code == 409
    # An administrator must not reactivate the archived request alongside the new one.
    assert (
        await formation_client.patch(
            f"{BASE_URL}/preinscriptions/1", json={"statut": "en_cours"}, headers=auth_headers()
        )
    ).status_code == 409
    assert (
        await formation_client.patch(
            f"{BASE_URL}/preinscriptions/1",
            json={"note_interne": "Historique"},
            headers=auth_headers(),
        )
    ).status_code == 200
    assert (
        len(
            (
                await formation_client.get(f"{BASE_URL}/preinscriptions", headers=auth_headers())
            ).json()["data"]
        )
        == 2
    )


async def test_admin_can_refuse_without_note_and_filter_refused_requests(
    formation_client: AsyncClient,
) -> None:
    user_headers = auth_headers(TypeProfil.USAGER)
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=user_headers
    )
    response = await formation_client.patch(
        f"{BASE_URL}/preinscriptions/1", json={"statut": "refusee"}, headers=auth_headers()
    )
    assert response.status_code == 200
    refused = response.json()["data"]
    assert refused["statut"] == "refusee"
    assert refused["note_interne"] is None
    filtered = await formation_client.get(
        f"{BASE_URL}/preinscriptions", params={"statut": "refusee"}, headers=auth_headers()
    )
    assert filtered.json()["data"] == [refused]
    mine = await formation_client.get(f"{BASE_URL}/1/ma-preinscription", headers=user_headers)
    assert mine.json()["data"]["statut"] == "refusee"
    assert "note_interne" not in mine.json()["data"]
    assert (
        await formation_client.post(
            f"{BASE_URL}/1/preinscriptions",
            json={**PREINSCRIPTION_PAYLOAD, "email": "autre@example.com"},
            headers=user_headers,
        )
    ).status_code == 409


@pytest.mark.parametrize("statut", ["traitee", "refusee"])
async def test_completed_requests_cannot_be_withdrawn_to_bypass_a_decision(
    formation_client: AsyncClient, statut: str
) -> None:
    headers = auth_headers(TypeProfil.USAGER)
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    await formation_client.post(
        f"{BASE_URL}/1/preinscriptions", json=PREINSCRIPTION_PAYLOAD, headers=headers
    )
    updated = await formation_client.patch(
        f"{BASE_URL}/preinscriptions/1", json={"statut": statut}, headers=auth_headers()
    )
    assert updated.status_code == 200
    response = await formation_client.delete(f"{BASE_URL}/1/ma-preinscription", headers=headers)
    assert response.status_code == 409
    assert (await formation_client.get(f"{BASE_URL}/1/ma-preinscription", headers=headers)).json()[
        "data"
    ]["statut"] == statut


@pytest.mark.parametrize("other_user_id", [4, 5])
async def test_cannot_withdraw_someone_elses_request_or_a_missing_formation(
    formation_client: AsyncClient, other_user_id: int
) -> None:
    await formation_client.post(BASE_URL, json=FORMATION_PAYLOAD, headers=auth_headers())
    created = await formation_client.post(
        f"{BASE_URL}/1/preinscriptions",
        json=PREINSCRIPTION_PAYLOAD,
        headers=auth_headers(TypeProfil.USAGER),
    )
    headers = auth_headers(user_id=other_user_id)
    response = await formation_client.delete(
        f"{BASE_URL}/1/ma-preinscription", params={"id_utilisateur": 1}, headers=headers
    )
    assert response.status_code == 404
    own = await formation_client.get(
        f"{BASE_URL}/1/ma-preinscription", headers=auth_headers(TypeProfil.USAGER)
    )
    assert own.json()["data"] == created.json()["data"]
    for method in ("GET", "DELETE"):
        assert (
            await formation_client.request(
                method, f"{BASE_URL}/999/ma-preinscription", headers=headers
            )
        ).status_code == 404
        assert (
            await formation_client.request(
                method, f"{BASE_URL}/0/ma-preinscription", headers=headers
            )
        ).status_code == 422


async def test_repository_rejects_orphan_requests_and_keeps_ids_unique(
    formation_repo: InMemoryFormationRepository,
) -> None:
    preinscription = PreinscriptionCreate(**PREINSCRIPTION_PAYLOAD)
    with pytest.raises(NotFoundException):
        await formation_repo.create_preinscription(999, preinscription, user_id=1)
    first = await formation_repo.create(FormationCreate(**FORMATION_PAYLOAD))
    assert await formation_repo.delete(first.id_formation)
    second = await formation_repo.create(FormationCreate(**FORMATION_PAYLOAD))
    assert second.id_formation > first.id_formation
    assert await formation_repo.update(first.id_formation, FormationUpdate(titre="Absent")) is None


def test_repository_provider_uses_shared_prototype_storage() -> None:
    assert get_formation_repository() is get_formation_repository()
