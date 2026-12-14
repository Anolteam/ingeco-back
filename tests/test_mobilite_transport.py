import asyncio
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.api.deps import (
    get_current_user,
    get_demarche_repository,
    get_mobilite_transport_repository,
    get_ride_tracking_hub,
    get_routing_gateway,
    get_user_repository,
)
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.repositories.memory_demarche_repository import InMemoryDemarcheRepository
from app.repositories.memory_mobilite_transport_repository import (
    InMemoryMobiliteTransportRepository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository
from app.repositories.mysql_mobilite_transport_repository import MySQLMobiliteTransportRepository
from app.repositories.mysql_user_repository import MySQLUserRepository
from app.repositories.routing_gateway import (
    DeterministicRoutingFallback,
    OsrmBanRoutingGateway,
    build_local_fallback_route,
    clean_ban_query,
)
from app.schemas.demarche import StatutDemarche, TypeDemarche
from app.schemas.mobilite_transport import (
    BonTransportCreate,
    ChauffeurMobiliteProfilUpdate,
    ItineraireRequest,
    PositionChauffeurUpdate,
    StatutActiviteChauffeur,
    StatutBonTransport,
    StatutTrajet,
    TrajetEvaluationPayload,
    TrajetReservationCreate,
    TrajetSuiviLiveRead,
    TrajetUpdateData,
    VehiculePayload,
)
from app.schemas.user import TypeProfil, UserLogin, UserRead, UserRegister
from app.services.auth_service import AuthService
from app.services.mobilite_transport_service import MobiliteTransportService
from app.services.ride_tracking_hub import RideTrackingHub
from tests.helpers import SAMPLE_PASSWORD, StubConnection, StubCursor, make_user, overridden_client

FUTURE_DEPART = (datetime.now() + timedelta(days=2)).replace(
    hour=9, minute=30, second=0, microsecond=0
)


def _chauffeur_profil_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "num_permis": "93-PERM-001",
        "num_carte_vtc": "VTC-93-442",
        "en_insertion": True,
        "zone_intervention": "Plaine Commune & Bobigny",
        "vehicule": {
            "immatriculation": "  fg-123-ab ",
            "marque": "Renault",
            "modele": "Kangoo E-Tech",
            "capacite": 4,
            "adapte_pmr": True,
        },
    }
    payload.update(overrides)
    return payload


def _trajet_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "adresse_depart": "12 Rue de la République, 93200 Saint-Denis",
        "adresse_arrivee": "3 Esplanade Jean Moulin, 93000 Bobigny",
        "date_heure_depart": FUTURE_DEPART.isoformat(),
        "besoin_pmr": True,
        "code_bon": None,
        "canal_reservation": "web",
    }
    payload.update(overrides)
    return payload


def _build_service() -> tuple[
    MobiliteTransportService,
    InMemoryUserRepository,
    InMemoryDemarcheRepository,
]:
    transport_repo = InMemoryMobiliteTransportRepository()
    user_repo = InMemoryUserRepository()
    demarche_repo = InMemoryDemarcheRepository()
    service = MobiliteTransportService(
        repository=transport_repo,
        routing_gateway=DeterministicRoutingFallback(),
        user_repository=user_repo,
        demarche_repository=demarche_repo,
    )
    return service, user_repo, demarche_repo


async def _register_user(
    user_repo: InMemoryUserRepository,
    email: str,
    prenom: str,
    nom: str,
    type_profil: TypeProfil,
) -> UserRead:
    rec = await user_repo.create(
        UserRegister(
            nom=nom,
            prenom=prenom,
            email=email,
            mot_de_passe="StrongPass123!",
            consentement_rgpd=True,
            type_profil=type_profil,
        ),
        password_hash="hashed",  # noqa: S106
    )
    return rec.to_read()


def _mock_osrm_transport(request: httpx.Request) -> httpx.Response:
    if "api-adresse.data.gouv.fr" in str(request.url):
        query = request.url.params.get("q", "")
        coords = [2.3574, 48.9362] if "Saint-Denis" in query else [2.4452, 48.9086]
        return httpx.Response(
            200,
            json={
                "features": [
                    {
                        "geometry": {"coordinates": coords},
                        "properties": {"label": f"Résolu: {query}"},
                    }
                ]
            },
        )
    if "router.project-osrm.org" in str(request.url):
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 8450.0,
                        "duration": 1080.0,
                        "geometry": {
                            "coordinates": [
                                [2.3574, 48.9362],
                                [2.4010, 48.9220],
                                [2.4452, 48.9086],
                            ]
                        },
                        "legs": [
                            {
                                "steps": [
                                    {
                                        "name": "Avenue du Président Wilson",
                                        "maneuver": {"type": "depart"},
                                        "distance": 2100.0,
                                    },
                                    {
                                        "name": "Avenue Jean Jaurès",
                                        "maneuver": {"type": "turn"},
                                        "distance": 6350.0,
                                    },
                                    {
                                        "name": "",
                                        "maneuver": {"type": "arrive"},
                                        "distance": 0.0,
                                    },
                                ]
                            }
                        ],
                    }
                ],
            },
        )
    return httpx.Response(404)


