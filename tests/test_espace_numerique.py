import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import create_access_token
from app.main import create_app
from app.repositories import memory_espace_numerique_repository as memory_module
from app.repositories.memory_espace_numerique_repository import (
    InMemoryEspaceNumeriqueRepository,
    get_espace_numerique_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.schemas.user import TypeProfil, UserRegister

BASE = "/api/v1/espace-numerique"
ADMIN_ID = 4
START = datetime.now(UTC).replace(microsecond=0) + timedelta(days=7)
EQUIPMENT = {
    "nom": "Poste informatique 1",
    "description": "Ordinateur équipé d'une suite bureautique et d'un navigateur.",
    "type_equipement": "poste_informatique",
    "localisation": "Espace numérique de Bobigny",
}
RESOURCE = {
    "titre": "Découvrir les outils bureautiques",
    "description": "Traiter un texte, utiliser un tableur et préparer son CV.",
    "categorie": "bureautique",
    "url": "https://example.com/outils",
    "contenu": "Présentation des outils et exercices pour la recherche d'emploi.",
}


def headers(user_id: int = ADMIN_ID) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(subject=user_id)}"}


def slot(equipement_id: int = 1, offset: int = 0) -> dict[str, Any]:
    debut = START + timedelta(hours=offset)
    return {
        "id_equipement": equipement_id,
        "debut": debut.isoformat(),
        "fin": (debut + timedelta(hours=1)).isoformat(),
        "motif": "Préparer ma recherche d'emploi",
    }


@pytest.fixture
def workspace_repo() -> InMemoryEspaceNumeriqueRepository:
    return InMemoryEspaceNumeriqueRepository()


@pytest.fixture
async def client(
    workspace_repo: InMemoryEspaceNumeriqueRepository,
) -> AsyncGenerator[AsyncClient, None]:
    users = InMemoryUserRepository()
    seeded_profiles = (
        TypeProfil.USAGER,
        TypeProfil.CHAUFFEUR,
        TypeProfil.PARTENAIRE,
        TypeProfil.ADMIN,
        TypeProfil.USAGER,
    )
    for user_id, profile in enumerate(seeded_profiles, start=1):
        # Seed privileged accounts directly; public registration rejects these roles.
        user_factory = (
            UserRegister.model_construct
            if profile in (TypeProfil.ADMIN, TypeProfil.MODERATEUR)
            else UserRegister
        )
        await users.create(
            user_factory(
                nom="Test",
                prenom="Numérique",
                email=f"workspace{user_id}@example.com",
                type_profil=profile,
                mot_de_passe="TestWorkspace123!",  # noqa: S106
                consentement_rgpd=True,
            ),
            password_hash="unused-in-token-tests",  # noqa: S106
        )
    application = create_app()
    application.dependency_overrides[get_espace_numerique_repository] = lambda: workspace_repo
    application.dependency_overrides[get_user_repository] = lambda: users
    try:
        async with AsyncClient(
            transport=ASGITransport(app=application), base_url="http://test"
        ) as session:
            yield session
    finally:
        application.dependency_overrides.clear()


async def equipment(client: AsyncClient, **overrides: Any) -> dict:
    response = await client.post(
        f"{BASE}/equipements", json={**EQUIPMENT, **overrides}, headers=headers()
    )
    assert response.status_code == 201
    return response.json()["data"]


async def reservation(client: AsyncClient, user_id: int = 1, **overrides: Any) -> dict:
    response = await client.post(
        f"{BASE}/reservations", json={**slot(), **overrides}, headers=headers(user_id)
    )
    assert response.status_code == 201
    return response.json()["data"]


