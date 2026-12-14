from app.repositories.mobilite_catalog_repository import IMobiliteCatalogRepository
from app.schemas.mobilite_catalog import (
    CategoriePointMobilite,
    DiagnosticMobiliteRead,
    DispositifMobiliteCreate,
    DispositifMobiliteRead,
    PointMobiliteCreate,
    PointMobiliteRead,
    StatutValidationPoint,
    TypeDispositifMobilite,
)


def _seed_points() -> list[PointMobiliteCreate]:
    return [
        PointMobiliteCreate(
            nom="Pôle RER D / Transilien H — Gare de Saint-Denis",
            categorie=CategoriePointMobilite.TRANSPORT_COMMUN,
            description=(
                "Correspondance RER D, Transilien H, Tramway T1 et T8 vers Paris Nord, "
                "Épinay et Bobigny."
            ),
            adresse="Place du Caquet",
            commune="Saint-Denis",
            code_postal="93200",
            latitude=48.9355,
            longitude=2.3458,
            accessible_pmr=True,
            horaires="05h00 - 01h00",
            lien_externe="https://www.iledefrance-mobilites.fr",
        ),
        PointMobiliteCreate(
            nom="Pôle Tram T1 / Métro 5 — Bobigny Pablo Picasso",
            categorie=CategoriePointMobilite.TRANSPORT_COMMUN,
            description=(
                "Nœud majeur du 93 reliant la ligne 5, le Tramway T1 et les lignes de bus "
                "vers Bondy, Drancy et Aulnay."
            ),
            adresse="Place Pablo Picasso",
            commune="Bobigny",
            code_postal="93000",
            latitude=48.9064,
            longitude=2.4497,
            accessible_pmr=True,
            horaires="05h30 - 01h15",
            lien_externe="https://www.iledefrance-mobilites.fr",
        ),
        PointMobiliteCreate(
            nom="Station Vélib' Métropole — Basilique de Saint-Denis",
            categorie=CategoriePointMobilite.VELO_PARTAGE,
            description=(
                "28 bornettes avec vélos mécaniques et vélos à assistance électrique (VAE) "
                "à tarif solidaire."
            ),
            adresse="2 Rue de la République",
            commune="Saint-Denis",
            code_postal="93200",
            latitude=48.9365,
            longitude=2.3596,
            accessible_pmr=False,
            horaires="24h/24",
            lien_externe="https://www.velib-metropole.fr",
        ),
        PointMobiliteCreate(
            nom="Station Vélib' & Parking Vélo — Mairie de Montreuil",
            categorie=CategoriePointMobilite.VELO_PARTAGE,
            description=(
                "Vélos partagés et consigne sécurisée Véligo Location connectée au Métro 9."
            ),
            adresse="Place Jean Jaurès",
            commune="Montreuil",
            code_postal="93100",
            latitude=48.8623,
            longitude=2.4414,
            accessible_pmr=False,
            horaires="24h/24",
            lien_externe="https://www.velib-metropole.fr",
        ),
        PointMobiliteCreate(
            nom="Guichet Navigo Solidarité & Agence France Travail Aubervilliers",
            categorie=CategoriePointMobilite.AIDE_NAVIGO,
            description=(
                "Accompagnement pour activer la réduction Tarification Solidarité Transport "
                "(75 % à gratuité) et les bons mobilité."
            ),
            adresse="14 Rue des Cités",
            commune="Aubervilliers",
            code_postal="93300",
            latitude=48.9128,
            longitude=2.3879,
            accessible_pmr=True,
            horaires="Lun-Ven 09h00 - 17h00",
            lien_externe="https://www.solidaritetransport.fr",
        ),
        PointMobiliteCreate(
            nom="Garage Solidaire Plaine & Mobilité 93",
            categorie=CategoriePointMobilite.GARAGE_SOLIDAIRE,
            description=(
                "Réparation et entretien à prix coûtant (-50 % sur la main-d'œuvre) et "
                "location de véhicules d'insertion à 4 €/jour."
            ),
            adresse="45 Avenue de Stalingrad",
            commune="Stains",
            code_postal="93240",
            latitude=48.9532,
            longitude=2.3811,
            accessible_pmr=True,
            horaires="Lun-Ven 08h30 - 18h00",
            lien_externe="https://www.seinesaintdenis.fr",
        ),
        PointMobiliteCreate(
            nom="Garage Solidaire Est Ensemble — Bondy",
            categorie=CategoriePointMobilite.GARAGE_SOLIDAIRE,
            description=(
                "Diagnostic mécanique gratuit pour les demandeurs d'emploi, révision et "
                "mise à disposition de scooters pour accéder aux zones industrielles."
            ),
            adresse="18 Route de Villemomble",
            commune="Bondy",
            code_postal="93140",
            latitude=48.8982,
            longitude=2.4876,
            accessible_pmr=True,
            horaires="Lun-Sam 09h00 - 17h30",
        ),
        PointMobiliteCreate(
            nom="Auto-École Solidaire & Plateforme Mobilité Aulnay",
            categorie=CategoriePointMobilite.AUTO_ECOLE_SOLIDAIRE,
            description=(
                "Préparation au code et à la conduite à tarif social avec montage des dossiers "
                "d'aides régionales et CPF."
            ),
            adresse="8 Boulevard de Strasbourg",
            commune="Aulnay-sous-Bois",
            code_postal="93600",
            latitude=48.9324,
            longitude=2.4961,
            accessible_pmr=True,
            horaires="Mar-Sam 09h30 - 18h30",
        ),
    ]