def test_transport_schemas_validation() -> None:
    profil = ChauffeurMobiliteProfilUpdate.model_validate(_chauffeur_profil_payload())
    assert profil.vehicule.immatriculation == "FG-123-AB"

    with pytest.raises(ValidationError):
        VehiculePayload.model_validate(
            {
                "immatriculation": "AA-111-AA",
                "marque": "Peugeot",
                "modele": "e-208",
                "capacite": 0,
            }
        )
    with pytest.raises(ValidationError):
        TrajetEvaluationPayload(note_evaluation=6)
    with pytest.raises(ValidationError):
        ItineraireRequest(adresse_depart="  ", adresse_arrivee="Bobigny")


@pytest.mark.asyncio
async def test_osrm_ban_routing_gateway_success_and_fallback() -> None:
    transport = httpx.MockTransport(_mock_osrm_transport)
    gateway = OsrmBanRoutingGateway(client_factory=lambda: httpx.AsyncClient(transport=transport))
    route = await gateway.compute_route(
        "12 Rue de la République, Saint-Denis",
        "Hôtel du Département, Bobigny",
    )
    assert route.source_calcul == "osrm"
    assert route.distance_km == 8.45
    assert route.duree_minutes == 18
    assert route.geometrie == [
        (48.9362, 2.3574),
        (48.922, 2.401),
        (48.9086, 2.4452),
    ]
    assert route.tarif_solidaire_estime == Decimal("8.07")
    assert len(route.etapes) >= 2

    def _error_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    fallback_gateway = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(_error_handler))
    )
    fb_route = await fallback_gateway.compute_route("Saint-Denis", "Montreuil")
    assert fb_route.source_calcul == "estimation_locale"
    assert fb_route.distance_km > 0
    assert fb_route.duree_minutes >= 5
    assert len(fb_route.geometrie) >= 4

    unknown_route = await DeterministicRoutingFallback().compute_route(
        "Adresse inconnue alpha", "Adresse inconnue beta"
    )
    assert unknown_route.source_calcul == "estimation_locale"
    assert unknown_route.distance_km >= 1.0


@pytest.mark.asyncio
async def test_mysql_transport_repository_adapters_with_stubs() -> None:
    read_cursor = StubCursor(
        one_row={
            "id_chauffeur": 7,
            "num_permis": "93-PERM-001",
            "num_carte_vtc": "VTC-93-442",
            "en_insertion": "oui",
            "statut_activite": "disponible",
            "immatriculation": "FG-123-AB",
            "marque": "Renault",
            "modele": "Kangoo E-Tech",
            "capacite": 4,
            "adapte_pmr": "oui",
        }
    )
    profil = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(read_cursor)
    ).get_chauffeur_profil(7)
    assert profil is not None and profil.vehicule is not None
    assert profil.vehicule.adapte_pmr is True
    assert profil.statut_activite == StatutActiviteChauffeur.DISPONIBLE

    conn = StubConnection(StubCursor(lastrowid=15, rowcount=1))
    saved = await MySQLMobiliteTransportRepository(lambda: conn).upsert_chauffeur_profil(
        7,
        ChauffeurMobiliteProfilUpdate.model_validate(_chauffeur_profil_payload()),
        zone_default="93",
    )
    assert saved.num_permis == "93-PERM-001"
    assert conn.commits == 1

    err_conn = StubConnection(StubCursor(error=RuntimeError("db down")))
    with pytest.raises(RuntimeError):
        await MySQLMobiliteTransportRepository(lambda: err_conn).update_chauffeur_statut(
            7, StatutActiviteChauffeur.HORS_SERVICE
        )
    assert err_conn.rollbacks == 1

    bon_cursor = StubCursor(
        rows=[
            {
                "id_bon": 3,
                "code_bon": "BON-93-001",
                "montant_charge": Decimal("8.00"),
                "date_emission": date(2026, 11, 1),
                "date_expiration": date(2027, 1, 1),
                "statut": "actif",
                "id_structure": 1,
                "id_usager": 5,
                "nom_structure": "Conseil Départemental 93",
            }
        ],
    )
    bons = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(bon_cursor)
    ).list_bons_by_usager(5)
    assert len(bons) == 1 and bons[0].montant_charge == Decimal("8.00")

    trajet_cursor = StubCursor(
        rows=[
            {
                "id_trajet": 11,
                "canal_reservation": "web",
                "adresse_depart": "Saint-Denis",
                "adresse_arrivee": "Bobigny",
                "date_heure_depart": datetime(2026, 12, 1, 10, 0),
                "statut_trajet": "demande",
                "tarif_total": Decimal("8.50"),
                "reste_a_charger_usager": Decimal("0.50"),
                "note_evaluation": None,
                "id_usager": 5,
                "id_chauffeur": None,
                "id_bon": 3,
            }
        ]
    )
    trajets = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(trajet_cursor)
    ).list_trajets_by_usager(5)
    assert len(trajets) == 1 and trajets[0].statut_trajet == StatutTrajet.EN_ATTENTE


