from datetime import UTC, datetime

from app.core.exceptions import ForbiddenException, NotFoundException
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.mobilite_catalog_repository import IMobiliteCatalogRepository
from app.repositories.routing_gateway import IRoutingGateway
from app.schemas.demarche import DemarcheCreate, StatutDemarche, TypeDemarche
from app.schemas.mobilite_catalog import (
    DiagnosticMobiliteCreate,
    DiagnosticMobiliteRead,
    DispositifMobiliteCreate,
    DispositifMobiliteFilters,
    DispositifMobiliteRead,
    NiveauFrein,
    PointMobiliteCreate,
    PointMobiliteFilters,
    PointMobiliteModerationDecision,
    PointMobiliteProposalCreate,
    PointMobiliteRead,
    SolutionRecommandee,
    StatutInsertionDiagnostic,
    StatutValidationPoint,
)
from app.schemas.mobilite_transport import ItineraireRead
from app.schemas.user import TypeProfil, UserRead

_PUBLISHER_PROFILES = frozenset({TypeProfil.ADMIN, TypeProfil.PARTENAIRE, TypeProfil.MODERATEUR})
_MODERATOR_ROLES = frozenset({TypeProfil.ADMIN, TypeProfil.MODERATEUR})


def _collect_freins(
    diag_in: DiagnosticMobiliteCreate,
    itineraire: ItineraireRead,
) -> tuple[int, list[str]]:
    freins: list[str] = []
    score = 0
    if itineraire.distance_km > 12.0:
        score += 2
        freins.append(
            f"Formation excentrée à {itineraire.distance_km:.1f} km "
            f"(~{itineraire.duree_minutes} min de trajet)."
        )
    elif itineraire.distance_km > 6.0:
        score += 1
        freins.append(
            f"Distance modérée vers le lieu de formation ({itineraire.distance_km:.1f} km)."
        )
    if diag_in.horaires_decales:
        score += 2
        freins.append("Horaires décalés (tôt le matin ou tard le soir) avec transports limités.")
    if diag_in.besoin_pmr:
        score += 2
        freins.append("Besoin d'accessibilité PMR / accompagnement adapté sur le trajet.")
    if not diag_in.vehicule_personnel:
        score += 1
        freins.append("Absence de véhicule personnel pour rejoindre la zone de formation.")
    if not diag_in.permis_b:
        score += 1
        freins.append("Permis B non détenu : accès limité aux zones industrielles peu desservies.")
    if not freins:
        freins.append("Trajet accessible avec les solutions de transport actuelles.")
    return score, freins


def _collect_solutions(
    diag_in: DiagnosticMobiliteCreate,
    itineraire: ItineraireRead,
) -> list[SolutionRecommandee]:
    solutions: list[SolutionRecommandee] = []
    if not diag_in.vehicule_personnel:
        if diag_in.horaires_decales or diag_in.besoin_pmr or itineraire.distance_km > 10.0:
            solutions.append(
                SolutionRecommandee(
                    categorie="transport_solidaire",
                    titre="Réserver un chauffeur solidaire INGECO",
                    description=(
                        "Trajet porte-à-porte avec prise en charge par bon transport "
                        "pour vos déplacements de formation."
                    ),
                    priorite=1,
                )
            )
    else:
        solutions.append(
            SolutionRecommandee(
                categorie="garage_solidaire",
                titre="Entretien à tarif social en garage solidaire 93",
                description=(
                    "Sécurisez votre véhicule avant le début de la formation (-50 % sur "
                    "la main-d'œuvre)."
                ),
                priorite=2,
            )
        )
    if not diag_in.permis_b:
        solutions.append(
            SolutionRecommandee(
                categorie="aide_permis",
                titre="Mobiliser une aide régionale ou France Travail au permis B",
                description=(
                    "Jusqu'à 1 300 € avec le Chèque Permis Île-de-France ou l'aide à la "
                    "mobilité France Travail."
                ),
                priorite=2,
            )
        )
    if diag_in.statut_insertion in (
        StatutInsertionDiagnostic.RSA_ASS,
        StatutInsertionDiagnostic.JEUNE_16_25,
        StatutInsertionDiagnostic.DEMANDEUR_EMPLOI,
    ):
        solutions.append(
            SolutionRecommandee(
                categorie="aide_transport",
                titre="Activer Navigo Solidarité (-75 % à gratuité)",
                description=(
                    "Réduction immédiate sur vos trajets en RER, métro, tramway et bus "
                    "en Île-de-France."
                ),
                priorite=1,
            )
        )
    if diag_in.permis_b and not diag_in.vehicule_personnel and itineraire.distance_km > 8.0:
        solutions.append(
            SolutionRecommandee(
                categorie="microcredit_vehicule",
                titre="Microcrédit mobilité Adie / Location sociale 4 €/jour",
                description=(
                    "Financement ou prêt de véhicule adapté pendant la durée de votre "
                    "formation ou période d'essai."
                ),
                priorite=3,
            )
        )
    solutions.sort(key=lambda s: s.priorite)
    return solutions


