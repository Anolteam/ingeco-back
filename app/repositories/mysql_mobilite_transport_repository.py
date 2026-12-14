from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.repositories.mobilite_transport_repository import (
    IMobiliteTransportRepository,
    build_trajet_read,
)
from app.repositories.mysql_base import MySQLRepositoryBase, parse_naive_datetime
from app.repositories.routing_gateway import build_local_fallback_route
from app.schemas.mobilite_transport import (
    BonTransportCreate,
    BonTransportRead,
    ChauffeurMobiliteProfilRead,
    ChauffeurMobiliteProfilUpdate,
    StatutActiviteChauffeur,
    StatutBonTransport,
    StatutTrajet,
    TrajetCreateData,
    TrajetReservationRead,
    TrajetUpdateData,
    VehiculeRead,
)

_CHAUFFEUR_COLUMNS = (
    "id_chauffeur",
    "num_permis",
    "num_carte_vtc",
    "en_insertion",
    "statut_activite",
    "id_vehicule",
    "immatriculation",
    "marque",
    "modele",
    "capacite",
    "adapte_pmr",
)

_BON_COLUMNS = (
    "id_bon",
    "code_bon",
    "montant_charge",
    "date_emission",
    "date_expiration",
    "statut",
    "id_structure",
    "id_usager",
    "nom_structure",
)

_TRAJET_COLUMNS = (
    "id_trajet",
    "canal_reservation",
    "adresse_depart",
    "adresse_arrivee",
    "date_heure_depart",
    "statut_trajet",
    "tarif_total",
    "reste_a_charger_usager",
    "note_evaluation",
    "id_usager",
    "id_chauffeur",
    "id_bon",
    "nom_usager",
    "nom_chauffeur",
    "code_bon_applique",
)

_SELECT_BON_SQL = (
    "SELECT b.id_bon, b.code_bon, b.montant_charge, b.date_emission, "
    "b.date_expiration, b.statut, b.id_structure, b.id_usager, s.nom_structure "
    "FROM BON_TRANSPORT b "
    "LEFT JOIN STRUCTURE_PARTENAIRE s ON s.id_structure = b.id_structure "
)

_SELECT_TRAJET_SQL = (
    "SELECT t.id_trajet, t.canal_reservation, t.adresse_depart, t.adresse_arrivee, "
    "t.date_heure_depart, t.statut_trajet, t.tarif_total, t.reste_a_charger_usager, "
    "t.note_evaluation, t.id_usager, t.id_chauffeur, t.id_bon, "
    "CONCAT(uu.prenom, ' ', uu.nom) AS nom_usager, "
    "CASE WHEN uc.id_utilisateur IS NOT NULL "
    "THEN CONCAT(uc.prenom, ' ', uc.nom) ELSE NULL END AS nom_chauffeur, "
    "b.code_bon AS code_bon_applique "
    "FROM TRAJET_RESERVATION t "
    "LEFT JOIN UTILISATEUR uu ON uu.id_utilisateur = t.id_usager "
    "LEFT JOIN UTILISATEUR uc ON uc.id_utilisateur = t.id_chauffeur "
    "LEFT JOIN BON_TRANSPORT b ON b.id_bon = t.id_bon "
)


def _row_to_dict(row: Any, columns: tuple[str, ...]) -> dict[str, Any]:
    return row if isinstance(row, dict) else dict(zip(columns, row, strict=True))


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "non", "standard", "no")
    return bool(value)


def _parse_date(raw: Any) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw:
        return date.fromisoformat(raw[:10])
    return date.today()


_LEGACY_STATUT_TRAJET: dict[str, StatutTrajet] = {
    "demande": StatutTrajet.EN_ATTENTE,
    "accepte": StatutTrajet.CONFIRMEE,
    "termine": StatutTrajet.TERMINEE,
    "annule": StatutTrajet.ANNULEE,
}

