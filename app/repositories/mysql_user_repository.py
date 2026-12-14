from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from typing import Any

import pymysql

from app.core.config import settings
from app.core.exceptions import ConflictException
from app.repositories.user_repository import IUserRepository, build_user_record, merge_user_update
from app.schemas.user import (
    ChauffeurProfile,
    TypeProfil,
    UsagerProfile,
    UserRecord,
    UserRegister,
    UserUpdate,
)


def open_mysql_connection() -> Any:
    """Create a MySQL connection using configured database settings."""
    return pymysql.connect(
        host=settings.DATABASE_HOST,
        port=settings.DATABASE_PORT,
        user=settings.DATABASE_USER,
        password=settings.DATABASE_PASSWORD,
        database=settings.DATABASE_NAME,
        charset="utf8mb4",
        connect_timeout=settings.DATABASE_CONNECT_TIMEOUT,
    )


_BASE_SELECT_SQL = (
    "SELECT "
    "u.id_utilisateur, u.nom, u.prenom, u.email, u.mot_de_passe_hash, "
    "u.telephone, u.date_naissance, u.commune_residence, u.statut, u.centres_interet, "
    "u.type_profil, u.date_creation, "
    "us.statut_prioritaire, us.besoin_pmr, "
    "c.num_permis, c.num_carte_vtc, c.en_insertion, c.statut_activite "
    "FROM UTILISATEUR u "
    "LEFT JOIN USAGER us ON u.id_utilisateur = us.id_usager "
    "LEFT JOIN CHAUFFEUR c ON u.id_utilisateur = c.id_chauffeur "
)

_COLUMN_NAMES = (
    "id_utilisateur",
    "nom",
    "prenom",
    "email",
    "mot_de_passe_hash",
    "telephone",
    "date_naissance",
    "commune_residence",
    "statut",
    "centres_interet",
    "type_profil",
    "date_creation",
    "statut_prioritaire",
    "besoin_pmr",
    "num_permis",
    "num_carte_vtc",
    "en_insertion",
    "statut_activite",
)


def _is_duplicate_entry_error(exc: Exception) -> bool:
    if getattr(exc, "errno", None) == 1062:
        return True
    if exc.args and exc.args[0] == 1062:
        return True
    message = str(exc).lower()
    return "duplicate entry" in message or "unique constraint" in message


def _coerce_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    return datetime.now(UTC).date()


def _coerce_optional_date(value: Any) -> date | None:
    if value is None:
        return None
    return _coerce_date(value)


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "non", "standard", "no")
    return bool(value)


def _row_to_record(row: Any) -> UserRecord:
    data = row if isinstance(row, dict) else dict(zip(_COLUMN_NAMES, row, strict=True))

    usager_profile = (
        UsagerProfile(
            statut_prioritaire=_coerce_bool(data.get("statut_prioritaire")),
            besoin_pmr=_coerce_bool(data.get("besoin_pmr")),
        )
        if data.get("statut_prioritaire") is not None or data.get("besoin_pmr") is not None
        else None
    )
    chauffeur_profile = (
        ChauffeurProfile(
            num_permis=data["num_permis"],
            num_carte_vtc=data.get("num_carte_vtc"),
            en_insertion=_coerce_bool(data.get("en_insertion")),
            statut_activite=data.get("statut_activite") or "actif",
        )
        if data.get("num_permis") is not None
        else None
    )

    return UserRecord(
        id_utilisateur=int(data["id_utilisateur"]),
        nom=data["nom"],
        prenom=data["prenom"],
        email=data["email"],
        mot_de_passe_hash=data["mot_de_passe_hash"],
        telephone=data.get("telephone"),
        date_naissance=_coerce_optional_date(data.get("date_naissance")),
        commune_residence=data.get("commune_residence"),
        statut=data.get("statut"),
        centres_interet=data.get("centres_interet"),
        type_profil=TypeProfil(data["type_profil"]),
        date_creation=_coerce_date(data["date_creation"]),
        usager_profile=usager_profile,
        chauffeur_profile=chauffeur_profile,
    )


