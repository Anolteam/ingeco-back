from datetime import UTC, datetime

from app.core.config import settings
from app.core.exceptions import ConflictException
from app.repositories.mysql_user_repository import MySQLUserRepository, open_mysql_connection
from app.repositories.user_repository import IUserRepository
from app.schemas.user import UserRecord, UserRegister


class InMemoryUserRepository(IUserRepository):
    """In-memory user store implementing IUserRepository for testing and local dev."""

    def __init__(self) -> None:
        self._items: dict[int, UserRecord] = {}
        self._next_id: int = 1

    async def get_by_id(self, user_id: int) -> UserRecord | None:
        return self._items.get(user_id)

    async def get_by_email(self, email: str) -> UserRecord | None:
        normalized = email.strip().lower()
        for user in self._items.values():
            if user.email == normalized:
                return user
        return None

    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        if await self.get_by_email(user_in.email) is not None:
            raise ConflictException("Email already registered")

        user_id = self._next_id
        self._next_id += 1
        record = UserRecord(
            id_utilisateur=user_id,
            nom=user_in.nom,
            prenom=user_in.prenom,
            email=user_in.email,
            telephone=user_in.telephone,
            type_profil=user_in.type_profil,
            date_creation=datetime.now(UTC).date(),
            usager_profile=user_in.usager_profile,
            chauffeur_profile=user_in.chauffeur_profile,
            mot_de_passe_hash=password_hash,
        )
        self._items[user_id] = record
        return record


_global_user_repo = InMemoryUserRepository()


def get_user_repository() -> IUserRepository:
    if settings.DATABASE_HOST:
        return MySQLUserRepository(connection_factory=open_mysql_connection)
    return _global_user_repo