def _seed_dispositifs() -> list[DispositifMobiliteCreate]:
    return [
        DispositifMobiliteCreate(
            titre="Tarification Solidarité Transport (Navigo Solidarité 75 % / Gratuité)",
            type_dispositif=TypeDispositifMobilite.AIDE_TRANSPORT,
            organisme="Île-de-France Mobilités",
            description=(
                "Réduction de 75 % sur les abonnements Navigo Mois/Semaine, voire gratuité "
                "totale pour les bénéficiaires du RSA ou de l'ASS."
            ),
            criteres_eligibilite=(
                "Résider en Île-de-France et bénéficier de la Complémentaire Santé Solidaire "
                "(CSS), du RSA ou de l'ASS."
            ),
            montant_aide="75 % de réduction à 100 % gratuit",
            etapes_demande=[
                "Vérifier son attestation CSS, RSA ou ASS.",
                "Créer son dossier sur solidaritetransport.fr ou en guichet INGECO.",
                "Charger le forfait réduit sur son passe Navigo en borne RATP/SNCF.",
            ],
            lien_externe="https://www.solidaritetransport.fr",
            communes_couvertes=["Tout le département 93"],
        ),
        DispositifMobiliteCreate(
            titre="Chèque & Aide Régionale au Permis de Conduire (Jeunes 18-25 ans)",
            type_dispositif=TypeDispositifMobilite.AIDE_PERMIS,
            organisme="Région Île-de-France & Missions Locales 93",
            description=(
                "Aide financière directe versée à l'auto-école partenaire pour financer le "
                "permis B des jeunes en insertion professionnelle."
            ),
            criteres_eligibilite=(
                "Avoir entre 18 et 25 ans, être inscrit en Mission Locale ou en formation "
                "professionnelle, sans ressources suffisantes."
            ),
            montant_aide="Jusqu'à 1 300 €",
            etapes_demande=[
                "Choisir une auto-école labellisée ou solidaire.",
                "Demander un devis et valider le projet avec son conseiller Mission Locale.",
                "Déposer la demande sur mesdemarches.iledefrance.fr.",
            ],
            lien_externe="https://www.iledefrance.fr",
            communes_couvertes=["Tout le département 93"],
        ),
        DispositifMobiliteCreate(
            titre="Aide à la Mobilité & Permis France Travail",
            type_dispositif=TypeDispositifMobilite.AIDE_PERMIS,
            organisme="France Travail Seine-Saint-Denis",
            description=(
                "Financement des frais de déplacement vers une formation ou une reprise "
                "d'emploi, ainsi que du permis B lorsque la zone est mal desservie."
            ),
            criteres_eligibilite=(
                "Être demandeur d'emploi inscrit en catégorie A/B/C et suivre une formation "
                "ou justifier d'une promesse d'embauche."
            ),
            montant_aide="Jusqu'à 1 200 € (permis) / 5 200 €/an (déplacements)",
            etapes_demande=[
                "Compléter le diagnostic mobilité sur INGECO CONNECT.",
                "Transmettre l'attestation de formation à son conseiller France Travail.",
                "Signer l'accord de prise en charge avant le démarrage de la formation.",
            ],
            lien_externe="https://www.francetravail.fr",
            communes_couvertes=["Tout le département 93"],
        ),
        DispositifMobiliteCreate(
            titre="Microcrédit Mobilité Solidaire (Véhicule & Deux-Roues)",
            type_dispositif=TypeDispositifMobilite.MICROCREDIT_VEHICULE,
            organisme="Adie & Plateforme Mobilité 93",
            description=(
                "Prêt solidaire à taux réduit pour acheter un véhicule fiable, un vélo "
                "cargo/électrique ou réparer sa voiture pour travailler."
            ),
            criteres_eligibilite=(
                "Personnes exclues du crédit bancaire classique ayant un besoin avéré de "
                "mobilité pour l'emploi ou une formation."
            ),
            montant_aide="De 500 € à 12 000 € (remboursement adapté)",
            etapes_demande=[
                "Réaliser un diagnostic mobilité avec un référent INGECO.",
                "Monter le budget avec un conseiller Adie de Seine-Saint-Denis.",
                "Recevoir les fonds sous 10 jours après validation du devis garage.",
            ],
            lien_externe="https://www.adie.org",
            communes_couvertes=["Montreuil", "Saint-Denis", "Bobigny", "Aulnay-sous-Bois"],
        ),
        DispositifMobiliteCreate(
            titre="Réseau des Garages Solidaires & Location Sociale 93",
            type_dispositif=TypeDispositifMobilite.GARAGE_SOLIDAIRE,
            organisme="Réseau Mobilité Solidaire 93",
            description=(
                "Entretien automobile à tarif social (main-d'œuvre divisée par deux) et "
                "location temporaire de voiture ou scooter pendant une période d'essai."
            ),
            criteres_eligibilite=(
                "Quotient familial modeste, demandeur d'emploi, salarié en insertion ou "
                "apprenti du 93."
            ),
            montant_aide="Main-d'œuvre -50 % / Location dès 4 €/jour",
            etapes_demande=[
                "Repérer le garage le plus proche sur la cartographie INGECO.",
                "Présenter un justificatif de situation (attestation France Travail / RSA).",
                "Prendre rendez-vous pour un devis solidaire ou un prêt de véhicule.",
            ],
            communes_couvertes=["Stains", "Bondy", "Sevran", "Saint-Denis"],
        ),
    ]