@pytest.mark.asyncio
async def test_transport_voucher_and_booking_lifecycle() -> None:
    service, user_repo, _ = _build_service()
    usager = await _register_user(
        user_repo, "karim@ingeco.fr", "Karim", "Benali", TypeProfil.USAGER
    )
    partenaire = make_user(99, TypeProfil.PARTENAIRE)

    bons = await service.list_mes_bons(usager)
    assert len(bons) == 1 and bons[0].statut == StatutBonTransport.ACTIF
    welcome_code = bons[0].code_bon

    with pytest.raises(ForbiddenException):
        await service.creer_bon_transport(
            BonTransportCreate(
                id_usager=usager.id_utilisateur,
                montant_charge=Decimal("10.00"),
                date_expiration=date.today() + timedelta(days=30),
            ),
            usager,
        )
    extra_bon = await service.creer_bon_transport(
        BonTransportCreate(
            id_usager=usager.id_utilisateur,
            montant_charge=Decimal("10.00"),
            date_expiration=date.today() + timedelta(days=30),
            nom_structure="Mission Locale 93",
        ),
        partenaire,
    )
    assert extra_bon.code_bon.startswith("BON-")

    with pytest.raises(ValidationException):
        await service.creer_trajet(
            TrajetReservationCreate.model_validate(
                _trajet_payload(date_heure_depart=(datetime.now() - timedelta(hours=2)).isoformat())
            ),
            usager,
        )

    trajet = await service.creer_trajet(
        TrajetReservationCreate.model_validate(_trajet_payload(code_bon=welcome_code)),
        usager,
    )
    assert trajet.statut_trajet == StatutTrajet.EN_ATTENTE
    assert trajet.reste_a_charger_usager < trajet.tarif_total
    assert len(trajet.itineraire.geometrie) >= 4

    with pytest.raises(ConflictException):
        await service.creer_trajet(
            TrajetReservationCreate.model_validate(_trajet_payload(code_bon=welcome_code)),
            usager,
        )

    cancelled = await service.annuler_trajet(trajet.id_trajet, usager)
    assert cancelled.statut_trajet == StatutTrajet.ANNULEE
    restored = await service.list_mes_bons(usager)
    assert any(
        b.code_bon == welcome_code and b.statut == StatutBonTransport.ACTIF for b in restored
    )


@pytest.mark.asyncio
async def test_transport_chauffeur_workflow_and_rating() -> None:
    service, user_repo, demarche_repo = _build_service()
    usager = await _register_user(
        user_repo, "karim2@ingeco.fr", "Karim", "Benali", TypeProfil.USAGER
    )
    chauffeur = await _register_user(
        user_repo, "moussa@ingeco.fr", "Moussa", "Diallo", TypeProfil.CHAUFFEUR
    )
    chauffeur2 = await _register_user(
        user_repo, "sophie@ingeco.fr", "Sophie", "Martin", TypeProfil.CHAUFFEUR
    )
    welcome_code = (await service.list_mes_bons(usager))[0].code_bon
    ride = await service.creer_trajet(
        TrajetReservationCreate.model_validate(_trajet_payload(code_bon=welcome_code)),
        usager,
    )

    with pytest.raises(ForbiddenException):
        await service.get_chauffeur_profil(usager)

    auto_profil = await service.get_chauffeur_profil(chauffeur)
    assert auto_profil is not None
    assert auto_profil.statut_activite == StatutActiviteChauffeur.DISPONIBLE

    await service.refuser_course(ride.id_trajet, chauffeur2)
    assert all(
        c.id_trajet != ride.id_trajet for c in await service.list_courses_chauffeur(chauffeur2)
    )

    await service.set_disponibilite(StatutActiviteChauffeur.HORS_SERVICE, chauffeur)
    with pytest.raises(ConflictException):
        await service.accepter_course(ride.id_trajet, chauffeur)
    await service.set_disponibilite(StatutActiviteChauffeur.DISPONIBLE, chauffeur)

    accepted = await service.accepter_course(ride.id_trajet, chauffeur)
    assert accepted.statut_trajet == StatutTrajet.CONFIRMEE
    assert accepted.nom_chauffeur == "Moussa Diallo"

    with pytest.raises(ConflictException):
        await service.evaluer_trajet(
            ride.id_trajet, TrajetEvaluationPayload(note_evaluation=5), usager
        )

    assert (await service.demarrer_course(ride.id_trajet, chauffeur)).statut_trajet == (
        StatutTrajet.EN_COURS
    )
    assert (await service.terminer_course(ride.id_trajet, chauffeur)).statut_trajet == (
        StatutTrajet.TERMINEE
    )
    rated = await service.evaluer_trajet(
        ride.id_trajet, TrajetEvaluationPayload(note_evaluation=5), usager
    )
    assert rated.note_evaluation == 5

    my_rides = await service.list_mes_trajets(usager)
    assert my_rides[0].statut_trajet == StatutTrajet.TERMINEE
    assert len(my_rides[0].notifications) >= 4
    demarches = await demarche_repo.list_by_user(usager.id_utilisateur)
    assert any(
        d.type_demarche == TypeDemarche.RESERVATION_TRANSPORT
        and d.statut_demarche == StatutDemarche.TERMINEE
        for d in demarches
    )


