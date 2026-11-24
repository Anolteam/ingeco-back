import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.repositories.mysql_offer_repository import MySQLOfferRepository, open_mysql_connection
from app.repositories.offer_repository import IOfferRepository, build_offer_read
from app.schemas.offer import OfferCreate, OfferRead, OfferUpdate, StatutOffre, TypeContrat

_DEFAULT_DATASET_PATH = Path(__file__).resolve().parents[3] / "db" / "donnees_ingeco_100k.json"


class InMemoryOfferRepository(IOfferRepository):
    """In-memory employment offer store for local development and testing."""

    def __init__(
        self,
        *,
        seed: bool = True,
        load_from_dataset: bool = False,
        dataset_path: Path | None = None,
    ) -> None:
        self._items: dict[int, OfferRead] = {}
        self._next_id: int = 1
        if load_from_dataset and self._load_dataset_offers(dataset_path or _DEFAULT_DATASET_PATH):
            return
        if seed:
            self._seed_initial_offers()

    def _load_dataset_offers(self, path: Path) -> bool:
        if not path.is_file():
            return False
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw.get("OFFRE_EMPLOI", [])
        if not rows:
            return False

        now = datetime.now(UTC)
        for item in rows:
            offer_id = int(item["id_offre"])
            contract = TypeContrat(item["type_contrat"])
            level = item.get("niveau_etude_requis")
            tags = [tag for tag in (contract.value, level) if tag]
            closing = item.get("date_fermeture_candidature")
            self._items[offer_id] = OfferRead(
                id_offre=offer_id,
                created_by=None,
                intitule_poste=item["intitule_poste"],
                description=item["description"],
                type_contrat=contract,
                nom_entreprise=item["nom_entreprise"],
                localisation=item["localisation"],
                salaire=item.get("salaire"),
                niveau_etude_requis=level,
                contact_recruteur=item.get("contact_recruteur"),
                date_publication=date.fromisoformat(item["date_publication"]),
                date_fermeture_candidature=date.fromisoformat(closing) if closing else None,
                statut=StatutOffre.ACTIVE,
                tags=tags,
                updated_at=now,
            )
        self._next_id = max(self._items) + 1
        return True

    def _seed_initial_offers(self) -> None:
        now = datetime.now(UTC)
        today = now.date()
        seeded_items = [
            OfferRead(
                id_offre=1,
                created_by=1,
                intitule_poste="Préparateur de commandes logistique",
                description=(
                    "Poste en recrutement direct au sein d'un entrepôt partenaire de "
                    "Seine-Saint-Denis avec accompagnement à la prise de poste."
                ),
                type_contrat=TypeContrat.CDI,
                nom_entreprise="LogiPlateforme 93",
                localisation="Saint-Denis (93)",
                salaire="1 850 € brut / mois",
                niveau_etude_requis="Sans diplôme",
                contact_recruteur="recrutement@logi93.fr",
                date_publication=today,
                date_fermeture_candidature=date(2026, 12, 31),
                statut=StatutOffre.ACTIVE,
                tags=["Logistique & Transport", "Temps plein", "Accompagnement INGECO"],
                updated_at=now,
            ),
            OfferRead(
                id_offre=2,
                created_by=1,
                intitule_poste="Conseiller relation client numérique",
                description=(
                    "Contrat d'alternance dédié aux jeunes en insertion souhaitant acquérir "
                    "des compétences clés en support utilisateur et outils bureautiques."
                ),
                type_contrat=TypeContrat.ALTERNANCE,
                nom_entreprise="Tech Insertion Bobigny",
                localisation="Bobigny (93)",
                salaire="Selon barème alternance",
                niveau_etude_requis="Bac",
                contact_recruteur="rh@techinsertion93.fr",
                date_publication=today,
                date_fermeture_candidature=date(2026, 12, 31),
                statut=StatutOffre.ACTIVE,
                tags=["Numérique & Informatique", "16-25 ans", "Formation incluse"],
                updated_at=now,
            ),
            OfferRead(
                id_offre=3,
                created_by=2,
                intitule_poste="Électricien en rénovation écologique",
                description=(
                    "Intervention sur des chantiers d'amélioration énergétique des logements "
                    "et bâtiments publics du territoire."
                ),
                type_contrat=TypeContrat.CDD,
                nom_entreprise="ÉcoBTP Solidaire",
                localisation="Montreuil (93)",
                salaire="2 100 € brut / mois",
                niveau_etude_requis="CAP/BEP",
                contact_recruteur="contact@ecobtp93.fr",
                date_publication=today,
                date_fermeture_candidature=date(2026, 12, 31),
                statut=StatutOffre.ACTIVE,
                tags=["Bâtiment & Écoconstruction", "Chantier école", "Permis B souhaité"],
                updated_at=now,
            ),
        ]
        for offer in seeded_items:
            self._items[offer.id_offre] = offer
        self._next_id = len(seeded_items) + 1

    async def list_all(self) -> list[OfferRead]:
        return sorted(self._items.values(), key=lambda offer: offer.id_offre, reverse=True)

    async def get_by_id(self, offer_id: int) -> OfferRead | None:
        return self._items.get(offer_id)

    async def create(self, offer_in: OfferCreate, created_by: int) -> OfferRead:
        offer_id = self._next_id
        self._next_id += 1
        now = datetime.now(UTC)
        offer = build_offer_read(
            offer_id=offer_id,
            created_by=created_by,
            offer_in=offer_in,
            pub_date=now.date(),
            updated_at=now,
        )
        self._items[offer_id] = offer
        return offer

    async def update(self, offer_id: int, offer_in: OfferUpdate) -> OfferRead | None:
        existing = self._items.get(offer_id)
        if existing is None:
            return None

        update_data = offer_in.model_dump(exclude_unset=True)
        updated = existing.model_copy(
            update={
                **update_data,
                "updated_at": datetime.now(UTC),
            }
        )
        self._items[offer_id] = updated
        return updated

    async def delete(self, offer_id: int) -> bool:
        if offer_id in self._items:
            del self._items[offer_id]
            return True
        return False


_global_offer_repo = InMemoryOfferRepository(load_from_dataset=True)
_global_mysql_offer_meta: dict[int, dict[str, Any]] = {}


def get_offer_repository() -> IOfferRepository:
    if settings.DATABASE_HOST:
        return MySQLOfferRepository(
            connection_factory=open_mysql_connection,
            meta_store=_global_mysql_offer_meta,
        )
    return _global_offer_repo
