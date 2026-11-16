import base64
import hashlib
import hmac
import json
from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pymysql
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import ConflictException, ForbiddenException, UnauthorizedException
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.main import create_app
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.repositories.mysql_user_repository import (
    MySQLUserRepository,
    _coerce_date,
    open_mysql_connection,
)
from app.schemas.user import (
    ChauffeurProfile,
    TypeProfil,
    UsagerProfile,
    UserLogin,
    UserRegister,
)
from app.services.auth_service import AuthService

SAMPLE_SECRET = "StrongPass123!"  # noqa: S105


class FakeCursor:
    def __init__(
        self,
        row_to_return: Any = None,
        lastrowid: int = 1,
        error: Exception | None = None,
    ) -> None:
        self.executed: list[tuple[str, tuple[Any, ...]]] = []
        self.row_to_return = row_to_return
        self.lastrowid = lastrowid
        self.error = error
        self.closed = False

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> None:
        self.executed.append((query, params))
        if self.error is not None:
            raise self.error

    def fetchone(self) -> Any:
        return self.row_to_return

    def close(self) -> None:
        self.closed = True


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self) -> FakeCursor:
        return self._cursor

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


class MySQLErrorWithErrno(Exception):  # noqa: N818
    def __init__(self, errno: int, message: str) -> None:
        super().__init__(message)
        self.errno = errno


@pytest.fixture
def user_repo() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
async def auth_client(
    user_repo: InMemoryUserRepository,
) -> AsyncGenerator[AsyncClient, None]:
    application = create_app()
    application.dependency_overrides[get_user_repository] = lambda: user_repo
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    application.dependency_overrides.clear()


def test_password_hashing_and_verification() -> None:
    digest = hash_password(SAMPLE_SECRET)
    digest_two = hash_password(SAMPLE_SECRET)

    assert digest.startswith("pbkdf2_sha256$600000$")
    assert digest != digest_two
    assert verify_password(SAMPLE_SECRET, digest) is True
    assert verify_password("WrongPass123!", digest) is False


def test_password_long_input_without_truncation() -> None:
    prefix = "A" * 80
    first_secret = prefix + "alpha"
    second_secret = prefix + "omega"

    digest = hash_password(first_secret)
    assert verify_password(first_secret, digest) is True
    assert verify_password(second_secret, digest) is False


@pytest.mark.parametrize(
    "malformed_digest",
    [
        "not-a-valid-hash",
        "argon2$600000$0011$2233",
        "pbkdf2_sha256$0$0011$2233",
        "pbkdf2_sha256$notanint$0011$2233",
        "pbkdf2_sha256$100$zzzz$2233",
    ],
)
def test_verify_password_malformed_hashes(malformed_digest: str) -> None:
    assert verify_password(SAMPLE_SECRET, malformed_digest) is False


def test_jwt_create_and_decode_success() -> None:
    token = create_access_token(subject=42, extra_claims={"role": "usager"})
    payload = decode_access_token(token)

    assert payload["sub"] == "42"
    assert payload["role"] == "usager"
    assert isinstance(payload["exp"], int)
    assert isinstance(payload["iat"], int)


def test_jwt_invalid_tokens_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    valid_token = create_access_token(subject=1)
    header_b64, payload_b64, sig_b64 = valid_token.split(".")

    with pytest.raises(UnauthorizedException):
        decode_access_token("")

    with pytest.raises(UnauthorizedException):
        decode_access_token("only.two")

    with pytest.raises(UnauthorizedException):
        decode_access_token("!!!.@@@.###")

    # Tampered signature
    tampered = f"{header_b64}.{payload_b64}.{'A' * len(sig_b64)}"
    with pytest.raises(UnauthorizedException):
        decode_access_token(tampered)

    # alg: none rejection
    none_header = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0"
    with pytest.raises(UnauthorizedException):
        decode_access_token(f"{none_header}.{payload_b64}.")

    # Expired token
    expired_token = create_access_token(subject=1, expires_delta=timedelta(seconds=-5))
    with pytest.raises(UnauthorizedException):
        decode_access_token(expired_token)

    # Non-dict header/payload
    list_b64 = "W10"  # base64url("[]")
    with pytest.raises(UnauthorizedException):
        decode_access_token(f"{list_b64}.{payload_b64}.{sig_b64}")

    # Unsupported algorithm in settings
    monkeypatch.setattr(settings, "JWT_ALGORITHM", "RS256")
    with pytest.raises(ValueError, match="Unsupported JWT algorithm"):
        create_access_token(subject=1)


