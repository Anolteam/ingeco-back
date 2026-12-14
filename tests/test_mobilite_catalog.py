from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.deps import (
    get_current_user,
    get_demarche_repository,
    get_mobilite_catalog_repository,
    get_optional_current_user,
    get_routing_gateway,
)
from app.core.exceptions import ForbiddenException
from app.repositories.memory_demarche_repository import InMemoryDemarcheRepository
from app.repositories.memory_mobilite_catalog_repository import InMemoryMobiliteCatalogRepository
from app.repositories.routing_gateway import DeterministicRoutingFallback
from app.schemas.demarche import TypeDemarche
from app.schemas.mobilite_catalog import (
    CategoriePointMobilite,
    DiagnosticMobiliteCreate,
    DiagnosticMobiliteRead,
    DispositifMobiliteCreate,
    DispositifMobiliteFilters,
    NiveauFrein,
    PointMobiliteCreate,
    PointMobiliteFilters,
    StatutInsertionDiagnostic,
    TypeDispositifMobilite,
)
from app.schemas.user import TypeProfil, UserRead
from app.services.mobilite_catalog_service import MobiliteCatalogService
from tests.helpers import make_user, overridden_client


def _point_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "nom": "  Station Vélib' Gare de Saint-Denis  ",
        "categorie": "velo_partage",
        "description": "Borne 24 vélos dont électriques.",
        "adresse": "Place du Caquet, 93200 Saint-Denis",
        "commune": "Saint-Denis",
        "code_postal": "93200",
        "latitude": 48.9356,
        "longitude": 2.3461,
        "accessible_pmr": True,
        "horaires": "24h/24",
    }
    payload.update(overrides)
    return payload


def _dispositif_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "titre": "  Forfait Navigo Solidarité 75 %  ",
        "type_dispositif": "aide_transport",
        "organisme": "Île-de-France Mobilités",
        "description": "Réduction de 75 % sur les transports en commun.",
        "criteres_eligibilite": "Bénéficiaires CSS ou RSA en Île-de-France.",
        "montant_aide": "Réduction 75 %",
        "etapes_demande": ["  Créer un compte solidaritetransport.fr  ", ""],
        "lien_externe": "https://www.solidaritetransport.fr",
        "communes_couvertes": ["Toute Seine-Saint-Denis (93)"],
    }
    payload.update(overrides)
    return payload


def _diagnostic_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "adresse_depart": "  12 Rue de la République, 93200 Saint-Denis  ",
        "adresse_destination_formation": "Zone industrielle Paris Nord 2, 93420 Villepinte",
        "intitule_formation": "CAP Logistique",
        "horaires_decales": True,
        "permis_b": False,
        "vehicule_personnel": False,
        "besoin_pmr": False,
        "statut_insertion": "jeune_16_25",
    }
    payload.update(overrides)
    return payload


def test_mobilite_catalog_schemas_validation() -> None:
    point = PointMobiliteCreate.model_validate(_point_payload())
    assert point.nom == "Station Vélib' Gare de Saint-Denis"
    assert point.categorie == CategoriePointMobilite.VELO_PARTAGE

    with pytest.raises(ValidationError):
        PointMobiliteCreate.model_validate(_point_payload(code_postal="9320"))
    with pytest.raises(ValidationError):
        PointMobiliteCreate.model_validate(_point_payload(latitude=95.0))
    with pytest.raises(ValidationError):
        PointMobiliteCreate.model_validate(_point_payload(nom="   "))

    dispositif = DispositifMobiliteCreate.model_validate(_dispositif_payload())
    assert dispositif.titre == "Forfait Navigo Solidarité 75 %"
    assert dispositif.etapes_demande == ["Créer un compte solidaritetransport.fr"]
    assert dispositif.type_dispositif == TypeDispositifMobilite.AIDE_TRANSPORT

    with pytest.raises(ValidationError):
        DispositifMobiliteCreate.model_validate(_dispositif_payload(type_dispositif="inconnu"))

    diag = DiagnosticMobiliteCreate.model_validate(_diagnostic_payload())
    assert diag.adresse_depart == "12 Rue de la République, 93200 Saint-Denis"
    assert diag.statut_insertion == StatutInsertionDiagnostic.JEUNE_16_25

    with pytest.raises(ValidationError):
        DiagnosticMobiliteCreate.model_validate(_diagnostic_payload(adresse_depart=" "))