_STATUT_TRAJET_SQL_VALUES: dict[StatutTrajet, tuple[str, ...]] = {
    StatutTrajet.EN_ATTENTE: ("en_attente", "demande"),
    StatutTrajet.CONFIRMEE: ("confirmee", "accepte"),
    StatutTrajet.EN_COURS: ("en_cours",),
    StatutTrajet.TERMINEE: ("terminee", "termine"),
    StatutTrajet.ANNULEE: ("annulee", "annule"),
}


def _parse_statut_trajet(raw: Any) -> StatutTrajet:
    text = str(raw or "en_attente").strip().lower()
    if text in _LEGACY_STATUT_TRAJET:
        return _LEGACY_STATUT_TRAJET[text]
    try:
        return StatutTrajet(text)
    except ValueError:
        return StatutTrajet.EN_ATTENTE


def _parse_statut_bon(raw: Any) -> StatutBonTransport:
    try:
        return StatutBonTransport(str(raw or "actif").strip().lower())
    except ValueError:
        return StatutBonTransport.ACTIF


def _parse_statut_chauffeur(raw: Any) -> StatutActiviteChauffeur:
    text = str(raw or "disponible").strip().lower()
    if text in ("hors_service", "hors_ligne", "inactif", "indisponible"):
        return StatutActiviteChauffeur.HORS_SERVICE
    return StatutActiviteChauffeur.DISPONIBLE


def _append_trajet_filters(
    clauses: list[str],
    params: list[Any],
    *,
    date_depart: date | None,
    statut: StatutTrajet | None,
) -> None:
    if date_depart is not None:
        clauses.append("DATE(t.date_heure_depart) = %s")
        params.append(date_depart)
    if statut is not None:
        sql_vals = _STATUT_TRAJET_SQL_VALUES[statut]
        if len(sql_vals) == 1:
            clauses.append("t.statut_trajet = %s")
            params.append(sql_vals[0])
        else:
            placeholders = ", ".join(["%s"] * len(sql_vals))
            clauses.append(f"t.statut_trajet IN ({placeholders})")
            params.extend(sql_vals)