def test_jwt_missing_claims_rejected() -> None:
    def sign(payload_obj: dict[str, Any]) -> str:
        header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
        body = base64.urlsafe_b64encode(json.dumps(payload_obj).encode()).rstrip(b"=").decode()
        sig = hmac.new(
            settings.JWT_SECRET_KEY.encode("utf-8"),
            f"{header}.{body}".encode("ascii"),
            hashlib.sha256,
        ).digest()
        sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
        return f"{header}.{body}.{sig_b64}"

    # Boolean exp rejected
    with pytest.raises(UnauthorizedException):
        decode_access_token(sign({"sub": "1", "exp": True}))

    # Empty sub rejected
    future_exp = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
    with pytest.raises(UnauthorizedException):
        decode_access_token(sign({"sub": "   ", "exp": future_exp}))


def test_forbidden_exception() -> None:
    exc = ForbiddenException()
    assert exc.status_code == 403
    assert exc.message == "Access forbidden"


def test_user_schemas_validation() -> None:
    reg = UserRegister(
        nom="  Dupont ",
        prenom=" Jean ",
        email="  Jean.Dupont@Example.com ",
        telephone="0601020304",
        mot_de_passe=SAMPLE_SECRET,
    )
    assert reg.nom == "Dupont"
    assert reg.prenom == "Jean"
    assert reg.email == "jean.dupont@example.com"
    assert reg.type_profil == TypeProfil.USAGER
    assert reg.usager_profile == UsagerProfile(statut_prioritaire=False, besoin_pmr=False)

    chauffeur = UserRegister(
        nom="Martin",
        prenom="Luc",
        email="luc.martin@example.com",
        type_profil=TypeProfil.CHAUFFEUR,
        mot_de_passe=SAMPLE_SECRET,
        chauffeur_profile=ChauffeurProfile(num_permis="PERM-93000", en_insertion=True),
    )
    assert chauffeur.chauffeur_profile is not None
    assert chauffeur.usager_profile is None

    # Invalid email
    with pytest.raises(ValidationError):
        UserLogin(email="invalid-email", mot_de_passe=SAMPLE_SECRET)

    # Non-string nom fails validation cleanly
    with pytest.raises(ValidationError):
        UserRegister(
            nom=123,  # type: ignore[arg-type]
            prenom="Jean",
            email="jean@example.com",
            mot_de_passe=SAMPLE_SECRET,
        )

    # Mismatched specialization profiles
    with pytest.raises(ValidationError):
        UserRegister(
            nom="Test",
            prenom="User",
            email="test@example.com",
            type_profil=TypeProfil.CHAUFFEUR,
            mot_de_passe=SAMPLE_SECRET,
            usager_profile=UsagerProfile(),
        )

    with pytest.raises(ValidationError):
        UserRegister(
            nom="Test",
            prenom="User",
            email="test2@example.com",
            type_profil=TypeProfil.USAGER,
            mot_de_passe=SAMPLE_SECRET,
            chauffeur_profile=ChauffeurProfile(num_permis="P123"),
        )


@pytest.mark.asyncio
async def test_in_memory_user_repository(user_repo: InMemoryUserRepository) -> None:
    assert await user_repo.get_by_id(999) is None
    assert await user_repo.get_by_email("missing@example.com") is None

    user_in = UserRegister(
        nom="Diallo",
        prenom="Amina",
        email="amina@example.com",
        mot_de_passe=SAMPLE_SECRET,
    )
    created = await user_repo.create(user_in, "hashed-value")
    assert created.id_utilisateur == 1
    assert created.to_read().email == "amina@example.com"

    fetched_id = await user_repo.get_by_id(1)
    fetched_email = await user_repo.get_by_email("AMINA@EXAMPLE.COM")
    assert fetched_id is not None and fetched_id.id_utilisateur == 1
    assert fetched_email is not None and fetched_email.id_utilisateur == 1

    with pytest.raises(ConflictException):
        await user_repo.create(user_in, "hashed-value")