def _analyze_barriers(
    diag_in: DiagnosticMobiliteCreate,
    itineraire: ItineraireRead,
) -> tuple[NiveauFrein, list[str], list[SolutionRecommandee]]:
    score, freins = _collect_freins(diag_in, itineraire)
    solutions = _collect_solutions(diag_in, itineraire)
    if score >= 5:
        niveau = NiveauFrein.ELEVE
    elif score >= 3:
        niveau = NiveauFrein.MODERE
    else:
        niveau = NiveauFrein.FAIBLE
    return niveau, freins, solutions


class MobiliteCatalogService:
    """Use cases for mobility points, solidarity devices, and personalized diagnostics."""

    def __init__(
        self,
        repository: IMobiliteCatalogRepository,
        routing_gateway: IRoutingGateway,
        demarche_repository: IDemarcheRepository | None = None,
    ) -> None:
        self._repo = repository
        self._routing = routing_gateway
        self._demarches = demarche_repository

    async def list_points(
        self, filters: PointMobiliteFilters | None = None
    ) -> list[PointMobiliteRead]:
        f = filters or PointMobiliteFilters()
        needle = f.search.strip().lower() if f.search else ""
        commune_filter = f.commune.strip().lower() if f.commune else ""
        points = await self._repo.list_points()
        return [
            p
            for p in points
            if p.statut_validation == StatutValidationPoint.VALIDE
            and (f.categorie is None or p.categorie == f.categorie)
            and (f.accessible_pmr is None or p.accessible_pmr == f.accessible_pmr)
            and (not commune_filter or commune_filter in p.commune.lower())
            and (not needle or needle in f"{p.nom} {p.description} {p.adresse} {p.commune}".lower())
        ]

    async def create_point(
        self, point_in: PointMobiliteCreate, current_user: UserRead
    ) -> PointMobiliteRead:
        if current_user.type_profil not in _PUBLISHER_PROFILES:
            raise ForbiddenException(
                "Seuls les partenaires, modérateurs et administrateurs peuvent publier directement "
                "un point mobilité."
            )
        return await self._repo.create_point(
            point_in,
            created_by=current_user.id_utilisateur,
            statut_validation=StatutValidationPoint.VALIDE,
        )

    async def propose_point(
        self, proposal_in: PointMobiliteProposalCreate, current_user: UserRead
    ) -> PointMobiliteRead:
        lat = proposal_in.latitude
        lon = proposal_in.longitude
        if lat is None or lon is None:
            suggestions = await self._routing.suggest_addresses(
                f"{proposal_in.adresse}, {proposal_in.code_postal} {proposal_in.commune}",
                limit=1,
            )
            if not suggestions:
                suggestions = await self._routing.suggest_addresses(proposal_in.commune, limit=1)
            if suggestions:
                lat = suggestions[0].latitude
                lon = suggestions[0].longitude
            else:
                lat, lon = 48.915, 2.435

        point_in = PointMobiliteCreate(
            nom=proposal_in.nom,
            categorie=proposal_in.categorie,
            description=proposal_in.description,
            adresse=proposal_in.adresse,
            commune=proposal_in.commune,
            code_postal=proposal_in.code_postal,
            latitude=lat,
            longitude=lon,
            accessible_pmr=proposal_in.accessible_pmr,
            horaires=proposal_in.horaires,
            lien_externe=proposal_in.lien_externe,
        )
        return await self._repo.create_point(
            point_in,
            created_by=current_user.id_utilisateur,
            statut_validation=StatutValidationPoint.EN_ATTENTE,
        )

    async def list_my_proposed_points(self, current_user: UserRead) -> list[PointMobiliteRead]:
        return await self._repo.list_points_by_user(current_user.id_utilisateur)

    async def list_points_for_moderation(
        self,
        current_user: UserRead,
        statut: StatutValidationPoint | None = None,
    ) -> list[PointMobiliteRead]:
        if current_user.type_profil not in _MODERATOR_ROLES:
            raise ForbiddenException(
                "La modération des points d'intérêt est réservée aux modérateurs et "
                "administrateurs."
            )
        points = await self._repo.list_points()
        if statut is not None:
            points = [p for p in points if p.statut_validation == statut]
        return sorted(points, key=lambda p: p.id_point, reverse=True)

    async def moderate_point(
        self,
        point_id: int,
        decision: PointMobiliteModerationDecision,
        current_user: UserRead,
    ) -> PointMobiliteRead:
        if current_user.type_profil not in _MODERATOR_ROLES:
            raise ForbiddenException(
                "La validation ou le refus d'un point d'intérêt est réservé aux modérateurs "
                "et administrateurs."
            )
        updated = await self._repo.moderate_point(
            point_id,
            decision.statut_validation,
            decision.motif_moderation,
        )
        if updated is None:
            raise NotFoundException(f"Point d'intérêt '{point_id}' introuvable.")
        return updated

    async def delete_point(self, point_id: int, current_user: UserRead) -> None:
        if current_user.type_profil not in _MODERATOR_ROLES:
            raise ForbiddenException(
                "La suppression d'un point d'intérêt est réservée aux modérateurs et "
                "administrateurs."
            )
        deleted = await self._repo.delete_point(point_id)
        if not deleted:
            raise NotFoundException(f"Point d'intérêt '{point_id}' introuvable.")

    async def list_dispositifs(
        self, filters: DispositifMobiliteFilters | None = None
    ) -> list[DispositifMobiliteRead]:
        f = filters or DispositifMobiliteFilters()
        needle = f.search.strip().lower() if f.search else ""
        dispositifs = await self._repo.list_dispositifs()
        return [
            d
            for d in dispositifs
            if (f.type_dispositif is None or d.type_dispositif == f.type_dispositif)
            and (
                not needle
                or needle
                in f"{d.titre} {d.organisme} {d.description} {d.criteres_eligibilite}".lower()
            )
        ]

    async def create_dispositif(
        self, dispositif_in: DispositifMobiliteCreate, current_user: UserRead
    ) -> DispositifMobiliteRead:
        if current_user.type_profil not in _PUBLISHER_PROFILES:
            raise ForbiddenException(
                "Seuls les partenaires et administrateurs peuvent publier un dispositif."
            )
        return await self._repo.create_dispositif(
            dispositif_in, created_by=current_user.id_utilisateur
        )

    async def evaluer_diagnostic(
        self,
        diag_in: DiagnosticMobiliteCreate,
        current_user: UserRead | None,
    ) -> DiagnosticMobiliteRead:
        itineraire = await self._routing.compute_route(
            diag_in.adresse_depart,
            diag_in.adresse_destination_formation,
        )
        niveau, freins, solutions = _analyze_barriers(diag_in, itineraire)
        diagnostic = DiagnosticMobiliteRead(
            id_diagnostic=0,
            id_utilisateur=current_user.id_utilisateur if current_user is not None else None,
            date_diagnostic=datetime.now(UTC),
            adresse_depart=diag_in.adresse_depart,
            adresse_destination_formation=diag_in.adresse_destination_formation,
            intitule_formation=diag_in.intitule_formation,
            horaires_decales=diag_in.horaires_decales,
            permis_b=diag_in.permis_b,
            vehicule_personnel=diag_in.vehicule_personnel,
            besoin_pmr=diag_in.besoin_pmr,
            statut_insertion=diag_in.statut_insertion,
            itineraire=itineraire,
            niveau_frein=niveau,
            freins_identifies=freins,
            solutions_recommandees=solutions,
        )
        if current_user is None:
            return diagnostic

        saved = await self._repo.save_diagnostic(diagnostic)
        if self._demarches is not None:
            demarche = await self._demarches.create(
                current_user.id_utilisateur,
                DemarcheCreate(
                    type_demarche=TypeDemarche.DIAGNOSTIC_MOBILITE,
                    reference_id=saved.id_diagnostic,
                ),
            )
            await self._demarches.update_status(demarche.id_demarche, StatutDemarche.VALIDEE)
        return saved

    async def list_mes_diagnostics(self, current_user: UserRead) -> list[DiagnosticMobiliteRead]:
        return await self._repo.list_diagnostics_by_user(current_user.id_utilisateur)