@pytest.mark.asyncio
async def test_mobilite_transport_http_endpoints_and_errors() -> None:
    transport_repo = InMemoryMobiliteTransportRepository()
    user_repo = InMemoryUserRepository()
    demarche_repo = InMemoryDemarcheRepository()
    user_holder: dict[str, UserRead] = {"user": make_user(1, TypeProfil.USAGER)}

    async with overridden_client(
        {
            get_mobilite_transport_repository: lambda: transport_repo,
            get_user_repository: lambda: user_repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: DeterministicRoutingFallback,
            get_current_user: lambda: user_holder["user"],
        }
    ) as client:
        res_route = await client.post(
            "/api/v1/mobilite/itineraire",
            json={"adresse_depart": "Saint-Denis", "adresse_arrivee": "Montreuil"},
        )
        assert res_route.status_code == 200 and res_route.json()["data"]["distance_km"] > 0

        code_bon = (await client.get("/api/v1/mobilite/bons/me")).json()["data"][0]["code_bon"]
        res_book = await client.post(
            "/api/v1/mobilite/trajets", json=_trajet_payload(code_bon=code_bon)
        )
        assert res_book.status_code == 201
        trajet_id = res_book.json()["data"]["id_trajet"]
        assert (await client.get("/api/v1/mobilite/trajets/me")).json()["data"][0][
            "id_trajet"
        ] == trajet_id

        user_holder["user"] = make_user(2, TypeProfil.CHAUFFEUR)
        assert (
            await client.put("/api/v1/mobilite/chauffeur/profil", json=_chauffeur_profil_payload())
        ).status_code == 200
        assert (await client.get("/api/v1/mobilite/chauffeur/profil")).status_code == 200
        assert (
            await client.patch(
                "/api/v1/mobilite/chauffeur/disponibilite",
                json={"statut_activite": "disponible"},
            )
        ).status_code == 200
        assert (await client.get("/api/v1/mobilite/chauffeur/courses")).status_code == 200
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/accepter")
        ).status_code == 200
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/demarrer")
        ).status_code == 200
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/terminer")
        ).status_code == 200

        user_holder["user"] = make_user(1, TypeProfil.USAGER)
        res_eval = await client.post(
            f"/api/v1/mobilite/trajets/{trajet_id}/evaluer",
            json={"note_evaluation": 5},
        )
        assert res_eval.status_code == 200 and res_eval.json()["data"]["note_evaluation"] == 5
        assert (await client.post("/api/v1/mobilite/trajets/9999/annuler")).status_code == 404
        assert NotFoundException().status_code == 404


@pytest.mark.asyncio
async def test_bootstrap_admin_promotion_and_mysql_tuple_rows() -> None:
    user_repo = InMemoryUserRepository()
    auth = AuthService(repository=user_repo)
    registered = await auth.register_user(
        UserRegister(
            nom="Usager",
            prenom="Usager",
            email="usager@gmail.com",
            mot_de_passe=SAMPLE_PASSWORD,
            consentement_rgpd=True,
            type_profil=TypeProfil.USAGER,
        )
    )
    assert registered.type_profil == TypeProfil.ADMIN

    token_resp = await auth.authenticate_user(
        UserLogin(email="usager@gmail.com", mot_de_passe=SAMPLE_PASSWORD)
    )
    assert token_resp.user.type_profil == TypeProfil.ADMIN
    assert (await auth.get_current_user(token_resp.access_token)).type_profil == TypeProfil.ADMIN
    assert await user_repo.set_role_by_email("missing@ingeco.fr", TypeProfil.ADMIN) is None

    # MySQL tuple rows adapter checks (pymysql returns tuples by default)
    mysql_user_tuple = (
        10,
        "Usager",
        "Usager",
        "usager@gmail.com",
        "hash",
        None,
        None,
        None,
        None,
        None,
        "admin",
        date(2026, 12, 1),
        None,
        None,
        None,
        None,
        None,
        None,
    )
    mysql_users = MySQLUserRepository(
        lambda: StubConnection(StubCursor(one_row=mysql_user_tuple, rowcount=1))
    )
    promoted = await mysql_users.set_role_by_email("usager@gmail.com", TypeProfil.ADMIN)
    assert promoted is not None and promoted.type_profil == TypeProfil.ADMIN

    tuple_chauffeur = (
        10,
        "93-PERM-001",
        None,
        "oui",
        "disponible",
        4,
        "FG-123-AB",
        "Renault",
        "Kangoo",
        4,
        "oui",
    )
    mysql_mob = MySQLMobiliteTransportRepository(
        lambda: StubConnection(StubCursor(one_row=tuple_chauffeur))
    )
    ch_profil = await mysql_mob.get_chauffeur_profil(10)
    assert ch_profil is not None and ch_profil.vehicule is not None

    tuple_bon = (
        7,
        "BON-93-TUP",
        Decimal("8.00"),
        date(2026, 12, 1),
        date(2027, 2, 1),
        "actif",
        1,
        10,
        "INGECO 93",
    )
    bons = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(StubCursor(rows=[tuple_bon]))
    ).list_bons_by_usager(10)
    assert bons[0].code_bon == "BON-93-TUP"

    tuple_trajet = (
        21,
        "web",
        "Saint-Denis",
        "Bobigny",
        FUTURE_DEPART,
        "demande",
        Decimal("8.50"),
        Decimal("0.50"),
        None,
        10,
        None,
        7,
        "Usager Usager",
        None,
        "BON-93-TUP",
    )
    all_trajets = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(StubCursor(rows=[tuple_trajet]))
    ).list_all_trajets(date_depart=FUTURE_DEPART.date(), statut=StatutTrajet.EN_ATTENTE)
    assert len(all_trajets) == 1
    assert all_trajets[0].nom_usager == "Usager Usager"
    assert all_trajets[0].code_bon_applique == "BON-93-TUP"