@pytest.mark.asyncio
async def test_in_memory_catalog_repository_seed_and_filters() -> None:
    repo = InMemoryMobiliteCatalogRepository()
    points = await repo.list_points()
    assert len(points) >= 8
    assert any(p.categorie == CategoriePointMobilite.TRANSPORT_COMMUN for p in points)
    assert any(p.categorie == CategoriePointMobilite.VELO_PARTAGE for p in points)
    assert any(p.categorie == CategoriePointMobilite.AIDE_NAVIGO for p in points)

    dispositifs = await repo.list_dispositifs()
    assert len(dispositifs) >= 5
    types = {d.type_dispositif for d in dispositifs}
    assert TypeDispositifMobilite.AIDE_TRANSPORT in types
    assert TypeDispositifMobilite.MICROCREDIT_VEHICULE in types
    assert TypeDispositifMobilite.GARAGE_SOLIDAIRE in types
    assert TypeDispositifMobilite.AIDE_PERMIS in types

    created_point = await repo.create_point(
        PointMobiliteCreate.model_validate(_point_payload()),
        created_by=2,
    )
    assert created_point.id_point > 0
    assert created_point.created_by == 2

    created_disp = await repo.create_dispositif(
        DispositifMobiliteCreate.model_validate(_dispositif_payload()),
        created_by=2,
    )
    assert created_disp.id_dispositif > 0


@pytest.mark.asyncio
async def test_catalog_service_filtering_and_rbac() -> None:
    repo = InMemoryMobiliteCatalogRepository()
    demarche_repo = InMemoryDemarcheRepository()
    service = MobiliteCatalogService(
        repository=repo,
        routing_gateway=DeterministicRoutingFallback(),
        demarche_repository=demarche_repo,
    )

    pmr_points = await service.list_points(PointMobiliteFilters(accessible_pmr=True))
    assert all(p.accessible_pmr for p in pmr_points)

    velos = await service.list_points(
        PointMobiliteFilters(categorie=CategoriePointMobilite.VELO_PARTAGE, search="Saint-Denis")
    )
    assert len(velos) >= 1

    aides_permis = await service.list_dispositifs(
        DispositifMobiliteFilters(
            type_dispositif=TypeDispositifMobilite.AIDE_PERMIS, search="permis"
        )
    )
    assert len(aides_permis) >= 1

    usager = make_user(10, TypeProfil.USAGER)
    partenaire = make_user(11, TypeProfil.PARTENAIRE)

    with pytest.raises(ForbiddenException):
        await service.create_point(PointMobiliteCreate.model_validate(_point_payload()), usager)
    with pytest.raises(ForbiddenException):
        await service.create_dispositif(
            DispositifMobiliteCreate.model_validate(_dispositif_payload()), usager
        )

    point = await service.create_point(
        PointMobiliteCreate.model_validate(_point_payload()), partenaire
    )
    assert point.created_by == 11
    disp = await service.create_dispositif(
        DispositifMobiliteCreate.model_validate(_dispositif_payload()), partenaire
    )
    assert disp.created_by == 11


@pytest.mark.asyncio
async def test_diagnostic_scoring_recommendations_and_demarche_tracking() -> None:
    repo = InMemoryMobiliteCatalogRepository()
    demarche_repo = InMemoryDemarcheRepository()
    service = MobiliteCatalogService(
        repository=repo,
        routing_gateway=DeterministicRoutingFallback(),
        demarche_repository=demarche_repo,
    )

    # 1. Anonymous high-barrier diagnostic (far outlying training + staggered hours + PMR + no car)
    anon_diag = await service.evaluer_diagnostic(
        DiagnosticMobiliteCreate.model_validate(
            _diagnostic_payload(
                adresse_depart="10 Rue Jean Jaurès, Saint-Denis",
                adresse_destination_formation="Roissy CDG Cargo 4, Tremblay-en-France",
                horaires_decales=True,
                permis_b=False,
                vehicule_personnel=False,
                besoin_pmr=True,
                statut_insertion="rsa_ass",
            )
        ),
        current_user=None,
    )
    assert isinstance(anon_diag, DiagnosticMobiliteRead)
    assert anon_diag.niveau_frein == NiveauFrein.ELEVE
    assert anon_diag.itineraire.distance_km > 12
    assert len(anon_diag.freins_identifies) >= 3
    codes = {s.categorie for s in anon_diag.solutions_recommandees}
    assert "transport_solidaire" in codes
    assert "aide_transport" in codes
    assert "aide_permis" in codes
    assert await service.list_mes_diagnostics(make_user(1)) == []

    # 2. Authenticated moderate-barrier diagnostic (car available, no garage/microcredit issue)
    usager = make_user(42, TypeProfil.USAGER)
    auth_diag = await service.evaluer_diagnostic(
        DiagnosticMobiliteCreate.model_validate(
            _diagnostic_payload(
                adresse_depart="Bobigny",
                adresse_destination_formation="Bondy",
                horaires_decales=False,
                permis_b=True,
                vehicule_personnel=False,
                besoin_pmr=False,
                statut_insertion="demandeur_emploi",
            )
        ),
        current_user=usager,
    )
    assert auth_diag.id_diagnostic > 0
    assert auth_diag.niveau_frein in (NiveauFrein.FAIBLE, NiveauFrein.MODERE)
    saved = await service.list_mes_diagnostics(usager)
    assert len(saved) == 1
    assert saved[0].id_diagnostic == auth_diag.id_diagnostic

    demarches = await demarche_repo.list_by_user(usager.id_utilisateur)
    assert len(demarches) == 1
    assert demarches[0].type_demarche == TypeDemarche.DIAGNOSTIC_MOBILITE

    # 3. Low-barrier diagnostic (own car + license + close commute)
    low_diag = await service.evaluer_diagnostic(
        DiagnosticMobiliteCreate.model_validate(
            _diagnostic_payload(
                adresse_depart="Bobigny",
                adresse_destination_formation="Pantin",
                horaires_decales=False,
                permis_b=True,
                vehicule_personnel=True,
                besoin_pmr=False,
                statut_insertion="autre",
            )
        ),
        current_user=None,
    )
    assert low_diag.niveau_frein == NiveauFrein.FAIBLE
    assert any(s.categorie == "garage_solidaire" for s in low_diag.solutions_recommandees)