@pytest.mark.asyncio
async def test_mysql_user_repository_reads() -> None:
    tuple_row = (
        7,
        "Bernard",
        "Claire",
        "claire@example.com",
        "pbkdf2_sha256$600000$00$00",
        "0611223344",
        "usager",
        datetime(2026, 11, 16, 10, 0, tzinfo=UTC),
        1,
        0,
        None,
        None,
        None,
        None,
    )
    fetch_cursor = FakeCursor(row_to_return=tuple_row)
    fetch_conn = FakeConnection(fetch_cursor)
    repo = MySQLUserRepository(lambda: fetch_conn)

    found = await repo.get_by_id(7)
    assert found is not None
    assert found.id_utilisateur == 7
    assert found.usager_profile == UsagerProfile(statut_prioritaire=True, besoin_pmr=False)
    assert found.chauffeur_profile is None
    assert fetch_cursor.closed and fetch_conn.closed

    dict_row = {
        "id_utilisateur": 8,
        "nom": "Kone",
        "prenom": "Moussa",
        "email": "moussa@example.com",
        "mot_de_passe_hash": "pbkdf2_sha256$600000$00$00",
        "telephone": None,
        "type_profil": "chauffeur",
        "date_creation": "2026-11-16",
        "statut_prioritaire": None,
        "besoin_pmr": None,
        "num_permis": "VTC-93",
        "num_carte_vtc": "CARD-93",
        "en_insertion": 1,
        "statut_activite": "actif",
    }
    dict_cursor = FakeCursor(row_to_return=dict_row)
    dict_conn = FakeConnection(dict_cursor)
    dict_repo = MySQLUserRepository(lambda: dict_conn)

    found_email = await dict_repo.get_by_email("MOUSSA@example.com")
    assert found_email is not None
    assert found_email.chauffeur_profile == ChauffeurProfile(
        num_permis="VTC-93",
        num_carte_vtc="CARD-93",
        en_insertion=True,
        statut_activite="actif",
    )

    empty_repo = MySQLUserRepository(lambda: FakeConnection(FakeCursor(row_to_return=None)))
    assert await empty_repo.get_by_id(404) is None

    today = date(2026, 11, 16)
    assert _coerce_date(today) == today
    assert isinstance(_coerce_date(None), date)


@pytest.mark.asyncio
async def test_mysql_user_repository_creates() -> None:
    insert_cursor = FakeCursor(lastrowid=12)
    insert_conn = FakeConnection(insert_cursor)
    insert_repo = MySQLUserRepository(lambda: insert_conn)
    usager_reg = UserRegister(
        nom="Petit",
        prenom="Julie",
        email="julie@example.com",
        mot_de_passe=SAMPLE_SECRET,
    )
    created = await insert_repo.create(usager_reg, "hash-1")
    assert created.id_utilisateur == 12
    assert insert_conn.committed is True
    assert len(insert_cursor.executed) == 2

    chauf_cursor = FakeCursor(lastrowid=13)
    chauf_conn = FakeConnection(chauf_cursor)
    chauf_repo = MySQLUserRepository(lambda: chauf_conn)
    chauf_reg = UserRegister(
        nom="Morel",
        prenom="Sam",
        email="sam@example.com",
        type_profil=TypeProfil.CHAUFFEUR,
        mot_de_passe=SAMPLE_SECRET,
        chauffeur_profile=ChauffeurProfile(num_permis="P93"),
    )
    created_chauf = await chauf_repo.create(chauf_reg, "hash-2")
    assert created_chauf.id_utilisateur == 13
    assert len(chauf_cursor.executed) == 2

    part_cursor = FakeCursor(lastrowid=14)
    part_conn = FakeConnection(part_cursor)
    part_repo = MySQLUserRepository(lambda: part_conn)
    part_reg = UserRegister(
        nom="Mairie",
        prenom="Pantin",
        email="contact@pantin.fr",
        type_profil=TypeProfil.PARTENAIRE,
        mot_de_passe=SAMPLE_SECRET,
    )
    created_part = await part_repo.create(part_reg, "hash-3")
    assert created_part.id_utilisateur == 14
    assert len(part_cursor.executed) == 1


@pytest.mark.asyncio
async def test_mysql_user_repository_errors() -> None:
    user_in = UserRegister(
        nom="Dup",
        prenom="Test",
        email="dup@example.com",
        type_profil=TypeProfil.ADMIN,
        mot_de_passe=SAMPLE_SECRET,
    )

    for err in [
        MySQLErrorWithErrno(1062, "Duplicate entry"),
        Exception(1062, "Duplicate"),
        Exception("UNIQUE constraint failed: UTILISATEUR.email"),
    ]:
        err_conn = FakeConnection(FakeCursor(error=err))
        repo = MySQLUserRepository(lambda conn=err_conn: conn)
        with pytest.raises(ConflictException):
            await repo.create(user_in, "hash")
        assert err_conn.rolled_back is True
        assert err_conn.closed is True

    generic_conn = FakeConnection(FakeCursor(error=RuntimeError("DB connection lost")))
    generic_repo = MySQLUserRepository(lambda: generic_conn)
    with pytest.raises(RuntimeError, match="DB connection lost"):
        await generic_repo.create(user_in, "hash")
    assert generic_conn.rolled_back is True