@pytest.mark.asyncio
async def test_date_filtering_and_admin_chauffeur_supervision_endpoints() -> None:
    transport_repo = InMemoryMobiliteTransportRepository()
    user_repo = InMemoryUserRepository()
    demarche_repo = InMemoryDemarcheRepository()
    day_two = FUTURE_DEPART.date()
    day_five_dt = FUTURE_DEPART + timedelta(days=3)
    day_five = day_five_dt.date()

    admin_user = make_user(99, TypeProfil.ADMIN).model_copy(
        update={"nom": "Usager", "prenom": "Usager"}
    )
    usager_user = make_user(2, TypeProfil.USAGER)
    user_holder: dict[str, UserRead] = {"user": usager_user}

    async with overridden_client(
        {
            get_mobilite_transport_repository: lambda: transport_repo,
            get_user_repository: lambda: user_repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: DeterministicRoutingFallback,
            get_current_user: lambda: user_holder["user"],
        }
    ) as client:
        r1 = await client.post("/api/v1/mobilite/trajets", json=_trajet_payload())
        r2 = await client.post(
            "/api/v1/mobilite/trajets",
            json=_trajet_payload(date_heure_depart=day_five_dt.isoformat()),
        )
        assert r1.status_code == 201 and r2.status_code == 201
        t1_id = r1.json()["data"]["id_trajet"]

        filtered_me = (
            await client.get(f"/api/v1/mobilite/trajets/me?date_depart={day_five.isoformat()}")
        ).json()["data"]
        assert len(filtered_me) == 1 and filtered_me[0]["id_trajet"] != t1_id

        # Non-admin blocked from /admin/trajets and /chauffeur/courses
        assert (await client.get("/api/v1/mobilite/admin/trajets")).status_code == 403
        assert (await client.get("/api/v1/mobilite/chauffeur/courses")).status_code == 403

        # Admin can view all proposed courses, filter by date/statut, and drive + supervise
        user_holder["user"] = admin_user
        admin_all = (await client.get("/api/v1/mobilite/admin/trajets")).json()["data"]
        assert len(admin_all) == 2

        admin_day_two = (
            await client.get(
                f"/api/v1/mobilite/admin/trajets?date_depart={day_two.isoformat()}&statut=en_attente"
            )
        ).json()["data"]
        assert len(admin_day_two) == 1 and admin_day_two[0]["id_trajet"] == t1_id

        proposed_day_two = (
            await client.get(
                f"/api/v1/mobilite/chauffeur/courses?date_depart={day_two.isoformat()}"
            )
        ).json()["data"]
        assert len(proposed_day_two) == 1 and proposed_day_two[0]["id_trajet"] == t1_id

        # Admin / driver accepts immediately without filling profile info
        accepted = await client.post(f"/api/v1/mobilite/chauffeur/courses/{t1_id}/accepter")
        assert accepted.status_code == 200
        assert accepted.json()["data"]["statut_trajet"] == "confirmee"
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{t1_id}/demarrer")
        ).status_code == 200
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{t1_id}/terminer")
        ).status_code == 200

        done_list = (await client.get("/api/v1/mobilite/admin/trajets?statut=terminee")).json()[
            "data"
        ]
        assert len(done_list) == 1 and done_list[0]["id_trajet"] == t1_id