@pytest.mark.asyncio
async def test_mobilite_catalog_http_endpoints() -> None:
    repo = InMemoryMobiliteCatalogRepository()
    demarche_repo = InMemoryDemarcheRepository()
    current_user_holder: dict[str, UserRead | None] = {"user": None}

    async def _optional_user() -> UserRead | None:
        return current_user_holder["user"]

    async def _required_user() -> UserRead:
        user = current_user_holder["user"]
        assert user is not None
        return user

    async with overridden_client(
        {
            get_mobilite_catalog_repository: lambda: repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: DeterministicRoutingFallback,
            get_optional_current_user: _optional_user,
            get_current_user: _required_user,
        }
    ) as client:
        # Public listing endpoints
        res_points = await client.get("/api/v1/mobilite/points")
        assert res_points.status_code == 200
        assert res_points.json()["success"] is True
        assert len(res_points.json()["data"]) >= 8

        res_disp = await client.get("/api/v1/mobilite/dispositifs?type_dispositif=aide_permis")
        assert res_disp.status_code == 200
        assert len(res_disp.json()["data"]) >= 1

        # Anonymous diagnostic works without auth
        res_diag = await client.post("/api/v1/mobilite/diagnostics", json=_diagnostic_payload())
        assert res_diag.status_code == 201
        assert res_diag.json()["data"]["itineraire"]["distance_km"] > 0

        # Usager cannot publish points or devices (403)
        current_user_holder["user"] = make_user(5, TypeProfil.USAGER)
        res_forbidden = await client.post("/api/v1/mobilite/points", json=_point_payload())
        assert res_forbidden.status_code == 403

        # Authenticated diagnostic is persisted in /diagnostics/me
        res_diag_auth = await client.post(
            "/api/v1/mobilite/diagnostics", json=_diagnostic_payload()
        )
        assert res_diag_auth.status_code == 201
        res_my_diags = await client.get("/api/v1/mobilite/diagnostics/me")
        assert res_my_diags.status_code == 200
        assert len(res_my_diags.json()["data"]) == 1

        # Partner can publish points & devices (201)
        current_user_holder["user"] = make_user(6, TypeProfil.PARTENAIRE)
        res_created_pt = await client.post("/api/v1/mobilite/points", json=_point_payload())
        assert res_created_pt.status_code == 201
        res_created_dp = await client.post(
            "/api/v1/mobilite/dispositifs", json=_dispositif_payload()
        )
        assert res_created_dp.status_code == 201
        assert isinstance(datetime.now(UTC), datetime)


@pytest.mark.asyncio
async def test_mobilite_catalog_diagnostics_me_requires_auth() -> None:
    async with overridden_client({}) as client:
        res = await client.get("/api/v1/mobilite/diagnostics/me")
        assert res.status_code == 401
        res_post = await client.post("/api/v1/mobilite/points", json=_point_payload())
        assert res_post.status_code == 401