async def test_equipment_catalogue_filters_and_admin_crud(client: AsyncClient) -> None:
    assert (await client.get(f"{BASE}/equipements")).json()["data"] == []
    for equipment_type in ("poste_informatique", "scanner", "imprimante", "salle_coworking"):
        await equipment(client, type_equipement=equipment_type, nom=equipment_type)
    assert len((await client.get(f"{BASE}/equipements")).json()["data"]) == 4
    filtered = await client.get(
        f"{BASE}/equipements", params={"type_equipement": "scanner", "search": "  BOBIGNY  "}
    )
    assert [item["id_equipement"] for item in filtered.json()["data"]] == [2]
    assert (await client.get(f"{BASE}/equipements", params={"search": "introuvable"})).json()[
        "data"
    ] == []
    original = (await client.get(f"{BASE}/equipements/1")).json()["data"]
    updated = await client.patch(
        f"{BASE}/equipements/1",
        json={"nom": "  Nouveau nom  ", "disponible": False},
        headers=headers(),
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["nom"] == "Nouveau nom"
    assert updated.json()["data"]["description"] == original["description"]
    assert updated.json()["data"]["created_at"] == original["created_at"]
    unavailable = await client.get(f"{BASE}/equipements", params={"disponible": False})
    assert [item["id_equipement"] for item in unavailable.json()["data"]] == [1]
    assert (
        len((await client.get(f"{BASE}/equipements", params={"disponible": True})).json()["data"])
        == 3
    )
    assert (await client.get(f"{BASE}/equipements/2/creneaux-reserves")).json()["data"] == []
    assert (await client.delete(f"{BASE}/equipements/1", headers=headers())).status_code == 200
    assert (await client.get(f"{BASE}/equipements/1")).status_code == 404
    assert (await client.delete(f"{BASE}/equipements/1", headers=headers())).status_code == 404
    assert (
        await client.patch(f"{BASE}/equipements/1", json={"nom": "Absent"}, headers=headers())
    ).status_code == 404
    assert (await client.get(f"{BASE}/equipements/1/creneaux-reserves")).status_code == 404


async def test_digital_resources_cover_tools_and_ai_with_public_search(client: AsyncClient) -> None:
    assert (await client.get(f"{BASE}/ressources")).json()["data"] == []
    for category in ("bureautique", "creatif", "ressource_numerique", "intelligence_artificielle"):
        created = await client.post(
            f"{BASE}/ressources",
            json={**RESOURCE, "categorie": category, "titre": category},
            headers=headers(),
        )
        assert created.status_code == 201
    filtered = await client.get(
        f"{BASE}/ressources",
        params={"categorie": "intelligence_artificielle", "search": "  EXERCICES  "},
    )
    assert [item["id_ressource"] for item in filtered.json()["data"]] == [4]
    assert (
        len((await client.get(f"{BASE}/ressources", params={"search": "CV"})).json()["data"]) == 4
    )
    assert (await client.get(f"{BASE}/ressources", params={"search": "absent"})).json()[
        "data"
    ] == []
    original = (await client.get(f"{BASE}/ressources/1")).json()["data"]
    assert original["url"] == RESOURCE["url"]
    updated = await client.patch(
        f"{BASE}/ressources/1",
        json={"titre": "  Nouveau titre  ", "url": None, "contenu": "   "},
        headers=headers(),
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["titre"] == "Nouveau titre"
    assert updated.json()["data"]["url"] is None
    assert updated.json()["data"]["contenu"] is None
    assert updated.json()["data"]["created_at"] == original["created_at"]
    assert (await client.delete(f"{BASE}/ressources/1", headers=headers())).status_code == 200
    assert (await client.get(f"{BASE}/ressources/1")).status_code == 404
    assert (await client.delete(f"{BASE}/ressources/1", headers=headers())).status_code == 404
    assert (
        await client.patch(f"{BASE}/ressources/1", json={"titre": "Absent"}, headers=headers())
    ).status_code == 404


@pytest.mark.parametrize("user_id", [1, 2, 3])
async def test_catalogue_management_and_reservation_decisions_are_admin_only(
    client: AsyncClient, user_id: int
) -> None:
    for method, path, data in (
        ("POST", "equipements", EQUIPMENT),
        ("PATCH", "equipements/1", {"nom": "Interdit"}),
        ("DELETE", "equipements/1", None),
        ("POST", "ressources", RESOURCE),
        ("PATCH", "ressources/1", {"titre": "Interdit"}),
        ("DELETE", "ressources/1", None),
        ("GET", "reservations", None),
        ("PATCH", "reservations/1", {"statut": "confirmee"}),
    ):
        response = await client.request(
            method, f"{BASE}/{path}", json=data, headers=headers(user_id)
        )
        assert response.status_code == 403
        assert response.json()["success"] is False


@pytest.mark.parametrize("authorization", [None, "Bearer invalid.jwt", "Basic abc"])
async def test_private_routes_require_a_valid_session(
    client: AsyncClient, authorization: str | None
) -> None:
    auth = {"Authorization": authorization} if authorization else {}
    for method, path, data in (
        ("POST", "equipements", EQUIPMENT),
        ("PATCH", "equipements/1", {"nom": "Interdit"}),
        ("DELETE", "equipements/1", None),
        ("POST", "ressources", RESOURCE),
        ("PATCH", "ressources/1", {"titre": "Interdit"}),
        ("DELETE", "ressources/1", None),
        ("GET", "reservations", None),
        ("GET", "reservations/mes", None),
        ("GET", "reservations/1", None),
        ("POST", "reservations", slot()),
        ("PATCH", "reservations/1", {"statut": "refusee"}),
        ("POST", "reservations/1/annulation", None),
    ):
        response = await client.request(method, f"{BASE}/{path}", json=data, headers=auth)
        assert response.status_code == 401


@pytest.mark.parametrize(
    "invalid",
    [
        {"nom": "  "},
        {"description": "  "},
        {"localisation": "  "},
        {"type_equipement": "voiture"},
        {"disponible": None},
        {"id_equipement": 99},
    ],
)
async def test_invalid_equipment_fields_do_not_change_catalogue(
    client: AsyncClient, invalid: dict
) -> None:
    response = await client.post(
        f"{BASE}/equipements", json={**EQUIPMENT, **invalid}, headers=headers()
    )
    assert response.status_code == 422
    original = await equipment(client)
    response = await client.patch(f"{BASE}/equipements/1", json=invalid, headers=headers())
    assert response.status_code == 422
    assert (await client.get(f"{BASE}/equipements/1")).json()["data"] == original


@pytest.mark.parametrize(
    "invalid",
    [
        {"titre": "  "},
        {"titre": None},
        {"description": "  "},
        {"categorie": "inconnue"},
        {"url": "javascript:alert(1)"},
        {"url": "file:///private"},
        {"contenu": "x" * 10001},
        {"id_ressource": 99},
    ],
)
async def test_invalid_resources_are_rejected(client: AsyncClient, invalid: dict) -> None:
    response = await client.post(
        f"{BASE}/ressources", json={**RESOURCE, **invalid}, headers=headers()
    )
    assert response.status_code == 422
    original = (await client.post(f"{BASE}/ressources", json=RESOURCE, headers=headers())).json()[
        "data"
    ]
    response = await client.patch(f"{BASE}/ressources/1", json=invalid, headers=headers())
    assert response.status_code == 422
    assert (await client.get(f"{BASE}/ressources/1")).json()["data"] == original


async def test_empty_patches_and_invalid_identifiers_and_filters(client: AsyncClient) -> None:
    for path in ("equipements/1", "ressources/1"):
        assert (await client.patch(f"{BASE}/{path}", json={}, headers=headers())).status_code == 422
    for path in ("equipements/0", "ressources/0", "reservations/0"):
        assert (await client.get(f"{BASE}/{path}", headers=headers())).status_code == 422
    for path in (
        "equipements?type_equipement=inconnu",
        "ressources?categorie=inconnue",
        "reservations?statut=inconnu",
    ):
        assert (await client.get(f"{BASE}/{path}", headers=headers())).status_code == 422


async def test_account_linked_request_and_private_access(client: AsyncClient) -> None:
    await equipment(client)
    original = await reservation(client)
    assert original["id_utilisateur"] == 1
    assert original["statut"] == "en_attente"
    assert original["message_admin"] is None
    assert original["debut"] == START.isoformat().replace("+00:00", "Z")
    mine = await client.get(f"{BASE}/reservations/mes", params={"user_id": 5}, headers=headers(1))
    assert mine.status_code == 200
    assert mine.json()["data"] == [original]
    assert (await client.get(f"{BASE}/reservations/mes", headers=headers(5))).json()["data"] == []
    assert (await client.get(f"{BASE}/reservations/1", headers=headers(1))).json()[
        "data"
    ] == original
    assert (await client.get(f"{BASE}/reservations/1", headers=headers())).json()[
        "data"
    ] == original
    assert (await client.get(f"{BASE}/reservations/1", headers=headers(5))).status_code == 403
    assert (
        await client.post(f"{BASE}/reservations/1/annulation", headers=headers(5))
    ).status_code == 403
    assert (await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"] == []
    duplicate = await client.post(
        f"{BASE}/reservations", json={**slot(), "motif": "Autre motif"}, headers=headers(1)
    )
    assert duplicate.status_code == 409
    assert (await client.get(f"{BASE}/reservations", headers=headers())).json()["data"] == [
        original
    ]


async def test_confirmation_occupies_slot_and_exposes_only_anonymous_dates(
    client: AsyncClient,
) -> None:
    await equipment(client)
    await reservation(client)
    response = await client.patch(
        f"{BASE}/reservations/1",
        json={"statut": "confirmee", "message_admin": "  Accueil à 9 h  "},
        headers=headers(),
    )
    assert response.status_code == 200
    confirmed = response.json()["data"]
    assert confirmed["statut"] == "confirmee"
    assert confirmed["message_admin"] == "Accueil à 9 h"
    calendar = await client.get(f"{BASE}/equipements/1/creneaux-reserves")
    assert calendar.status_code == 200
    assert calendar.json()["data"] == [{"debut": confirmed["debut"], "fin": confirmed["fin"]}]
    assert "id_utilisateur" not in calendar.text
    assert "motif" not in calendar.text
    assert "Accueil" not in calendar.text
    overlap = await client.post(f"{BASE}/reservations", json=slot(), headers=headers(5))
    assert overlap.status_code == 409
    # A reservation starting exactly when the previous one ends is allowed.
    adjacent = await reservation(client, user_id=5, **slot(offset=1))
    assert (
        await client.patch(
            f"{BASE}/reservations/{adjacent['id_reservation']}",
            json={"statut": "confirmee"},
            headers=headers(),
        )
    ).status_code == 200
    assert len((await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"]) == 2
    filtered = await client.get(
        f"{BASE}/reservations",
        params={"equipement_id": 1, "statut": "confirmee"},
        headers=headers(),
    )
    assert len(filtered.json()["data"]) == 2
    assert (
        await client.get(f"{BASE}/reservations", params={"equipement_id": 999}, headers=headers())
    ).json()["data"] == []
    assert (
        await client.get(f"{BASE}/reservations", params={"statut": "en_attente"}, headers=headers())
    ).json()["data"] == []


async def test_only_one_of_two_competing_requests_can_be_confirmed(client: AsyncClient) -> None:
    await equipment(client)
    requests = await asyncio.gather(reservation(client, user_id=1), reservation(client, user_id=5))
    decisions = await asyncio.gather(
        *(
            client.patch(
                f"{BASE}/reservations/{item['id_reservation']}",
                json={"statut": "confirmee"},
                headers=headers(),
            )
            for item in requests
        )
    )
    assert sorted(response.status_code for response in decisions) == [200, 409]
    stored = (await client.get(f"{BASE}/reservations", headers=headers())).json()["data"]
    assert sorted(item["statut"] for item in stored) == ["confirmee", "en_attente"]
    assert len((await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"]) == 1


@pytest.mark.parametrize("confirmed", [False, True])
async def test_owner_cancellation_keeps_history_and_releases_the_slot(
    client: AsyncClient, confirmed: bool
) -> None:
    await equipment(client)
    original = await reservation(client)
    if confirmed:
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    response = await client.post(f"{BASE}/reservations/1/annulation", headers=headers(1))
    assert response.status_code == 200
    cancelled = response.json()["data"]
    assert cancelled["statut"] == "annulee"
    assert cancelled["created_at"] == original["created_at"]
    assert (await client.post(f"{BASE}/reservations/1/annulation", headers=headers(1))).json()[
        "data"
    ] == cancelled
    assert (await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"] == []
    assert (await client.get(f"{BASE}/reservations/mes", headers=headers(1))).json()["data"] == [
        cancelled
    ]
    fresh = await reservation(client)
    assert fresh["id_reservation"] > original["id_reservation"]
    assert (
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    ).status_code == 409
    assert len((await client.get(f"{BASE}/reservations", headers=headers())).json()["data"]) == 2


async def test_refusal_and_admin_cancellation(client: AsyncClient) -> None:
    await equipment(client)
    await reservation(client)
    refused = await client.patch(
        f"{BASE}/reservations/1",
        json={"statut": "refusee", "message_admin": "  "},
        headers=headers(),
    )
    assert refused.status_code == 200
    assert refused.json()["data"]["message_admin"] is None
    assert (
        await client.post(f"{BASE}/reservations/1/annulation", headers=headers(1))
    ).status_code == 409
    assert (
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    ).status_code == 409
    fresh = await reservation(client)
    response = await client.post(
        f"{BASE}/reservations/{fresh['id_reservation']}/annulation", headers=headers()
    )
    assert response.status_code == 200
    assert response.json()["data"]["statut"] == "annulee"


@pytest.mark.parametrize("equipment_type", ["scanner", "imprimante"])
async def test_only_workstations_and_rooms_are_reservable(
    client: AsyncClient, equipment_type: str
) -> None:
    await equipment(client, type_equipement=equipment_type)
    response = await client.post(f"{BASE}/reservations", json=slot(), headers=headers(1))
    assert response.status_code == 409
    assert (await client.get(f"{BASE}/reservations/mes", headers=headers(1))).json()["data"] == []


async def test_coworking_room_can_be_reserved(client: AsyncClient) -> None:
    await equipment(client, type_equipement="salle_coworking")
    await reservation(client)
    assert (
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    ).status_code == 200


async def test_equipment_availability_and_history_are_checked_before_mutation(
    client: AsyncClient,
) -> None:
    await equipment(client, disponible=False)
    assert (
        await client.post(f"{BASE}/reservations", json=slot(), headers=headers(1))
    ).status_code == 409
    await client.patch(f"{BASE}/equipements/1", json={"disponible": True}, headers=headers())
    await reservation(client)
    assert (await client.delete(f"{BASE}/equipements/1", headers=headers())).status_code == 409
    assert (
        await client.patch(
            f"{BASE}/equipements/1", json={"type_equipement": "scanner"}, headers=headers()
        )
    ).status_code == 409
    await client.patch(f"{BASE}/equipements/1", json={"disponible": False}, headers=headers())
    assert (
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    ).status_code == 409
    await client.patch(f"{BASE}/equipements/1", json={"disponible": True}, headers=headers())
    await client.patch(f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers())
    assert (
        await client.patch(f"{BASE}/equipements/1", json={"disponible": False}, headers=headers())
    ).status_code == 409
    await client.post(f"{BASE}/reservations/1/annulation", headers=headers())
    assert (
        await client.patch(f"{BASE}/equipements/1", json={"disponible": False}, headers=headers())
    ).status_code == 200
    assert (await client.delete(f"{BASE}/equipements/1", headers=headers())).status_code == 409


@pytest.mark.parametrize(
    "invalid",
    [
        {"debut": (START - timedelta(days=8)).isoformat()},
        {"fin": START.isoformat()},
        {"fin": (START - timedelta(hours=1)).isoformat()},
        {"debut": START.replace(tzinfo=None).isoformat()},
        {"fin": (START + timedelta(hours=1)).replace(tzinfo=None).isoformat()},
        {"id_equipement": 0},
        {"id_utilisateur": 5},
        {"statut": "confirmee"},
        {"motif": "x" * 2001},
    ],
)
async def test_invalid_reservation_input_is_not_stored(client: AsyncClient, invalid: dict) -> None:
    await equipment(client)
    response = await client.post(
        f"{BASE}/reservations", json={**slot(), **invalid}, headers=headers(1)
    )
    assert response.status_code == 422
    assert (await client.get(f"{BASE}/reservations", headers=headers())).json()["data"] == []


@pytest.mark.parametrize(
    "invalid",
    [
        {},
        {"statut": "annulee"},
        {"statut": "en_attente"},
        {"statut": None},
        {"statut": "confirmee", "id_utilisateur": 5},
        {"statut": "confirmee", "debut": START.isoformat()},
        {"statut": "refusee", "message_admin": "x" * 2001},
    ],
)
async def test_invalid_decisions_do_not_change_reservation(
    client: AsyncClient, invalid: dict
) -> None:
    await equipment(client)
    original = await reservation(client)
    response = await client.patch(f"{BASE}/reservations/1", json=invalid, headers=headers())
    assert response.status_code == 422
    assert (await client.get(f"{BASE}/reservations/1", headers=headers(1))).json()[
        "data"
    ] == original


async def test_intervals_with_different_offsets_refer_to_the_same_slot(client: AsyncClient) -> None:
    await equipment(client)
    await reservation(client)
    local_start = START.astimezone(timezone(timedelta(hours=1)))
    response = await client.post(
        f"{BASE}/reservations",
        json={
            **slot(),
            "debut": local_start.isoformat(),
            "fin": (local_start + timedelta(hours=1)).isoformat(),
        },
        headers=headers(1),
    )
    assert response.status_code == 409


async def test_missing_reservations_and_equipment_return_404(client: AsyncClient) -> None:
    assert (
        await client.post(f"{BASE}/reservations", json=slot(), headers=headers(1))
    ).status_code == 404
    assert (await client.get(f"{BASE}/reservations/999", headers=headers(1))).status_code == 404
    assert (
        await client.patch(
            f"{BASE}/reservations/999", json={"statut": "refusee"}, headers=headers()
        )
    ).status_code == 404
    assert (
        await client.post(f"{BASE}/reservations/999/annulation", headers=headers(1))
    ).status_code == 404


async def test_expired_pending_requests_remain_readable_but_cannot_be_confirmed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await equipment(client)
    original = await reservation(client)

    class LaterDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return (START + timedelta(days=1)).astimezone(tz or UTC)

    monkeypatch.setattr(memory_module, "datetime", LaterDateTime)
    assert (await client.get(f"{BASE}/reservations/1", headers=headers(1))).json()[
        "data"
    ] == original
    assert (
        await client.patch(
            f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers()
        )
    ).status_code == 409
    assert (
        await client.patch(f"{BASE}/reservations/1", json={"statut": "refusee"}, headers=headers())
    ).status_code == 200


async def test_past_confirmed_slots_do_not_appear_in_public_calendar(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await equipment(client)
    await reservation(client)
    await client.patch(f"{BASE}/reservations/1", json={"statut": "confirmee"}, headers=headers())
    assert len((await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"]) == 1

    class LaterDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return (START + timedelta(days=1)).astimezone(tz or UTC)

    monkeypatch.setattr("app.services.espace_numerique_service.datetime", LaterDateTime)
    assert (await client.get(f"{BASE}/equipements/1/creneaux-reserves")).json()["data"] == []


def test_prototype_provider_reuses_process_local_storage() -> None:
    assert get_espace_numerique_repository() is get_espace_numerique_repository()