@pytest.mark.asyncio
async def test_osrm_routes_even_when_ban_returns_empty_and_cleans_synthetic_93000() -> None:
    assert clean_ban_query("24 rue de Paris, 93000 Montreuil") == "24 rue de Paris, Montreuil"
    assert (
        clean_ban_query("3 Esplanade Jean Moulin, 93000 Bobigny")
        == "3 Esplanade Jean Moulin, 93000 Bobigny"
    )

    ban_queries: list[str] = []
    osrm_calls = 0

    def _ban_miss_osrm_hit(request: httpx.Request) -> httpx.Response:
        nonlocal osrm_calls
        if "api-adresse.data.gouv.fr" in str(request.url):
            ban_queries.append(request.url.params.get("q", ""))
            return httpx.Response(200, json={"features": []})
        if "router.project-osrm.org" in str(request.url):
            osrm_calls += 1
            return httpx.Response(
                200,
                json={
                    "code": "Ok",
                    "routes": [
                        {
                            "distance": 11250.0,
                            "duration": 1380.0,
                            "geometry": {
                                "coordinates": [
                                    [2.4485, 48.8638],
                                    [2.4612, 48.8891],
                                    [2.4789, 48.9145],
                                    [2.4906, 48.9386],
                                ]
                            },
                            "legs": [
                                {
                                    "steps": [
                                        {
                                            "name": "Rue de Paris",
                                            "maneuver": {"type": "depart"},
                                            "distance": 450.0,
                                        },
                                        {
                                            "name": "Autoroute A86",
                                            "maneuver": {"type": "on ramp", "modifier": "right"},
                                            "distance": 6200.0,
                                        },
                                        {
                                            "name": "Place du Général Leclerc",
                                            "maneuver": {"type": "roundabout", "exit": 2},
                                            "distance": 120.0,
                                        },
                                        {
                                            "name": "Avenue Anatole France",
                                            "maneuver": {"type": "turn", "modifier": "left"},
                                            "distance": 4480.0,
                                        },
                                        {
                                            "name": "",
                                            "maneuver": {"type": "arrive"},
                                            "distance": 0.0,
                                        },
                                    ]
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    gateway = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(_ban_miss_osrm_hit))
    )
    route = await gateway.compute_route(
        "24 rue de Paris, 93000 Montreuil",
        "18 avenue de la Gare, 93000 Aulnay-sous-Bois",
    )
    assert "24 rue de Paris, Montreuil" in ban_queries
    assert route.source_calcul == "osrm"
    assert len(route.geometrie) == 4
    assert any("Tourner à gauche sur Avenue Anatole France" in step for step in route.etapes)
    assert any("rond-point" in step.lower() for step in route.etapes)

    # Cached second call must not hit OSRM again
    cached = await gateway.compute_route(
        "24 rue de Paris, 93000 Montreuil",
        "18 avenue de la Gare, 93000 Aulnay-sous-Bois",
    )
    assert cached == route
    assert osrm_calls == 1

    local_a = build_local_fallback_route("12 rue de Paris, Montreuil", "3 rue Victor Hugo, Bondy")
    local_b = build_local_fallback_route(
        "88 avenue Anatole France, Aulnay-sous-Bois",
        "5 rue Carnot, Stains",
    )
    assert (local_a.depart_lat, local_a.depart_lon) != (local_b.depart_lat, local_b.depart_lon)
    assert local_a.geometrie != local_b.geometrie


@pytest.mark.asyncio
async def test_mysql_rows_have_distinct_routes_and_resolve_trajet_itineraire_endpoint() -> None:
    tuple_a = (
        101,
        "web",
        "12 Rue de Paris, 93200 Saint-Denis",
        "3 Esplanade Jean Moulin, Bobigny",
        FUTURE_DEPART,
        "demande",
        Decimal("8.50"),
        Decimal("8.50"),
        None,
        5,
        None,
        None,
        "Amina Touré",
        None,
        None,
    )
    tuple_b = (
        102,
        "web",
        "44 Rue de Paris, 93100 Montreuil",
        "15 Avenue de la Gare, Aulnay-sous-Bois",
        FUTURE_DEPART,
        "demande",
        Decimal("12.40"),
        Decimal("12.40"),
        None,
        6,
        None,
        None,
        "Lucas Bernard",
        None,
        None,
    )
    meta_store: dict[str, Any] = {}
    mysql_repo = MySQLMobiliteTransportRepository(
        lambda: StubConnection(StubCursor(rows=[tuple_a, tuple_b])),
        meta_store=meta_store,
    )
    courses = await mysql_repo.list_courses_for_chauffeur(7)
    assert len(courses) == 2
    assert courses[0].itineraire.geometrie != courses[1].itineraire.geometrie
    assert courses[0].itineraire.depart_lat != courses[1].itineraire.depart_lat

    # Updating itineraire on a seeded trajet persists in meta_store without breaking MySQL update
    osrm_transport = httpx.MockTransport(_mock_osrm_transport)
    osrm_gateway = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(transport=osrm_transport)
    )
    real_route = await osrm_gateway.compute_route(
        courses[0].adresse_depart, courses[0].adresse_arrivee
    )
    single_stub = StubConnection(StubCursor(one_row=tuple_a))
    repo_single = MySQLMobiliteTransportRepository(lambda: single_stub, meta_store=meta_store)
    updated_mysql = await repo_single.update_trajet(101, TrajetUpdateData(itineraire=real_route))
    assert updated_mysql is not None
    assert updated_mysql.itineraire.source_calcul == "osrm"

    # Integration test for GET /api/v1/mobilite/trajets/{id}/itineraire
    mem_repo = InMemoryMobiliteTransportRepository()
    user_repo = InMemoryUserRepository()
    demarche_repo = InMemoryDemarcheRepository()
    owner = make_user(10, TypeProfil.USAGER)
    other_usager = make_user(11, TypeProfil.USAGER)
    chauffeur = make_user(20, TypeProfil.CHAUFFEUR)
    user_holder: dict[str, UserRead] = {"user": owner}

    async with overridden_client(
        {
            get_mobilite_transport_repository: lambda: mem_repo,
            get_user_repository: lambda: user_repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: lambda: OsrmBanRoutingGateway(
                client_factory=lambda: httpx.AsyncClient(
                    transport=httpx.MockTransport(_mock_osrm_transport)
                )
            ),
            get_current_user: lambda: user_holder["user"],
        }
    ) as client:
        # Initially seed a trajet with fallback local route
        booking_service = MobiliteTransportService(
            repository=mem_repo,
            routing_gateway=DeterministicRoutingFallback(),
            user_repository=user_repo,
            demarche_repository=demarche_repo,
        )
        seeded = await booking_service.creer_trajet(
            TrajetReservationCreate.model_validate(_trajet_payload()),
            owner,
        )
        assert seeded.itineraire.source_calcul == "estimation_locale"

        # Another usager is forbidden
        user_holder["user"] = other_usager
        assert (
            await client.get(f"/api/v1/mobilite/trajets/{seeded.id_trajet}/itineraire")
        ).status_code == 403

        # Driver resolves & upgrades the ride's route to real OSRM road route
        user_holder["user"] = chauffeur
        resolved_res = await client.get(f"/api/v1/mobilite/trajets/{seeded.id_trajet}/itineraire")
        assert resolved_res.status_code == 200
        assert resolved_res.json()["data"]["source_calcul"] == "osrm"
        assert resolved_res.json()["data"]["distance_km"] == 8.45

        # Subsequent read reflects cached OSRM route
        persisted = await mem_repo.get_trajet_by_id(seeded.id_trajet)
        assert persisted is not None and persisted.itineraire.source_calcul == "osrm"

        assert (await client.get("/api/v1/mobilite/trajets/999999/itineraire")).status_code == 404


@pytest.mark.asyncio
async def test_address_autocomplete_suggestions_ban_and_local_fallback() -> None:
    def _ban_suggest_transport(request: httpx.Request) -> httpx.Response:
        if "api-adresse.data.gouv.fr" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "geometry": {"coordinates": [2.4452, 48.9086]},
                            "properties": {
                                "label": "3 Esplanade Jean Moulin, 93000 Bobigny",
                                "city": "Bobigny",
                                "postcode": "93000",
                                "context": "93, Seine-Saint-Denis, Île-de-France",
                            },
                        },
                        {
                            "geometry": {"coordinates": [2.4481, 48.9102]},
                            "properties": {
                                "label": "31 Rue Carnot, 93000 Bobigny",
                                "city": "Bobigny",
                                "postcode": "93000",
                                "context": "93, Seine-Saint-Denis, Île-de-France",
                            },
                        },
                    ]
                },
            )
        return httpx.Response(404)

    gateway = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(_ban_suggest_transport)
        )
    )
    ban_hits = await gateway.suggest_addresses("Bobigny", limit=6)
    assert len(ban_hits) >= 2
    assert ban_hits[0].source == "ban"
    assert ban_hits[0].code_postal == "93000"
    assert ban_hits[0].commune == "Bobigny"

    # Empty query returns curated 93 catalogue directly without hitting BAN
    default_hits = await gateway.suggest_addresses("", limit=8)
    assert len(default_hits) == 8
    assert all(item.source == "catalogue_93" for item in default_hits)

    # Fallback when BAN fails or times out
    def _error_transport(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    offline_gw = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(_error_transport))
    )
    offline_hits = await offline_gw.suggest_addresses("Saint-Denis", limit=5)
    assert len(offline_hits) >= 1
    assert offline_hits[0].source == "catalogue_93"
    assert "Saint-Denis" in offline_hits[0].label

    async with overridden_client(
        {
            get_routing_gateway: lambda: OsrmBanRoutingGateway(
                client_factory=lambda: httpx.AsyncClient(
                    transport=httpx.MockTransport(_ban_suggest_transport)
                )
            ),
        }
    ) as client:
        res_empty = await client.get("/api/v1/mobilite/adresses")
        assert res_empty.status_code == 200
        assert len(res_empty.json()["data"]) == 8

        res_query = await client.get("/api/v1/mobilite/adresses?q=Bobigny&limit=5")
        assert res_query.status_code == 200
        items = res_query.json()["data"]
        assert len(items) >= 2
        assert items[0]["label"] == "3 Esplanade Jean Moulin, 93000 Bobigny"
        assert items[0]["source"] == "ban"


