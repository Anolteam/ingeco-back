from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.api.deps import (
    get_demarche_repository,
    get_mobilite_catalog_repository,
    get_offer_repository,
    get_role_request_repository,
    get_routing_gateway,
    get_user_repository,
)
from app.core.security import hash_password
from app.repositories.memory_demarche_repository import InMemoryDemarcheRepository
from app.repositories.memory_mobilite_catalog_repository import InMemoryMobiliteCatalogRepository
from app.repositories.memory_offer_repository import InMemoryOfferRepository
from app.repositories.memory_user_repository import InMemoryUserRepository
from app.repositories.role_request_repository import InMemoryRoleRequestRepository
from app.repositories.routing_gateway import DeterministicRoutingFallback
from app.schemas.user import TypeProfil, UserRegister
from app.services.ride_tracking_hub import LiveDriverPosition, RideTrackingHub
from tests.helpers import SAMPLE_PASSWORD, login_and_get_data, overridden_client


async def _seed_and_login(
    client: AsyncClient,
    user_repo: InMemoryUserRepository,
    email: str,
    role: TypeProfil,
    *,
    prenom: str = "Claire",
    nom: str = "Dupont",
) -> tuple[str, dict]:
    reg = UserRegister.model_construct(
        nom=nom,
        prenom=prenom,
        email=email.strip().lower(),
        type_profil=role,
        mot_de_passe=SAMPLE_PASSWORD,
        consentement_rgpd=True,
    )
    await user_repo.create(reg, hash_password(SAMPLE_PASSWORD))
    data = await login_and_get_data(client, email)
    return str(data["access_token"]), data["user"]