@pytest.mark.asyncio
async def test_auth_service_unit(user_repo: InMemoryUserRepository) -> None:
    service = AuthService(repository=user_repo)

    non_int_token = create_access_token(subject="not-an-int")
    with pytest.raises(UnauthorizedException):
        await service.get_current_user(non_int_token)

    missing_token = create_access_token(subject=999)
    with pytest.raises(UnauthorizedException):
        await service.get_current_user(missing_token)


@pytest.mark.asyncio
async def test_api_register_login_and_me(auth_client: AsyncClient) -> None:
    register_payload = {
        "nom": "Karim",
        "prenom": "Benali",
        "email": "Karim.Benali@Example.com",
        "telephone": "0600000001",
        "type_profil": "usager",
        "mot_de_passe": SAMPLE_SECRET,
        "usager_profile": {"statut_prioritaire": True, "besoin_pmr": False},
    }

    # 1. Register user
    reg_resp = await auth_client.post("/api/v1/auth/register", json=register_payload)
    assert reg_resp.status_code == 201
    reg_body = reg_resp.json()
    assert reg_body["success"] is True
    user_data = reg_body["data"]
    assert user_data["email"] == "karim.benali@example.com"
    assert "mot_de_passe_hash" not in user_data
    assert "mot_de_passe" not in user_data
    assert user_data["usager_profile"]["statut_prioritaire"] is True

    # 2. Duplicate registration returns 409
    dup_resp = await auth_client.post("/api/v1/auth/register", json=register_payload)
    assert dup_resp.status_code == 409
    assert dup_resp.json()["success"] is False

    # 3. Invalid registration returns 422
    bad_reg_resp = await auth_client.post(
        "/api/v1/auth/register",
        json={**register_payload, "email": "bad-email", "mot_de_passe": "short"},
    )
    assert bad_reg_resp.status_code == 422

    # 4. Login with valid credentials
    login_resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"email": "karim.benali@example.com", "mot_de_passe": SAMPLE_SECRET},
    )
    assert login_resp.status_code == 200
    login_body = login_resp.json()
    assert login_body["success"] is True
    token_data = login_body["data"]
    assert token_data["token_type"] == "bearer"  # noqa: S105
    assert token_data["user"]["id_utilisateur"] == user_data["id_utilisateur"]
    access_token = token_data["access_token"]

    # 5. Login failures (wrong password and unknown user)
    wrong_pw_resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"email": "karim.benali@example.com", "mot_de_passe": "WrongPassword!"},
    )
    assert wrong_pw_resp.status_code == 401
    assert wrong_pw_resp.json()["success"] is False

    unknown_resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "mot_de_passe": SAMPLE_SECRET},
    )
    assert unknown_resp.status_code == 401
    assert unknown_resp.json()["success"] is False

    # 6. GET /me with valid Bearer token
    me_resp = await auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_resp.status_code == 200
    me_body = me_resp.json()
    assert me_body["success"] is True
    assert me_body["data"]["email"] == "karim.benali@example.com"

    # 7. GET /me without token, wrong scheme, or invalid token -> 401
    assert (await auth_client.get("/api/v1/auth/me")).status_code == 401
    assert (
        await auth_client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})
    ).status_code == 401
    assert (
        await auth_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_api_register_chauffeur(auth_client: AsyncClient) -> None:
    payload = {
        "nom": "Traore",
        "prenom": "Issa",
        "email": "issa.traore@example.com",
        "type_profil": "chauffeur",
        "mot_de_passe": SAMPLE_SECRET,
        "chauffeur_profile": {
            "num_permis": "PERMIS-93100",
            "num_carte_vtc": "VTC-93100",
            "en_insertion": True,
            "statut_activite": "actif",
        },
    }
    resp = await auth_client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["type_profil"] == "chauffeur"
    assert data["chauffeur_profile"]["num_permis"] == "PERMIS-93100"
    assert data["usager_profile"] is None


def test_user_repository_factory_and_open_mysql_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_connect(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "fake-connection"

    monkeypatch.setattr(pymysql, "connect", fake_connect)
    monkeypatch.setattr(settings, "DATABASE_HOST", "db")
    monkeypatch.setattr(settings, "DATABASE_PORT", 3307)
    monkeypatch.setattr(settings, "DATABASE_USER", "ingeco_user")
    monkeypatch.setattr(settings, "DATABASE_PASSWORD", "ingeco_pass")  # noqa: S106
    monkeypatch.setattr(settings, "DATABASE_NAME", "ingeco_db")

    assert isinstance(get_user_repository(), MySQLUserRepository)
    assert open_mysql_connection() == "fake-connection"
    assert captured == {
        "host": "db",
        "port": 3307,
        "user": "ingeco_user",
        "password": "ingeco_pass",
        "database": "ingeco_db",
        "charset": "utf8mb4",
    }

    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_user_repository(), InMemoryUserRepository)