@pytest.mark.asyncio
async def test_reverse_geocoding_ban_fallback_and_endpoint() -> None:
    def _ban_reverse_transport(request: httpx.Request) -> httpx.Response:
        if "api-adresse.data.gouv.fr/reverse" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "geometry": {"coordinates": [2.3574, 48.9362]},
                            "properties": {
                                "label": "12 Rue de la République, 93200 Saint-Denis",
                                "city": "Saint-Denis",
                                "postcode": "93200",
                                "context": "93, Seine-Saint-Denis, Île-de-France",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404)

    gateway = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(_ban_reverse_transport)
        )
    )
    resolved = await gateway.reverse_geocode(48.9362, 2.3574)
    assert resolved.label == "12 Rue de la République, 93200 Saint-Denis"
    assert resolved.source == "ban"

    # Second call exercises reverse cache
    cached = await gateway.reverse_geocode(48.93621, 2.35741)
    assert cached.label == resolved.label

    # Fallback on BAN error picks closest entry in 93 catalogue (Bobigny)
    def _failing_transport(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    offline_gw = OsrmBanRoutingGateway(
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(_failing_transport))
    )
    fallback_addr = await offline_gw.reverse_geocode(48.9086, 2.4452)
    assert fallback_addr.source == "catalogue_93"
    assert fallback_addr.commune == "Bobigny"

    async with overridden_client(
        {
            get_routing_gateway: lambda: OsrmBanRoutingGateway(
                client_factory=lambda: httpx.AsyncClient(
                    transport=httpx.MockTransport(_ban_reverse_transport)
                )
            ),
        }
    ) as client:
        res = await client.get("/api/v1/mobilite/adresses/reverse?lat=48.9362&lon=2.3574")
        assert res.status_code == 200
        assert res.json()["data"]["commune"] == "Saint-Denis"

        bad = await client.get("/api/v1/mobilite/adresses/reverse?lat=95.0&lon=2.35")
        assert bad.status_code == 422


@pytest.mark.asyncio
async def test_ride_tracking_hub_publish_and_overflow() -> None:
    hub = RideTrackingHub()
    queue = hub.subscribe(trajet_id=42, maxsize=2)
    assert hub.subscriber_count(42) == 1

    snap1 = TrajetSuiviLiveRead(
        id_trajet=42,
        statut_trajet=StatutTrajet.CONFIRMEE,
        latitude=48.93,
        longitude=2.35,
        distance_restante_km=5.0,
        eta_minutes=12,
        progression_pct=15,
        source_position="gps_chauffeur",
        updated_at=datetime.now(),
    )
    snap2 = snap1.model_copy(update={"progression_pct": 40})
    snap3 = snap1.model_copy(update={"progression_pct": 80})

    hub.publish(snap1)
    hub.publish(snap2)
    hub.publish(snap3)

    first = queue.get_nowait()
    second = queue.get_nowait()
    assert [first.progression_pct, second.progression_pct] == [40, 80]

    hub.unsubscribe(42, queue)
    assert hub.subscriber_count(42) == 0