class MySQLMobiliteTransportRepository(MySQLRepositoryBase, IMobiliteTransportRepository):
    """MySQL adapter aligned with CHAUFFEUR, VEHICULE, CONDUIRE, BON_TRANSPORT, TRAJET."""

    def __init__(
        self,
        connection_factory: Callable[[], Any],
        meta_store: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(connection_factory)
        self._meta: dict[str, Any] = meta_store if meta_store is not None else {}

    def _zones(self) -> dict[int, str]:
        return self._meta.setdefault("zones", {})

    def _trajet_meta(self) -> dict[int, dict[str, Any]]:
        return self._meta.setdefault("trajets", {})

    def _refusals(self) -> dict[int, set[int]]:
        return self._meta.setdefault("refusals", {})

    async def get_chauffeur_profil(self, chauffeur_id: int) -> ChauffeurMobiliteProfilRead | None:
        raw = self._run_read(
            "SELECT c.id_chauffeur, c.num_permis, c.num_carte_vtc, c.en_insertion, "
            "c.statut_activite, v.id_vehicule, v.immatriculation, v.marque, v.modele, "
            "v.capacite, v.adapte_pmr "
            "FROM CHAUFFEUR c "
            "LEFT JOIN CONDUIRE cd ON cd.id_chauffeur = c.id_chauffeur "
            "LEFT JOIN VEHICULE v ON v.id_vehicule = cd.id_vehicule "
            "WHERE c.id_chauffeur = %s "
            "ORDER BY cd.date_debut_affectation DESC LIMIT 1",
            (chauffeur_id,),
            many=False,
        )
        if raw is None:
            return None
        row = _row_to_dict(raw, _CHAUFFEUR_COLUMNS)
        vehicule = (
            VehiculeRead(
                id_vehicule=int(row.get("id_vehicule") or 1),
                immatriculation=str(row["immatriculation"]),
                marque=str(row["marque"]),
                modele=str(row["modele"]),
                capacite=int(row.get("capacite") or 4),
                adapte_pmr=_coerce_bool(row.get("adapte_pmr")),
            )
            if row.get("immatriculation") is not None
            else None
        )
        return ChauffeurMobiliteProfilRead(
            id_chauffeur=int(row["id_chauffeur"]),
            num_permis=str(row["num_permis"]),
            num_carte_vtc=row.get("num_carte_vtc"),
            en_insertion=_coerce_bool(row.get("en_insertion")),
            statut_activite=_parse_statut_chauffeur(row.get("statut_activite")),
            zone_intervention=self._zones().get(chauffeur_id, "Seine-Saint-Denis (93)"),
            vehicule=vehicule,
        )

    async def upsert_chauffeur_profil(
        self,
        chauffeur_id: int,
        payload: ChauffeurMobiliteProfilUpdate,
        *,
        zone_default: str = "Seine-Saint-Denis (93)",
    ) -> ChauffeurMobiliteProfilRead:
        def _upsert(cursor: Any) -> int:
            cursor.execute(
                "INSERT INTO CHAUFFEUR "
                "(id_chauffeur, num_permis, num_carte_vtc, en_insertion, statut_activite) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "num_permis = VALUES(num_permis), num_carte_vtc = VALUES(num_carte_vtc), "
                "en_insertion = VALUES(en_insertion)",
                (
                    chauffeur_id,
                    payload.num_permis,
                    payload.num_carte_vtc,
                    "oui" if payload.en_insertion else "non",
                    StatutActiviteChauffeur.DISPONIBLE.value,
                ),
            )
            cursor.execute(
                "INSERT INTO VEHICULE (immatriculation, marque, modele, capacite, adapte_pmr) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE "
                "marque = VALUES(marque), modele = VALUES(modele), "
                "capacite = VALUES(capacite), adapte_pmr = VALUES(adapte_pmr)",
                (
                    payload.vehicule.immatriculation,
                    payload.vehicule.marque,
                    payload.vehicule.modele,
                    payload.vehicule.capacite,
                    "oui" if payload.vehicule.adapte_pmr else "non",
                ),
            )
            cursor.execute(
                "SELECT id_vehicule FROM VEHICULE WHERE immatriculation = %s LIMIT 1",
                (payload.vehicule.immatriculation,),
            )
            veh_row = cursor.fetchone()
            vehicule_id = (
                int(_row_to_dict(veh_row, ("id_vehicule",))["id_vehicule"])
                if veh_row is not None
                else int(cursor.lastrowid or 1)
            )
            cursor.execute(
                "INSERT INTO CONDUIRE (id_chauffeur, id_vehicule, date_debut_affectation) "
                "VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE date_debut_affectation = VALUES(date_debut_affectation)",
                (chauffeur_id, vehicule_id, date.today()),
            )
            return vehicule_id

        vehicule_id = self._run_write(_upsert)
        zone = payload.zone_intervention or zone_default
        self._zones()[chauffeur_id] = zone
        return ChauffeurMobiliteProfilRead(
            id_chauffeur=chauffeur_id,
            num_permis=payload.num_permis,
            num_carte_vtc=payload.num_carte_vtc,
            en_insertion=payload.en_insertion,
            statut_activite=StatutActiviteChauffeur.DISPONIBLE,
            zone_intervention=zone,
            vehicule=VehiculeRead(id_vehicule=vehicule_id, **payload.vehicule.model_dump()),
        )

    async def update_chauffeur_statut(
        self,
        chauffeur_id: int,
        statut_activite: StatutActiviteChauffeur,
    ) -> ChauffeurMobiliteProfilRead | None:
        def _update(cursor: Any) -> int:
            cursor.execute(
                "UPDATE CHAUFFEUR SET statut_activite = %s WHERE id_chauffeur = %s",
                (statut_activite.value, chauffeur_id),
            )
            return int(cursor.rowcount)

        if self._run_write(_update) == 0:
            return None
        return await self.get_chauffeur_profil(chauffeur_id)

    @staticmethod
    def _row_to_bon(raw: Any) -> BonTransportRead:
        row = _row_to_dict(raw, _BON_COLUMNS)
        return BonTransportRead(
            id_bon=int(row["id_bon"]),
            code_bon=str(row["code_bon"]),
            montant_charge=Decimal(str(row["montant_charge"])),
            date_emission=_parse_date(row.get("date_emission")),
            date_expiration=_parse_date(row.get("date_expiration")),
            statut=_parse_statut_bon(row.get("statut")),
            id_structure=int(row["id_structure"]),
            id_usager=int(row["id_usager"]),
            nom_structure=str(row.get("nom_structure") or "INGECO Territoires 93"),
        )

    async def list_bons_by_usager(self, usager_id: int) -> list[BonTransportRead]:
        rows = self._run_read(
            f"{_SELECT_BON_SQL}WHERE b.id_usager = %s ORDER BY b.id_bon DESC",
            (usager_id,),
            many=True,
        )
        return [self._row_to_bon(row) for row in rows]

    async def get_bon_by_code(self, code_bon: str) -> BonTransportRead | None:
        row = self._run_read(
            f"{_SELECT_BON_SQL}WHERE UPPER(b.code_bon) = UPPER(%s) LIMIT 1",
            (code_bon.strip(),),
            many=False,
        )
        return self._row_to_bon(row) if row is not None else None

    async def get_bon_by_id(self, bon_id: int) -> BonTransportRead | None:
        row = self._run_read(
            f"{_SELECT_BON_SQL}WHERE b.id_bon = %s LIMIT 1",
            (bon_id,),
            many=False,
        )
        return self._row_to_bon(row) if row is not None else None

    async def create_bon(
        self,
        bon_in: BonTransportCreate,
        code_bon: str,
    ) -> BonTransportRead:
        emission = date.today()

        def _insert(cursor: Any) -> tuple[int, int]:
            cursor.execute(
                "INSERT IGNORE INTO USAGER (id_usager, statut_prioritaire, besoin_pmr) "
                "VALUES (%s, 'standard', 'non')",
                (bon_in.id_usager,),
            )
            cursor.execute(
                "SELECT id_structure FROM STRUCTURE_PARTENAIRE ORDER BY id_structure ASC LIMIT 1"
            )
            existing_struct = cursor.fetchone()
            if existing_struct is not None:
                struct_id = int(_row_to_dict(existing_struct, ("id_structure",))["id_structure"])
            else:
                cursor.execute(
                    "INSERT INTO STRUCTURE_PARTENAIRE (nom_structure, type_structure) "
                    "VALUES (%s, 'association')",
                    (bon_in.nom_structure,),
                )
                struct_id = int(cursor.lastrowid or 1)
            cursor.execute(
                "INSERT INTO BON_TRANSPORT "
                "(code_bon, montant_charge, date_emission, date_expiration, statut, "
                "id_structure, id_usager) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    code_bon.strip().upper(),
                    bon_in.montant_charge,
                    emission,
                    bon_in.date_expiration,
                    StatutBonTransport.ACTIF.value,
                    struct_id,
                    bon_in.id_usager,
                ),
            )
            return int(cursor.lastrowid), struct_id

        bon_id, struct_id = self._run_write(_insert)
        return BonTransportRead(
            id_bon=bon_id,
            code_bon=code_bon.strip().upper(),
            montant_charge=bon_in.montant_charge,
            date_emission=emission,
            date_expiration=bon_in.date_expiration,
            statut=StatutBonTransport.ACTIF,
            id_structure=struct_id,
            id_usager=bon_in.id_usager,
            nom_structure=bon_in.nom_structure,
        )

    async def update_bon_statut(
        self,
        bon_id: int,
        statut: StatutBonTransport,
    ) -> BonTransportRead | None:
        def _update(cursor: Any) -> int:
            cursor.execute(
                "UPDATE BON_TRANSPORT SET statut = %s WHERE id_bon = %s",
                (statut.value, bon_id),
            )
            return int(cursor.rowcount)

        if self._run_write(_update) == 0:
            return None
        return await self.get_bon_by_id(bon_id)

    def _row_to_trajet(self, raw: Any) -> TrajetReservationRead:
        row = _row_to_dict(raw, _TRAJET_COLUMNS)
        trajet_id = int(row["id_trajet"])
        meta = self._trajet_meta().get(trajet_id, {})
        itineraire = meta.get("itineraire") or build_local_fallback_route(
            str(row["adresse_depart"]), str(row["adresse_arrivee"])
        )
        return TrajetReservationRead(
            id_trajet=trajet_id,
            canal_reservation=str(row.get("canal_reservation") or "web"),
            adresse_depart=str(row["adresse_depart"]),
            adresse_arrivee=str(row["adresse_arrivee"]),
            date_heure_depart=parse_naive_datetime(row["date_heure_depart"]) or datetime.now(),
            statut_trajet=_parse_statut_trajet(row.get("statut_trajet")),
            tarif_total=Decimal(str(row["tarif_total"])),
            reste_a_charger_usager=Decimal(str(row["reste_a_charger_usager"])),
            note_evaluation=(
                int(row["note_evaluation"]) if row.get("note_evaluation") is not None else None
            ),
            id_usager=int(row["id_usager"]),
            id_chauffeur=int(row["id_chauffeur"]) if row.get("id_chauffeur") is not None else None,
            id_bon=int(row["id_bon"]) if row.get("id_bon") is not None else None,
            besoin_pmr=bool(meta.get("besoin_pmr", False)),
            motif_deplacement=meta.get("motif_deplacement"),
            itineraire=itineraire,
            nom_usager=meta.get("nom_usager") or row.get("nom_usager"),
            nom_chauffeur=meta.get("nom_chauffeur") or row.get("nom_chauffeur"),
            vehicule_resume=meta.get("vehicule_resume"),
            code_bon_applique=meta.get("code_bon_applique") or row.get("code_bon_applique"),
            montant_bon_applique=Decimal(str(meta.get("montant_bon_applique", "0.00"))),
            notifications=list(meta.get("notifications", [])),
        )

    async def create_trajet(self, data: TrajetCreateData) -> TrajetReservationRead:
        def _insert(cursor: Any) -> int:
            cursor.execute(
                "INSERT IGNORE INTO USAGER (id_usager, statut_prioritaire, besoin_pmr) "
                "VALUES (%s, 'standard', %s)",
                (data.usager_id, "oui" if data.trajet_in.besoin_pmr else "non"),
            )
            cursor.execute(
                "INSERT INTO TRAJET_RESERVATION "
                "(canal_reservation, adresse_depart, adresse_arrivee, date_heure_depart, "
                "statut_trajet, tarif_total, reste_a_charger_usager, id_usager, id_bon) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    data.trajet_in.canal_reservation,
                    data.trajet_in.adresse_depart,
                    data.trajet_in.adresse_arrivee,
                    data.trajet_in.date_heure_depart,
                    StatutTrajet.EN_ATTENTE.value,
                    data.tarif_total,
                    data.reste_a_charger_usager,
                    data.usager_id,
                    data.id_bon,
                ),
            )
            return int(cursor.lastrowid)

        trajet_id = self._run_write(_insert)
        self._trajet_meta()[trajet_id] = {
            "besoin_pmr": data.trajet_in.besoin_pmr,
            "motif_deplacement": data.trajet_in.motif_deplacement,
            "itineraire": data.itineraire,
            "nom_usager": data.nom_usager,
            "code_bon_applique": data.code_bon_applique,
            "montant_bon_applique": data.montant_bon_applique,
            "notifications": list(data.notifications),
        }
        return build_trajet_read(trajet_id, data)

    async def get_trajet_by_id(self, trajet_id: int) -> TrajetReservationRead | None:
        row = self._run_read(
            f"{_SELECT_TRAJET_SQL}WHERE t.id_trajet = %s",
            (trajet_id,),
            many=False,
        )
        return self._row_to_trajet(row) if row is not None else None

    async def list_trajets_by_usager(
        self,
        usager_id: int,
        *,
        date_depart: date | None = None,
    ) -> list[TrajetReservationRead]:
        clauses = ["t.id_usager = %s"]
        params: list[Any] = [usager_id]
        _append_trajet_filters(clauses, params, date_depart=date_depart, statut=None)
        rows = self._run_read(
            f"{_SELECT_TRAJET_SQL}WHERE {' AND '.join(clauses)} "
            "ORDER BY t.date_heure_depart DESC, t.id_trajet DESC LIMIT 100",
            tuple(params),
            many=True,
        )
        return [self._row_to_trajet(row) for row in rows]

    async def list_courses_for_chauffeur(
        self,
        chauffeur_id: int,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        clauses = [
            "(t.id_chauffeur = %s OR (t.id_chauffeur IS NULL "
            "AND t.statut_trajet IN ('en_attente', 'demande')))"
        ]
        params: list[Any] = [chauffeur_id]
        _append_trajet_filters(clauses, params, date_depart=date_depart, statut=statut)
        rows = self._run_read(
            f"{_SELECT_TRAJET_SQL}WHERE {' AND '.join(clauses)} "
            "ORDER BY CASE WHEN t.date_heure_depart >= CURDATE() THEN 0 ELSE 1 END, "
            "t.date_heure_depart ASC, t.id_trajet DESC LIMIT 100",
            tuple(params),
            many=True,
        )
        results: list[TrajetReservationRead] = []
        for row in rows:
            trajet = self._row_to_trajet(row)
            refused = self._refusals().get(trajet.id_trajet, set())
            if trajet.id_chauffeur == chauffeur_id or chauffeur_id not in refused:
                results.append(trajet)
        return results

    async def list_all_trajets(
        self,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        clauses: list[str] = []
        params: list[Any] = []
        _append_trajet_filters(clauses, params, date_depart=date_depart, statut=statut)
        where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        rows = self._run_read(
            f"{_SELECT_TRAJET_SQL}{where_sql}ORDER BY t.id_trajet DESC LIMIT 100",
            tuple(params),
            many=True,
        )
        return [self._row_to_trajet(row) for row in rows]

    async def mark_trajet_refused(self, trajet_id: int, chauffeur_id: int) -> None:
        self._refusals().setdefault(trajet_id, set()).add(chauffeur_id)

    async def update_trajet(
        self,
        trajet_id: int,
        patch: TrajetUpdateData,
    ) -> TrajetReservationRead | None:
        existing = await self.get_trajet_by_id(trajet_id)
        if existing is None:
            return None

        clauses: list[str] = []
        params: list[Any] = []
        if patch.statut_trajet is not None:
            clauses.append("statut_trajet = %s")
            params.append(patch.statut_trajet.value)
        if patch.id_chauffeur is not None:
            clauses.append("id_chauffeur = %s")
            params.append(patch.id_chauffeur)
        if patch.note_evaluation is not None:
            clauses.append("note_evaluation = %s")
            params.append(patch.note_evaluation)

        if clauses:

            def _update(cursor: Any) -> None:
                if patch.id_chauffeur is not None:
                    cursor.execute(
                        "INSERT IGNORE INTO CHAUFFEUR "
                        "(id_chauffeur, num_permis, en_insertion, statut_activite) "
                        "VALUES (%s, %s, 'oui', 'disponible')",
                        (patch.id_chauffeur, f"PERM-93-{patch.id_chauffeur:04d}"),
                    )
                sql = (
                    f"UPDATE TRAJET_RESERVATION SET {', '.join(clauses)} "  # noqa: S608
                    "WHERE id_trajet = %s"
                )
                cursor.execute(sql, (*params, trajet_id))

            self._run_write(_update)

        meta = self._trajet_meta().setdefault(trajet_id, {})
        if patch.nom_chauffeur is not None:
            meta["nom_chauffeur"] = patch.nom_chauffeur
        if patch.vehicule_resume is not None:
            meta["vehicule_resume"] = patch.vehicule_resume
        if patch.itineraire is not None:
            meta["itineraire"] = patch.itineraire
        if patch.notification is not None:
            meta["notifications"] = [*existing.notifications, patch.notification]

        return await self.get_trajet_by_id(trajet_id)