class InMemoryMobiliteCatalogRepository(IMobiliteCatalogRepository):
    """In-memory adapter for mobility points, solidarity devices, and diagnostics."""

    def __init__(self, *, seed: bool = True) -> None:
        self._points: dict[int, PointMobiliteRead] = {}
        self._next_point_id = 1
        self._dispositifs: dict[int, DispositifMobiliteRead] = {}
        self._next_dispositif_id = 1
        self._diagnostics: dict[int, DiagnosticMobiliteRead] = {}
        self._next_diagnostic_id = 1

        if seed:
            for pt in _seed_points():
                self._store_point(pt, created_by=1)
            for disp in _seed_dispositifs():
                self._store_dispositif(disp, created_by=1)

    def _store_point(
        self,
        point_in: PointMobiliteCreate,
        created_by: int,
        statut_validation: StatutValidationPoint = StatutValidationPoint.VALIDE,
    ) -> PointMobiliteRead:
        point_id = self._next_point_id
        self._next_point_id += 1
        record = PointMobiliteRead(
            id_point=point_id,
            created_by=created_by,
            statut_validation=statut_validation,
            motif_moderation=None,
            **point_in.model_dump(),
        )
        self._points[point_id] = record
        return record

    def _store_dispositif(
        self, dispositif_in: DispositifMobiliteCreate, created_by: int
    ) -> DispositifMobiliteRead:
        disp_id = self._next_dispositif_id
        self._next_dispositif_id += 1
        record = DispositifMobiliteRead(
            id_dispositif=disp_id,
            created_by=created_by,
            **dispositif_in.model_dump(),
        )
        self._dispositifs[disp_id] = record
        return record

    async def list_points(self) -> list[PointMobiliteRead]:
        return sorted(self._points.values(), key=lambda p: p.id_point)

    async def create_point(
        self,
        point_in: PointMobiliteCreate,
        created_by: int,
        statut_validation: StatutValidationPoint = StatutValidationPoint.VALIDE,
    ) -> PointMobiliteRead:
        return self._store_point(
            point_in,
            created_by=created_by,
            statut_validation=statut_validation,
        )

    async def list_points_by_user(self, user_id: int) -> list[PointMobiliteRead]:
        items = [p for p in self._points.values() if p.created_by == user_id]
        return sorted(items, key=lambda p: p.id_point, reverse=True)

    async def moderate_point(
        self,
        point_id: int,
        statut_validation: StatutValidationPoint,
        motif_moderation: str | None = None,
    ) -> PointMobiliteRead | None:
        existing = self._points.get(point_id)
        if existing is None:
            return None
        updated = existing.model_copy(
            update={
                "statut_validation": statut_validation,
                "motif_moderation": motif_moderation,
            }
        )
        self._points[point_id] = updated
        return updated

    async def delete_point(self, point_id: int) -> bool:
        return self._points.pop(point_id, None) is not None

    async def list_dispositifs(self) -> list[DispositifMobiliteRead]:
        return sorted(self._dispositifs.values(), key=lambda d: d.id_dispositif)

    async def create_dispositif(
        self, dispositif_in: DispositifMobiliteCreate, created_by: int
    ) -> DispositifMobiliteRead:
        return self._store_dispositif(dispositif_in, created_by=created_by)

    async def save_diagnostic(self, diagnostic: DiagnosticMobiliteRead) -> DiagnosticMobiliteRead:
        diag_id = self._next_diagnostic_id
        self._next_diagnostic_id += 1
        saved = diagnostic.model_copy(update={"id_diagnostic": diag_id})
        self._diagnostics[diag_id] = saved
        return saved

    async def list_diagnostics_by_user(self, user_id: int) -> list[DiagnosticMobiliteRead]:
        items = [d for d in self._diagnostics.values() if d.id_utilisateur == user_id]
        return sorted(items, key=lambda d: (d.date_diagnostic, d.id_diagnostic), reverse=True)


_global_mobilite_catalog_repo = InMemoryMobiliteCatalogRepository()


def get_mobilite_catalog_repository() -> IMobiliteCatalogRepository:
    return _global_mobilite_catalog_repo