@pytest.mark.asyncio
async def test_live_ride_tracking_endpoints_rbac_and_sse_stream() -> None:
    mem_repo = InMemoryMobiliteTransportRepository()
    user_repo = InMemoryUserRepository()
    demarche_repo = InMemoryDemarcheRepository()
    hub = RideTrackingHub()

    usager = await _register_user(
        user_repo, "usager-live@example.com", "Nadia", "Belaid", TypeProfil.USAGER
    )
    other_usager = await _register_user(
        user_repo, "other-live@example.com", "Paul", "Morel", TypeProfil.USAGER
    )
    chauffeur = await _register_user(
        user_repo, "chauffeur-live@example.com", "Moussa", "Diallo", TypeProfil.CHAUFFEUR
    )
    user_holder: dict[str, UserRead] = {"user": usager}

    async with overridden_client(
        {
            get_mobilite_transport_repository: lambda: mem_repo,
            get_user_repository: lambda: user_repo,
            get_demarche_repository: lambda: demarche_repo,
            get_routing_gateway: lambda: DeterministicRoutingFallback(),
            get_ride_tracking_hub: lambda: hub,
            get_current_user: lambda: user_holder["user"],
        }
    ) as client:
        created_res = await client.post("/api/v1/mobilite/trajets", json=_trajet_payload())
        assert created_res.status_code == 201
        trajet_id = created_res.json()["data"]["id_trajet"]

        # Unassigned driver cannot push position before accepting
        user_holder["user"] = chauffeur
        early_pos = await client.post(
            f"/api/v1/mobilite/trajets/{trajet_id}/position",
            json={"latitude": 48.936, "longitude": 2.357},
        )
        assert early_pos.status_code == 403

        # Accept & start ride
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/accepter")
        ).status_code == 200
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/demarrer")
        ).status_code == 200

        # Usager forbidden from pushing GPS position; unrelated user forbidden from reading live
        user_holder["user"] = usager
        assert (
            await client.post(
                f"/api/v1/mobilite/trajets/{trajet_id}/position",
                json={"latitude": 48.92, "longitude": 2.40},
            )
        ).status_code == 403

        user_holder["user"] = other_usager
        assert (await client.get(f"/api/v1/mobilite/trajets/{trajet_id}/suivi")).status_code == 403
        assert (
            await client.get(f"/api/v1/mobilite/trajets/{trajet_id}/suivi/stream?max_events=1")
        ).status_code == 403

        # Invalid coordinates rejected
        user_holder["user"] = chauffeur
        assert (
            await client.post(
                f"/api/v1/mobilite/trajets/{trajet_id}/position",
                json={"latitude": 200.0, "longitude": 2.40},
            )
        ).status_code == 422

        # Driver pushes live GPS position
        pos_res = await client.post(
            f"/api/v1/mobilite/trajets/{trajet_id}/position",
            json={"latitude": 48.922, "longitude": 2.401, "heading": 95.0, "speed_kmh": 32.0},
        )
        assert pos_res.status_code == 200
        snap = pos_res.json()["data"]
        assert snap["source_position"] == "gps_chauffeur"
        assert snap["latitude"] == 48.922
        assert snap["statut_trajet"] == "en_cours"

        # Usager reads REST snapshot & SSE stream (initial + live push)
        user_holder["user"] = usager
        suivi_res = await client.get(f"/api/v1/mobilite/trajets/{trajet_id}/suivi")
        assert suivi_res.status_code == 200
        assert suivi_res.json()["data"]["latitude"] == 48.922

        async def _push_update_soon() -> None:
            while hub.subscriber_count(trajet_id) == 0:
                await asyncio.sleep(0.01)
            await MobiliteTransportService(
                repository=mem_repo,
                routing_gateway=DeterministicRoutingFallback(),
                user_repository=user_repo,
                demarche_repository=demarche_repo,
                tracking_hub=hub,
            ).update_trajet_position(
                trajet_id,
                PositionChauffeurUpdate(latitude=48.912, longitude=2.435, speed_kmh=30.0),
                chauffeur,
            )

        pusher = asyncio.create_task(_push_update_soon())
        async with client.stream(
            "GET",
            f"/api/v1/mobilite/trajets/{trajet_id}/suivi/stream?max_events=2",
        ) as stream_resp:
            assert stream_resp.status_code == 200
            assert stream_resp.headers["content-type"].startswith("text/event-stream")
            body = (await stream_resp.aread()).decode("utf-8")
        await pusher

        data_lines = [line[6:] for line in body.splitlines() if line.startswith("data: ")]
        assert len(data_lines) == 2
        assert json.loads(data_lines[0])["latitude"] == 48.922
        assert json.loads(data_lines[1])["latitude"] == 48.912

        # Finish ride -> clears live GPS and refuses further GPS pushes (409)
        user_holder["user"] = chauffeur
        assert (
            await client.post(f"/api/v1/mobilite/chauffeur/courses/{trajet_id}/terminer")
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/mobilite/trajets/{trajet_id}/position",
                json={"latitude": 48.908, "longitude": 2.445},
            )
        ).status_code == 409

        # Unknown ride returns 404
        assert (await client.get("/api/v1/mobilite/trajets/999999/suivi")).status_code == 404