@pytest.mark.asyncio
async def test_usager_poi_proposal_optional_desc_and_moderation() -> None:
    user_repo = InMemoryUserRepository()
    catalog_repo = InMemoryMobiliteCatalogRepository()
    demarche_repo = InMemoryDemarcheRepository()

    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_mobilite_catalog_repository: lambda: catalog_repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: DeterministicRoutingFallback,
        }
    ) as client:
        usager_token, _ = await _seed_and_login(
            client, user_repo, "usager.poi@ingeco.fr", TypeProfil.USAGER
        )
        mod_token, _ = await _seed_and_login(
            client, user_repo, "mod.poi@ingeco.fr", TypeProfil.MODERATEUR
        )

        # Public listing baseline count
        initial_public = (await client.get("/api/v1/mobilite/points")).json()["data"]

        # Usager proposes a POI without description (description optional)
        prop_resp = await client.post(
            "/api/v1/mobilite/points/propositions",
            headers={"Authorization": f"Bearer {usager_token}"},
            json={
                "nom": "Abri vélo Place Jean Jaurès",
                "categorie": "velo_partage",
                "adresse": "Place Jean Jaurès",
                "commune": "Bobigny",
                "code_postal": "93000",
                "accessible_pmr": True,
            },
        )
        assert prop_resp.status_code == 201
        proposed = prop_resp.json()["data"]
        assert proposed["description"] == ""
        assert proposed["statut_validation"] == "en_attente"

        # Hidden from public catalog before moderator approval
        before_mod = (await client.get("/api/v1/mobilite/points")).json()["data"]
        assert len(before_mod) == len(initial_public)

        # Visible in user's own proposals
        mine_resp = await client.get(
            "/api/v1/mobilite/points/mes-propositions",
            headers={"Authorization": f"Bearer {usager_token}"},
        )
        assert mine_resp.status_code == 200
        assert any(p["id_point"] == proposed["id_point"] for p in mine_resp.json()["data"])

        # Usager cannot access moderation endpoints
        assert (
            await client.get(
                "/api/v1/mobilite/points/moderation",
                headers={"Authorization": f"Bearer {usager_token}"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/mobilite/points/{proposed['id_point']}/moderation",
                headers={"Authorization": f"Bearer {usager_token}"},
                json={"statut_validation": "valide"},
            )
        ).status_code == 403

        # Moderator sees queue and approves the POI
        queue = (
            await client.get(
                "/api/v1/mobilite/points/moderation",
                headers={"Authorization": f"Bearer {mod_token}"},
            )
        ).json()["data"]
        assert any(p["id_point"] == proposed["id_point"] for p in queue)

        approve_resp = await client.patch(
            f"/api/v1/mobilite/points/{proposed['id_point']}/moderation",
            headers={"Authorization": f"Bearer {mod_token}"},
            json={"statut_validation": "valide", "motif_moderation": "Lieu vérifié"},
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["data"]["statut_validation"] == "valide"

        # Now visible publicly
        after_mod = (await client.get("/api/v1/mobilite/points")).json()["data"]
        assert any(p["id_point"] == proposed["id_point"] for p in after_mod)

        # Moderator can delete point
        del_resp = await client.delete(
            f"/api/v1/mobilite/points/{proposed['id_point']}",
            headers={"Authorization": f"Bearer {mod_token}"},
        )
        assert del_resp.status_code == 200


@pytest.mark.asyncio
async def test_moderator_can_manage_any_offer_and_decide_role_requests() -> None:
    user_repo = InMemoryUserRepository()
    offer_repo = InMemoryOfferRepository()
    role_repo = InMemoryRoleRequestRepository()

    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_offer_repository: lambda: offer_repo,
            get_role_request_repository: lambda: role_repo,
        }
    ) as client:
        partenaire_token, _ = await _seed_and_login(
            client, user_repo, "partner@ingeco.fr", TypeProfil.PARTENAIRE
        )
        usager_token, usager_user = await _seed_and_login(
            client, user_repo, "applicant@ingeco.fr", TypeProfil.USAGER, prenom="Nadia", nom="Kone"
        )
        mod_token, _ = await _seed_and_login(
            client, user_repo, "moderator@ingeco.fr", TypeProfil.MODERATEUR
        )

        # Partenaire publishes offer
        created_offer = await client.post(
            "/api/v1/offers",
            headers={"Authorization": f"Bearer {partenaire_token}"},
            json={
                "intitule_poste": "Agent logistique",
                "description": "Mission d'insertion en logistique urbaine à Saint-Denis.",
                "type_contrat": "CDI",
                "nom_entreprise": "Plaine Logistique",
                "localisation": "Saint-Denis (93)",
            },
        )
        assert created_offer.status_code == 201
        offer_id = created_offer.json()["data"]["id_offre"]

        # Moderateur closes then deletes the partenaire's offer
        patch_offer = await client.patch(
            f"/api/v1/offers/{offer_id}",
            headers={"Authorization": f"Bearer {mod_token}"},
            json={"statut": "closed"},
        )
        assert patch_offer.status_code == 200
        assert patch_offer.json()["data"]["statut"] == "closed"

        del_offer = await client.delete(
            f"/api/v1/offers/{offer_id}",
            headers={"Authorization": f"Bearer {mod_token}"},
        )
        assert del_offer.status_code == 200

        # Usager applies to become chauffeur
        req_resp = await client.post(
            "/api/v1/role-requests",
            headers={"Authorization": f"Bearer {usager_token}"},
            json={
                "role_souhaite": "chauffeur",
                "motivation": "Je souhaite accompagner les habitants en difficulté de mobilité.",
                "offre_proposee": (
                    "Disponibilités matin et soir sur Plaine Commune avec véhicule PMR."
                ),
                "structure_nom": "Entraide 93",
            },
        )
        assert req_resp.status_code == 201
        req_id = req_resp.json()["data"]["id_demande"]

        # Duplicate pending request for same role blocked (409 Conflict)
        dup_resp = await client.post(
            "/api/v1/role-requests",
            headers={"Authorization": f"Bearer {usager_token}"},
            json={
                "role_souhaite": "chauffeur",
                "motivation": "Deuxième demande simultanée pour test de contrôle.",
                "offre_proposee": "Trajets solidaires réguliers en Seine-Saint-Denis.",
            },
        )
        assert dup_resp.status_code == 409

        # Usager cannot list moderation queue or decide
        assert (
            await client.get(
                "/api/v1/role-requests",
                headers={"Authorization": f"Bearer {usager_token}"},
            )
        ).status_code == 403

        # Moderateur approves request -> upgrades account to chauffeur
        dec_resp = await client.patch(
            f"/api/v1/role-requests/{req_id}/decision",
            headers={"Authorization": f"Bearer {mod_token}"},
            json={
                "statut": "approuvee",
                "commentaire_moderation": "Dossier complet, bienvenue parmi nos chauffeurs.",
            },
        )
        assert dec_resp.status_code == 200
        assert dec_resp.json()["data"]["statut"] == "approuvee"

        upgraded_user = await user_repo.get_by_id(usager_user["id_utilisateur"])
        assert upgraded_user is not None
        assert upgraded_user.type_profil == TypeProfil.CHAUFFEUR


def test_ride_tracking_hub_ttl_expiration_purge() -> None:
    hub = RideTrackingHub()
    pos = hub.set_position(42, 48.93, 2.35, speed_kmh=25)
    assert hub.get_position(42) == pos

    # Simulate position older than 15 minutes (900 seconds)
    expired = LiveDriverPosition(
        latitude=48.93,
        longitude=2.35,
        heading=None,
        speed_kmh=25,
        updated_at=datetime.now(UTC) - timedelta(seconds=905),
    )
    hub._positions[42] = expired
    assert hub.get_position(42) is None