class MySQLUserRepository(IUserRepository):
    """MySQL adapter for IUserRepository aligned with db/init.sql."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        with closing(self._connection_factory()) as conn, closing(conn.cursor()) as cursor:
            try:
                yield cursor
            except Exception:
                conn.rollback()
                raise
            conn.commit()

    def _fetch_one(self, query: str, params: tuple[Any, ...]) -> UserRecord | None:
        with closing(self._connection_factory()) as conn, closing(conn.cursor()) as cursor:
            cursor.execute(query, params)
            row = cursor.fetchone()
            return _row_to_record(row) if row is not None else None

    def _execute_affected(self, query: str, params: tuple[Any, ...]) -> bool:
        with self._transaction() as cursor:
            cursor.execute(query, params)
            return bool(cursor.rowcount > 0)

    async def get_by_id(self, user_id: int) -> UserRecord | None:
        return self._fetch_one(f"{_BASE_SELECT_SQL}WHERE u.id_utilisateur = %s", (user_id,))

    async def get_by_email(self, email: str) -> UserRecord | None:
        normalized = email.strip().lower()
        return self._fetch_one(f"{_BASE_SELECT_SQL}WHERE u.email = %s", (normalized,))

    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        created_date = datetime.now(UTC).date()
        try:
            with self._transaction() as cursor:
                cursor.execute(
                    "INSERT INTO UTILISATEUR "
                    "(nom, prenom, email, mot_de_passe_hash, telephone, date_naissance, "
                    "commune_residence, statut, centres_interet, type_profil, date_creation) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        user_in.nom,
                        user_in.prenom,
                        user_in.email,
                        password_hash,
                        user_in.telephone,
                        user_in.date_naissance,
                        user_in.commune_residence,
                        user_in.statut,
                        user_in.centres_interet,
                        user_in.type_profil.value,
                        created_date,
                    ),
                )
                user_id = int(cursor.lastrowid)

                if user_in.usager_profile is not None:
                    cursor.execute(
                        "INSERT INTO USAGER (id_usager, statut_prioritaire, besoin_pmr) "
                        "VALUES (%s, %s, %s)",
                        (
                            user_id,
                            user_in.usager_profile.statut_prioritaire,
                            user_in.usager_profile.besoin_pmr,
                        ),
                    )

                if user_in.chauffeur_profile is not None:
                    cursor.execute(
                        "INSERT INTO CHAUFFEUR "
                        "(id_chauffeur, num_permis, num_carte_vtc, en_insertion, statut_activite) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (
                            user_id,
                            user_in.chauffeur_profile.num_permis,
                            user_in.chauffeur_profile.num_carte_vtc,
                            user_in.chauffeur_profile.en_insertion,
                            user_in.chauffeur_profile.statut_activite,
                        ),
                    )
        except Exception as exc:
            if _is_duplicate_entry_error(exc):
                raise ConflictException("Email already registered") from exc
            raise

        return build_user_record(
            user_id=user_id,
            user_in=user_in,
            password_hash=password_hash,
            created_date=created_date,
        )

    async def update(self, user_id: int, user_in: UserUpdate) -> UserRecord | None:
        existing = await self.get_by_id(user_id)
        if existing is None:
            return None

        merged = merge_user_update(existing, user_in)
        with self._transaction() as cursor:
            cursor.execute(
                "UPDATE UTILISATEUR SET "
                "nom = %s, prenom = %s, telephone = %s, date_naissance = %s, "
                "commune_residence = %s, statut = %s, centres_interet = %s "
                "WHERE id_utilisateur = %s",
                (
                    merged.nom,
                    merged.prenom,
                    merged.telephone,
                    merged.date_naissance,
                    merged.commune_residence,
                    merged.statut,
                    merged.centres_interet,
                    user_id,
                ),
            )
            if user_in.usager_profile is not None and existing.type_profil == TypeProfil.USAGER:
                cursor.execute(
                    "INSERT INTO USAGER (id_usager, statut_prioritaire, besoin_pmr) "
                    "VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE statut_prioritaire = %s, besoin_pmr = %s",
                    (
                        user_id,
                        user_in.usager_profile.statut_prioritaire,
                        user_in.usager_profile.besoin_pmr,
                        user_in.usager_profile.statut_prioritaire,
                        user_in.usager_profile.besoin_pmr,
                    ),
                )
            if (
                user_in.chauffeur_profile is not None
                and existing.type_profil == TypeProfil.CHAUFFEUR
            ):
                cursor.execute(
                    "INSERT INTO CHAUFFEUR "
                    "(id_chauffeur, num_permis, num_carte_vtc, en_insertion, statut_activite) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE num_permis = %s, num_carte_vtc = %s, "
                    "en_insertion = %s, statut_activite = %s",
                    (
                        user_id,
                        user_in.chauffeur_profile.num_permis,
                        user_in.chauffeur_profile.num_carte_vtc,
                        user_in.chauffeur_profile.en_insertion,
                        user_in.chauffeur_profile.statut_activite,
                        user_in.chauffeur_profile.num_permis,
                        user_in.chauffeur_profile.num_carte_vtc,
                        user_in.chauffeur_profile.en_insertion,
                        user_in.chauffeur_profile.statut_activite,
                    ),
                )
        return merged

    async def update_password(self, user_id: int, password_hash: str) -> bool:
        return self._execute_affected(
            "UPDATE UTILISATEUR SET mot_de_passe_hash = %s WHERE id_utilisateur = %s",
            (password_hash, user_id),
        )

    async def set_role_by_email(self, email: str, role: TypeProfil) -> UserRecord | None:
        normalized = email.strip().lower()
        self._execute_affected(
            "UPDATE UTILISATEUR SET type_profil = %s WHERE LOWER(email) = %s",
            (role.value, normalized),
        )
        return await self.get_by_email(normalized)

    async def delete(self, user_id: int) -> bool:
        return self._execute_affected(
            "DELETE FROM UTILISATEUR WHERE id_utilisateur = %s",
            (user_id,),
        )
