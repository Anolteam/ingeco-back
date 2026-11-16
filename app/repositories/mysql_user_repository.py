from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pymysql

from app.core.config import settings
from app.core.exceptions import ConflictException
from app.repositories.user_repository import IUserRepository
from app.schemas.user import (
    ChauffeurProfile,
    TypeProfil,
    UsagerProfile,
    UserRecord,
    UserRegister,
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
    )


_BASE_SELECT_SQL = (
    "SELECT "
    "u.id_utilisateur, u.nom, u.prenom, u.email, u.mot_de_passe_hash, "
    "u.telephone, u.type_profil, u.date_creation, "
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


def _row_to_record(row: Any) -> UserRecord:
    data = row if isinstance(row, dict) else dict(zip(_COLUMN_NAMES, row, strict=True))

    usager_profile = (
        UsagerProfile(
            statut_prioritaire=bool(data.get("statut_prioritaire")),
            besoin_pmr=bool(data.get("besoin_pmr")),
        )
        if data.get("statut_prioritaire") is not None or data.get("besoin_pmr") is not None
        else None
    )
    chauffeur_profile = (
        ChauffeurProfile(
            num_permis=data["num_permis"],
            num_carte_vtc=data.get("num_carte_vtc"),
            en_insertion=bool(data.get("en_insertion")),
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
        type_profil=TypeProfil(data["type_profil"]),
        date_creation=_coerce_date(data["date_creation"]),
        usager_profile=usager_profile,
        chauffeur_profile=chauffeur_profile,
    )


class MySQLUserRepository(IUserRepository):
    """MySQL adapter for IUserRepository aligned with db/init.sql."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    def _fetch_one(self, query: str, params: tuple[Any, ...]) -> UserRecord | None:
        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            cursor.execute(query, params)
            row = cursor.fetchone()
            return _row_to_record(row) if row is not None else None
        finally:
            cursor.close()
            conn.close()

    async def get_by_id(self, user_id: int) -> UserRecord | None:
        return self._fetch_one(f"{_BASE_SELECT_SQL}WHERE u.id_utilisateur = %s", (user_id,))

    async def get_by_email(self, email: str) -> UserRecord | None:
        normalized = email.strip().lower()
        return self._fetch_one(f"{_BASE_SELECT_SQL}WHERE u.email = %s", (normalized,))

    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            created_date = datetime.now(UTC).date()
            cursor.execute(
                "INSERT INTO UTILISATEUR "
                "(nom, prenom, email, mot_de_passe_hash, telephone, type_profil, date_creation) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    user_in.nom,
                    user_in.prenom,
                    user_in.email,
                    password_hash,
                    user_in.telephone,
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

            conn.commit()
            return UserRecord(
                id_utilisateur=user_id,
                nom=user_in.nom,
                prenom=user_in.prenom,
                email=user_in.email,
                mot_de_passe_hash=password_hash,
                telephone=user_in.telephone,
                type_profil=user_in.type_profil,
                date_creation=created_date,
                usager_profile=user_in.usager_profile,
                chauffeur_profile=user_in.chauffeur_profile,
            )
        except Exception as exc:
            conn.rollback()
            if _is_duplicate_entry_error(exc):
                raise ConflictException("Email already registered") from exc
            raise
        finally:
            cursor.close()
            conn.close()
