import base64
import hashlib
import hmac
import json
from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pymysql
import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
    ValidationException,
)
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    decode_access_token,
    decode_password_reset_token,
    hash_password,
    password_hash_fingerprint,
    verify_password,
)
from app.repositories.memory_demarche_repository import (
    InMemoryDemarcheRepository,
    get_demarche_repository,
)
from app.repositories.memory_favori_repository import (
    InMemoryFavoriRepository,
    get_favori_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.repositories.mysql_user_repository import (
    MySQLUserRepository,
    _coerce_date,
    open_mysql_connection,
)
from app.schemas.user import (
    ChangePasswordRequest,
    ChauffeurProfile,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    TypeProfil,
    UsagerProfile,
    UserLogin,
    UserRegister,
    UserUpdate,
)
from app.services.auth_service import AuthService
from tests.helpers import StubConnection, StubCursor, overridden_client, register_and_login

SAMPLE_SECRET = "StrongPass123!"  # noqa: S105
SAMPLE_HASH = "pbkdf2_sha256$600000$00$00"  # noqa: S105


class MySQLErrorWithErrno(Exception):  # noqa: N818
    def __init__(self, errno: int, message: str) -> None:
        super().__init__(message)
        self.errno = errno


@pytest.fixture
def user_repo() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
def favori_repo() -> InMemoryFavoriRepository:
    return InMemoryFavoriRepository()


@pytest.fixture
def demarche_repo() -> InMemoryDemarcheRepository:
    return InMemoryDemarcheRepository()


@pytest.fixture
async def auth_client(
    user_repo: InMemoryUserRepository,
    favori_repo: InMemoryFavoriRepository,
    demarche_repo: InMemoryDemarcheRepository,
) -> AsyncGenerator[AsyncClient, None]:
    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_favori_repository: lambda: favori_repo,
            get_demarche_repository: lambda: demarche_repo,
        }
    ) as ac:
        yield ac


def _make_user_row(**overrides: Any) -> dict[str, Any]:
    return {
        "id_utilisateur": 7, "nom": "Bernard", "prenom": "Claire", "email": "claire@example.com",
        "mot_de_passe_hash": "pbkdf2_sha256$600000$00$00", "telephone": "0611223344",
        "date_naissance": None, "commune_residence": "Bobigny", "statut": "habitant",
        "centres_interet": None, "type_profil": "usager", "date_creation": "2026-11-16",
        "statut_prioritaire": 0, "besoin_pmr": 0, "num_permis": None, "num_carte_vtc": None,
        "en_insertion": None, "statut_activite": None, **overrides,
    }  # fmt: skip


def _make_user_reg(**overrides: Any) -> UserRegister:
    data: dict[str, Any] = {
        "nom": "Test",
        "prenom": "User",
        "email": "test@example.com",
        "mot_de_passe": SAMPLE_SECRET,
        "consentement_rgpd": True,
    }
    return UserRegister(**{**data, **overrides})


def _sign_raw_jwt(payload_obj: dict[str, Any]) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(json.dumps(payload_obj).encode()).rstrip(b"=").decode()
    sig = hmac.new(
        settings.JWT_SECRET_KEY.encode("utf-8"),
        f"{header}.{body}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
    return f"{header}.{body}.{sig_b64}"


async def _login_status(client: AsyncClient, email: str, password: str) -> int:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "mot_de_passe": password})
    return resp.status_code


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
        "not-a-valid-hash", "argon2$600000$0011$2233", "pbkdf2_sha256$0$0011$2233",
        "pbkdf2_sha256$notanint$0011$2233", "pbkdf2_sha256$100$zzzz$2233",
    ],
)  # fmt: skip
def test_verify_password_malformed_hashes(malformed_digest: str) -> None:
    assert verify_password(SAMPLE_SECRET, malformed_digest) is False


def test_jwt_create_and_decode_success() -> None:
    token = create_access_token(subject=42, extra_claims={"role": "usager"})
    payload = decode_access_token(token)

    assert payload["sub"] == "42"
    assert payload["role"] == "usager"
    assert payload["purpose"] == "access"
    assert isinstance(payload["exp"], int)
    assert isinstance(payload["iat"], int)

    overridden = create_access_token(subject=42, extra_claims={"purpose": "password_reset"})
    assert decode_access_token(overridden)["purpose"] == "access"


def test_jwt_invalid_tokens_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    valid_token = create_access_token(subject=1)
    header_b64, payload_b64, sig_b64 = valid_token.split(".")
    none_header = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0"
    expired_token = create_access_token(subject=1, expires_delta=timedelta(seconds=-5))

    for bad_token in (
        "",
        "only.two",
        "!!!.@@@.###",
        f"{header_b64}.{payload_b64}.{'A' * len(sig_b64)}",
        f"{none_header}.{payload_b64}.",
        expired_token,
        f"W10.{payload_b64}.{sig_b64}",
    ):
        with pytest.raises(UnauthorizedException):
            decode_access_token(bad_token)

    monkeypatch.setattr(settings, "JWT_ALGORITHM", "RS256")
    with pytest.raises(ValueError, match="Unsupported JWT algorithm"):
        create_access_token(subject=1)


def test_jwt_missing_claims_rejected() -> None:
    future_exp = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
    for invalid_claims in (
        {"sub": "1", "exp": True, "purpose": "access"},
        {"sub": "   ", "exp": future_exp, "purpose": "access"},
        {"sub": "1", "exp": future_exp},
        {"sub": "1", "exp": future_exp, "purpose": "other"},
    ):
        with pytest.raises(UnauthorizedException):
            decode_access_token(_sign_raw_jwt(invalid_claims))


def test_password_reset_jwt_and_purpose_isolation() -> None:
    reset_token = create_password_reset_token(
        user_id=7, email="  Claire@Example.com ", password_hash=SAMPLE_HASH
    )
    payload = decode_password_reset_token(reset_token)
    assert payload["sub"] == "7" and payload["email"] == "claire@example.com"
    assert payload["purpose"] == "password_reset" and payload["exp"] - payload["iat"] == 900
    assert payload["pwd_fp"] == password_hash_fingerprint(SAMPLE_HASH)

    with pytest.raises(UnauthorizedException):
        decode_access_token(reset_token)

    future_exp = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
    bad_resets = (
        create_access_token(subject=7, extra_claims={"email": "claire@example.com"}),
        create_password_reset_token(
            user_id=7,
            email="claire@example.com",
            password_hash=SAMPLE_HASH,
            expires_delta=timedelta(seconds=-5),
        ),
        create_password_reset_token(user_id=7, email="   ", password_hash=SAMPLE_HASH),
        _sign_raw_jwt(
            {
                "sub": "7",
                "purpose": "password_reset",
                "email": "claire@example.com",
                "exp": future_exp,
            }
        ),
    )
    for bad_reset in bad_resets:
        with pytest.raises(UnauthorizedException):
            decode_password_reset_token(bad_reset)


def test_forbidden_exception() -> None:
    exc = ForbiddenException()
    assert exc.status_code == 403 and exc.message == "Access forbidden"


def test_user_schemas_validation() -> None:
    reg = _make_user_reg(
        nom="  Dupont ",
        prenom=" Jean ",
        email="  Jean.Dupont@Example.com ",
        telephone="  0601020304 ",
        date_naissance=date(1998, 5, 14),
        commune_residence="  Saint-Denis  ",
        statut="  demandeur d'emploi  ",
        centres_interet="  emploi, mobilité  ",
    )
    assert reg.nom == "Dupont" and reg.prenom == "Jean"
    assert reg.email == "jean.dupont@example.com" and reg.telephone == "0601020304"
    assert reg.date_naissance == date(1998, 5, 14) and reg.commune_residence == "Saint-Denis"
    assert reg.statut == "demandeur d'emploi" and reg.centres_interet == "emploi, mobilité"
    assert reg.consentement_rgpd is True and reg.type_profil == TypeProfil.USAGER
    assert reg.usager_profile == UsagerProfile(statut_prioritaire=False, besoin_pmr=False)

    chauffeur = _make_user_reg(
        email="luc.martin@example.com",
        type_profil=TypeProfil.CHAUFFEUR,
        commune_residence="   ",
        chauffeur_profile=ChauffeurProfile(num_permis="PERM-93000", en_insertion=True),
    )
    assert chauffeur.statut == "habitant" and chauffeur.commune_residence is None
    assert chauffeur.chauffeur_profile is not None and chauffeur.usager_profile is None

    assert _make_user_reg(
        date_naissance=date(1900, 1, 1), centres_interet="a" * 1000
    ).date_naissance == date(1900, 1, 1)

    with pytest.raises(ValidationError):
        UserLogin(email="invalid-email", mot_de_passe=SAMPLE_SECRET)
    for invalid_kwargs in (
        {"nom": 123},
        {"consentement_rgpd": False},
        {"type_profil": TypeProfil.ADMIN},
        {"type_profil": TypeProfil.CHAUFFEUR, "usager_profile": UsagerProfile()},
        {"type_profil": TypeProfil.USAGER, "chauffeur_profile": ChauffeurProfile(num_permis="P1")},
        {"centres_interet": "a" * 1001},
        {"date_naissance": date(1899, 12, 31)},
        {"date_naissance": date.today() + timedelta(days=1)},
    ):
        with pytest.raises(ValidationError):
            _make_user_reg(**invalid_kwargs)
    with pytest.raises(ValidationError):
        UserRegister.model_validate(
            {"nom": "A", "prenom": "B", "email": "r@e.com", "mot_de_passe": SAMPLE_SECRET}
        )


def test_account_update_and_password_schemas() -> None:
    assert UserUpdate().model_fields_set == set()
    valid_update = UserUpdate(
        nom="  Diallo ",
        prenom=" Amina ",
        telephone="   ",
        date_naissance=date.today(),
        commune_residence="  Pantin  ",
        statut="  salarié  ",
        centres_interet="   ",
        usager_profile=UsagerProfile(statut_prioritaire=True, besoin_pmr=False),
    )
    assert valid_update.nom == "Diallo" and valid_update.prenom == "Amina"
    assert valid_update.telephone is None and valid_update.commune_residence == "Pantin"
    assert valid_update.statut == "salarié" and valid_update.centres_interet is None

    for bad_update in (
        {"nom": "   "},
        {"nom": None},
        {"prenom": None},
        {"centres_interet": "a" * 1001},
        {"date_naissance": date(1899, 12, 31)},
        {"date_naissance": date.today() + timedelta(days=1)},
        {"usager_profile": UsagerProfile(), "chauffeur_profile": ChauffeurProfile(num_permis="P1")},
    ):
        with pytest.raises(ValidationError):
            UserUpdate(**bad_update)

    sample_tok = "tok-1234567890-abcdef"  # noqa: S105
    change_req = ChangePasswordRequest(current_password=SAMPLE_SECRET, new_password=SAMPLE_SECRET)
    assert change_req.current_password == SAMPLE_SECRET
    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password=SAMPLE_SECRET, new_password="short")  # noqa: S106
    assert ForgotPasswordRequest(email="  Alice@Example.com ").email == "alice@example.com"
    with pytest.raises(ValidationError):
        ForgotPasswordRequest(email="not-an-email")
    assert ForgotPasswordResponse(message="Sent", reset_token=sample_tok).reset_token == sample_tok
    assert ForgotPasswordResponse(message="Sent").reset_token is None
    assert ResetPasswordRequest(token=sample_tok, new_password=SAMPLE_SECRET).token == sample_tok
    for bad_req in (
        {"token": sample_tok, "new_password": "short"},
        {"token": "short-tok", "new_password": SAMPLE_SECRET},
        {"token": "x" * 2049, "new_password": SAMPLE_SECRET},
    ):
        with pytest.raises(ValidationError):
            ResetPasswordRequest(**bad_req)


@pytest.mark.asyncio
async def test_in_memory_user_repository(user_repo: InMemoryUserRepository) -> None:
    assert await user_repo.get_by_id(999) is None
    assert await user_repo.get_by_email("missing@example.com") is None
    assert await user_repo.update(999, UserUpdate(nom="Ghost")) is None
    assert await user_repo.update_password(999, "new-hash") is False
    assert await user_repo.delete(999) is False

    user_in = _make_user_reg(
        prenom="Amina", email="amina@example.com", date_naissance=date(1999, 3, 10),
        commune_residence="Bobigny", statut="etudiante", centres_interet="formation, emploi",
    )  # fmt: skip
    created = await user_repo.create(user_in, "hashed-value")
    assert created.id_utilisateur == 1 and created.commune_residence == "Bobigny"
    read_proj = created.to_read()
    assert read_proj.email == "amina@example.com" and read_proj.date_naissance == date(1999, 3, 10)
    assert read_proj.commune_residence == "Bobigny" and read_proj.statut == "etudiante"
    assert read_proj.centres_interet == "formation, emploi"

    fetched_id = await user_repo.get_by_id(1)
    fetched_email = await user_repo.get_by_email("AMINA@EXAMPLE.COM")
    assert fetched_id is not None and fetched_id.id_utilisateur == 1
    assert fetched_email is not None and fetched_email.id_utilisateur == 1
    with pytest.raises(ConflictException):
        await user_repo.create(user_in, "hashed-value")

    updated = await user_repo.update(
        1,
        UserUpdate(
            nom="Diallo-Kone", telephone="0605040302", commune_residence="   ",
            usager_profile=UsagerProfile(statut_prioritaire=True, besoin_pmr=True),
        ),
    )  # fmt: skip
    assert updated is not None and updated.nom == "Diallo-Kone" and updated.prenom == "Amina"
    assert updated.telephone == "0605040302" and updated.commune_residence is None
    assert updated.usager_profile == UsagerProfile(statut_prioritaire=True, besoin_pmr=True)

    chauf_created = await user_repo.create(
        _make_user_reg(
            email="sam.morel@example.com", type_profil=TypeProfil.CHAUFFEUR,
            chauffeur_profile=ChauffeurProfile(num_permis="P93"),
        ),
        "chauf-hash",
    )  # fmt: skip
    chauf_updated = await user_repo.update(
        chauf_created.id_utilisateur,
        UserUpdate(chauffeur_profile=ChauffeurProfile(num_permis="P94", num_carte_vtc="VTC-94")),
    )
    assert chauf_updated is not None and chauf_updated.chauffeur_profile == ChauffeurProfile(
        num_permis="P94", num_carte_vtc="VTC-94"
    )

    mismatched_usager = await user_repo.update(
        1, UserUpdate(chauffeur_profile=ChauffeurProfile(num_permis="IGNORED"))
    )
    assert mismatched_usager is not None and mismatched_usager.chauffeur_profile is None
    mismatched_chauf = await user_repo.update(
        chauf_created.id_utilisateur,
        UserUpdate(usager_profile=UsagerProfile(statut_prioritaire=True)),
    )
    assert mismatched_chauf is not None and mismatched_chauf.usager_profile is None

    assert await user_repo.update_password(1, "new-hashed-value") is True
    after_pw = await user_repo.get_by_id(1)
    assert after_pw is not None and after_pw.mot_de_passe_hash == "new-hashed-value"
    assert await user_repo.delete(1) is True
    assert await user_repo.get_by_id(1) is None
    assert await user_repo.get_by_email("amina@example.com") is None


@pytest.mark.asyncio
async def test_mysql_user_repository_reads() -> None:
    tuple_row = (
        7, "Bernard", "Claire", "claire@example.com", "pbkdf2_sha256$600000$00$00", "0611223344",
        date(1995, 4, 12), "Bobigny", "habitant", "emploi, formation", "usager",
        datetime(2026, 11, 16, 10, 0, tzinfo=UTC), 1, 0, None, None, None, None,
    )  # fmt: skip
    fetch_cursor = StubCursor(one_row=tuple_row)
    fetch_conn = StubConnection(fetch_cursor)
    found = await MySQLUserRepository(lambda: fetch_conn).get_by_id(7)
    assert found is not None and found.id_utilisateur == 7
    assert found.date_naissance == date(1995, 4, 12) and found.commune_residence == "Bobigny"
    assert found.statut == "habitant" and found.centres_interet == "emploi, formation"
    assert found.usager_profile == UsagerProfile(statut_prioritaire=True, besoin_pmr=False)
    assert found.chauffeur_profile is None and fetch_cursor.closed and fetch_conn.closed

    dict_row = _make_user_row(
        id_utilisateur=8, nom="Kone", prenom="Moussa", email="moussa@example.com",
        telephone=None, commune_residence="Saint-Denis", statut="actif", type_profil="chauffeur",
        statut_prioritaire=None, besoin_pmr=None, num_permis="VTC-93", num_carte_vtc="CARD-93",
        en_insertion=1, statut_activite="actif",
    )  # fmt: skip
    found_email = await MySQLUserRepository(
        lambda: StubConnection(StubCursor(one_row=dict_row))
    ).get_by_email("MOUSSA@example.com")
    assert found_email is not None and found_email.date_naissance is None
    assert found_email.commune_residence == "Saint-Denis"
    assert found_email.chauffeur_profile == ChauffeurProfile(
        num_permis="VTC-93", num_carte_vtc="CARD-93", en_insertion=True, statut_activite="actif"
    )

    empty_repo = MySQLUserRepository(lambda: StubConnection(StubCursor(one_row=None)))
    assert await empty_repo.get_by_id(404) is None
    assert _coerce_date(date(2026, 11, 16)) == date(2026, 11, 16)
    assert isinstance(_coerce_date(None), date)


@pytest.mark.asyncio
async def test_mysql_user_repository_creates() -> None:
    insert_cursor = StubCursor(lastrowid=12)
    insert_conn = StubConnection(insert_cursor)
    created = await MySQLUserRepository(lambda: insert_conn).create(
        _make_user_reg(
            email="julie@example.com",
            date_naissance=date(2000, 1, 20),
            commune_residence="Pantin",
            statut="etudiante",
            centres_interet="numerique",
        ),
        "hash-1",
    )
    assert created.id_utilisateur == 12 and created.commune_residence == "Pantin"
    assert insert_conn.commits == 1 and len(insert_cursor.queries) == 2

    chauf_cursor = StubCursor(lastrowid=13)
    created_chauf = await MySQLUserRepository(lambda: StubConnection(chauf_cursor)).create(
        _make_user_reg(
            email="sam@example.com",
            type_profil=TypeProfil.CHAUFFEUR,
            chauffeur_profile=ChauffeurProfile(num_permis="P93"),
        ),
        "hash-2",
    )
    assert created_chauf.id_utilisateur == 13 and len(chauf_cursor.queries) == 2

    part_cursor = StubCursor(lastrowid=14)
    created_part = await MySQLUserRepository(lambda: StubConnection(part_cursor)).create(
        _make_user_reg(email="contact@pantin.fr", type_profil=TypeProfil.PARTENAIRE),
        "hash-3",
    )
    assert created_part.id_utilisateur == 14 and len(part_cursor.queries) == 1


@pytest.mark.asyncio
async def test_mysql_user_repository_updates() -> None:
    empty_repo = MySQLUserRepository(lambda: StubConnection(StubCursor(one_row=None)))
    assert await empty_repo.update(404, UserUpdate(nom="Missing")) is None

    usager_row = _make_user_row()
    write_cursor = StubCursor()
    write_conn = StubConnection(write_cursor)
    conns = iter([StubConnection(StubCursor(one_row=usager_row)), write_conn])
    updated_usager = await MySQLUserRepository(lambda: next(conns)).update(
        7,
        UserUpdate(
            commune_residence="Montreuil",
            usager_profile=UsagerProfile(statut_prioritaire=True, besoin_pmr=True),
        ),
    )
    assert updated_usager is not None and updated_usager.commune_residence == "Montreuil"
    assert updated_usager.usager_profile == UsagerProfile(statut_prioritaire=True, besoin_pmr=True)
    assert write_conn.commits == 1 and len(write_cursor.queries) == 2
    assert "INSERT INTO USAGER" in write_cursor.queries[1][0]
    assert "ON DUPLICATE KEY UPDATE" in write_cursor.queries[1][0]

    chauf_row = _make_user_row(
        id_utilisateur=8, type_profil="chauffeur", statut_prioritaire=None, besoin_pmr=None,
        num_permis="VTC-93", num_carte_vtc="CARD-93", en_insertion=1, statut_activite="actif",
    )  # fmt: skip
    chauf_cursor = StubCursor()
    chauf_conns = iter(
        [StubConnection(StubCursor(one_row=chauf_row)), StubConnection(chauf_cursor)]
    )
    updated_chauf = await MySQLUserRepository(lambda: next(chauf_conns)).update(
        8,
        UserUpdate(
            nom="Kone-Traore",
            chauffeur_profile=ChauffeurProfile(num_permis="VTC-99", en_insertion=False),
        ),
    )
    assert updated_chauf is not None and updated_chauf.nom == "Kone-Traore"
    assert updated_chauf.chauffeur_profile == ChauffeurProfile(
        num_permis="VTC-99", en_insertion=False
    )
    assert len(chauf_cursor.queries) == 2
    assert "INSERT INTO CHAUFFEUR" in chauf_cursor.queries[1][0]
    assert "ON DUPLICATE KEY UPDATE" in chauf_cursor.queries[1][0]

    plain_cursor = StubCursor()
    plain_conns = iter(
        [StubConnection(StubCursor(one_row=usager_row)), StubConnection(plain_cursor)]
    )
    plain_updated = await MySQLUserRepository(lambda: next(plain_conns)).update(
        7, UserUpdate(statut="salarie")
    )
    assert plain_updated is not None and plain_updated.statut == "salarie"
    assert len(plain_cursor.queries) == 1


@pytest.mark.asyncio
async def test_api_patch_me_upserts_missing_mysql_specialization() -> None:
    cases = [
        (
            _make_user_row(id_utilisateur=11, statut_prioritaire=None, besoin_pmr=None),
            {"usager_profile": {"statut_prioritaire": True, "besoin_pmr": True}},
            "INSERT INTO USAGER",
            "usager_profile",
        ),
        (
            _make_user_row(
                id_utilisateur=12, type_profil="chauffeur", statut_prioritaire=None, besoin_pmr=None
            ),
            {"chauffeur_profile": {"num_permis": "NEW-93", "en_insertion": True}},
            "INSERT INTO CHAUFFEUR",
            "chauffeur_profile",
        ),
    ]
    for db_row, patch_body, expected_sql, profile_key in cases:
        write_cursor = StubCursor()
        conns = iter(
            [StubConnection(StubCursor(one_row=db_row)) for _ in range(3)]
            + [StubConnection(write_cursor)]
        )
        repo = MySQLUserRepository(lambda stream=conns: next(stream))
        token = create_access_token(subject=db_row["id_utilisateur"])
        async with overridden_client({get_user_repository: lambda current=repo: current}) as ac:
            resp = await ac.patch(
                "/api/v1/auth/me", json=patch_body, headers={"Authorization": f"Bearer {token}"}
            )
        assert resp.status_code == 200
        assert resp.json()["data"][profile_key] is not None
        assert expected_sql in write_cursor.queries[1][0]
        assert "ON DUPLICATE KEY UPDATE" in write_cursor.queries[1][0]


@pytest.mark.asyncio
async def test_mysql_user_repository_password_and_delete() -> None:
    pw_conn = StubConnection(StubCursor(rowcount=1))
    assert await MySQLUserRepository(lambda: pw_conn).update_password(7, "hash-new") is True
    assert pw_conn.commits == 1

    pw_miss_conn = StubConnection(StubCursor(rowcount=0))
    assert await MySQLUserRepository(lambda: pw_miss_conn).update_password(404, "hash-new") is False

    del_conn = StubConnection(StubCursor(rowcount=1))
    assert await MySQLUserRepository(lambda: del_conn).delete(7) is True
    assert del_conn.commits == 1

    del_miss_conn = StubConnection(StubCursor(rowcount=0))
    assert await MySQLUserRepository(lambda: del_miss_conn).delete(404) is False


@pytest.mark.asyncio
async def test_mysql_user_repository_errors() -> None:
    user_in = _make_user_reg(email="dup@example.com", type_profil=TypeProfil.PARTENAIRE)

    for err in [
        MySQLErrorWithErrno(1062, "Duplicate entry"),
        Exception(1062, "Duplicate"),
        Exception("UNIQUE constraint failed: UTILISATEUR.email"),
    ]:
        err_conn = StubConnection(StubCursor(error=err))
        with pytest.raises(ConflictException):
            await MySQLUserRepository(lambda conn=err_conn: conn).create(user_in, "hash")
        assert err_conn.rollbacks == 1 and err_conn.closed is True

    generic_conn = StubConnection(StubCursor(error=RuntimeError("DB connection lost")))
    with pytest.raises(RuntimeError, match="DB connection lost"):
        await MySQLUserRepository(lambda: generic_conn).create(user_in, "hash")
    assert generic_conn.rollbacks == 1

    upd_read = StubConnection(StubCursor(one_row=_make_user_row()))
    upd_err = StubConnection(StubCursor(error=RuntimeError("Update failed")))
    upd_conns = iter([upd_read, upd_err])
    with pytest.raises(RuntimeError, match="Update failed"):
        await MySQLUserRepository(lambda: next(upd_conns)).update(7, UserUpdate(nom="Fail"))
    assert upd_err.rollbacks == 1 and upd_err.closed is True

    pw_err = StubConnection(StubCursor(error=RuntimeError("Password update failed")))
    with pytest.raises(RuntimeError, match="Password update failed"):
        await MySQLUserRepository(lambda: pw_err).update_password(7, "hash-2")
    assert pw_err.rollbacks == 1 and pw_err.closed is True

    del_err = StubConnection(StubCursor(error=RuntimeError("Delete failed")))
    with pytest.raises(RuntimeError, match="Delete failed"):
        await MySQLUserRepository(lambda: del_err).delete(7)
    assert del_err.rollbacks == 1 and del_err.closed is True


@pytest.mark.asyncio
async def test_auth_service_unit(
    user_repo: InMemoryUserRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AuthService(repository=user_repo)

    with pytest.raises(UnauthorizedException):
        await service.get_current_user(create_access_token(subject="not-an-int"))
    with pytest.raises(UnauthorizedException):
        await service.get_current_user(create_access_token(subject=999))
    with pytest.raises(NotFoundException):
        await service.update_profile(999, UserUpdate(nom="Missing"))
    with pytest.raises(NotFoundException):
        await service.change_password(
            999,
            ChangePasswordRequest(current_password=SAMPLE_SECRET, new_password=SAMPLE_SECRET),
        )
    with pytest.raises(NotFoundException):
        await service.delete_account(999)

    usager = await service.register_user(_make_user_reg(email="amina@example.com"))
    chauffeur = await service.register_user(
        _make_user_reg(
            email="sam@example.com",
            type_profil=TypeProfil.CHAUFFEUR,
            chauffeur_profile=ChauffeurProfile(num_permis="P93"),
        )
    )

    with pytest.raises(ValidationException):
        await service.update_profile(
            usager.id_utilisateur,
            UserUpdate(chauffeur_profile=ChauffeurProfile(num_permis="BAD")),
        )
    with pytest.raises(ValidationException):
        await service.update_profile(
            chauffeur.id_utilisateur,
            UserUpdate(usager_profile=UsagerProfile(statut_prioritaire=True)),
        )

    # Reset token validations at service layer
    future_exp = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
    bad_sub_reset = _sign_raw_jwt(
        {
            "sub": "not-an-int",
            "purpose": "password_reset",
            "email": "amina@example.com",
            "pwd_fp": "0" * 16,
            "exp": future_exp,
        }
    )
    with pytest.raises(UnauthorizedException):
        await service.reset_password(
            ResetPasswordRequest(token=bad_sub_reset, new_password=SAMPLE_SECRET)
        )

    wrong_email_reset = create_password_reset_token(
        user_id=usager.id_utilisateur, email="other@example.com", password_hash=SAMPLE_HASH
    )
    with pytest.raises(UnauthorizedException):
        await service.reset_password(
            ResetPasswordRequest(token=wrong_email_reset, new_password=SAMPLE_SECRET)
        )

    stale_reset = (await service.request_password_reset("amina@example.com")).reset_token
    assert stale_reset is not None
    await service.change_password(
        usager.id_utilisateur,
        ChangePasswordRequest(current_password=SAMPLE_SECRET, new_password=f"{SAMPLE_SECRET}2"),
    )
    with pytest.raises(UnauthorizedException):
        await service.reset_password(
            ResetPasswordRequest(token=stale_reset, new_password=f"{SAMPLE_SECRET}3")
        )

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    prod_resp = await service.request_password_reset("amina@example.com")
    assert prod_resp.reset_token is None

    await service.delete_account(chauffeur.id_utilisateur)
    assert await user_repo.get_by_id(chauffeur.id_utilisateur) is None


@pytest.mark.asyncio
async def test_api_register_login_and_me(auth_client: AsyncClient) -> None:
    register_payload = {
        "nom": "Karim",
        "prenom": "Benali",
        "email": "Karim.Benali@Example.com",
        "telephone": "0600000001",
        "date_naissance": "1997-08-21",
        "commune_residence": "Saint-Ouen",
        "statut": "demandeur d'emploi",
        "centres_interet": "logistique, emploi",
        "type_profil": "usager",
        "mot_de_passe": SAMPLE_SECRET,
        "consentement_rgpd": True,
        "usager_profile": {"statut_prioritaire": True, "besoin_pmr": False},
    }

    reg_resp = await auth_client.post("/api/v1/auth/register", json=register_payload)
    assert reg_resp.status_code == 201 and reg_resp.json()["success"] is True
    user_data = reg_resp.json()["data"]
    assert user_data["email"] == "karim.benali@example.com"
    assert user_data["commune_residence"] == "Saint-Ouen"
    assert "mot_de_passe_hash" not in user_data and "mot_de_passe" not in user_data
    assert user_data["usager_profile"]["statut_prioritaire"] is True

    dup_resp = await auth_client.post("/api/v1/auth/register", json=register_payload)
    assert dup_resp.status_code == 409 and dup_resp.json()["success"] is False

    for bad_fields in [
        {"email": "bad-email", "mot_de_passe": "short"},
        {"email": "norgpd@example.com", "consentement_rgpd": False},
        {"email": "adminreg@example.com", "type_profil": "admin"},
    ]:
        resp = await auth_client.post(
            "/api/v1/auth/register", json={**register_payload, **bad_fields}
        )
        assert resp.status_code == 422

    login_resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"email": "karim.benali@example.com", "mot_de_passe": SAMPLE_SECRET},
    )
    assert login_resp.status_code == 200 and login_resp.json()["success"] is True
    token_data = login_resp.json()["data"]
    assert token_data["token_type"] == "bearer"  # noqa: S105
    assert token_data["user"]["id_utilisateur"] == user_data["id_utilisateur"]
    access_token = token_data["access_token"]

    assert await _login_status(auth_client, "karim.benali@example.com", "WrongPassword!") == 401
    assert await _login_status(auth_client, "nobody@example.com", SAMPLE_SECRET) == 401

    me_resp = await auth_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"}
    )
    assert me_resp.status_code == 200 and me_resp.json()["success"] is True
    assert me_resp.json()["data"]["email"] == "karim.benali@example.com"

    assert (await auth_client.get("/api/v1/auth/me")).status_code == 401
    assert (
        await auth_client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc"})
    ).status_code == 401
    assert (
        await auth_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_api_register_rejects_non_usager_roles(auth_client: AsyncClient) -> None:
    payload = {
        "nom": "Traore", "prenom": "Issa", "email": "issa.traore@example.com",
        "type_profil": "chauffeur", "mot_de_passe": SAMPLE_SECRET, "consentement_rgpd": True,
        "chauffeur_profile": {
            "num_permis": "PERMIS-93100", "num_carte_vtc": "VTC-93100",
            "en_insertion": True, "statut_activite": "actif",
        },
    }  # fmt: skip
    resp = await auth_client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 422

    partenaire_payload = {
        "nom": "Traore", "prenom": "Issa", "email": "issa.partenaire@example.com",
        "type_profil": "partenaire", "mot_de_passe": SAMPLE_SECRET, "consentement_rgpd": True,
    }
    resp_part = await auth_client.post("/api/v1/auth/register", json=partenaire_payload)
    assert resp_part.status_code == 422


@pytest.mark.asyncio
async def test_api_patch_and_delete_me(auth_client: AsyncClient) -> None:
    assert (await auth_client.patch("/api/v1/auth/me", json={"nom": "NoAuth"})).status_code == 401
    assert (await auth_client.delete("/api/v1/auth/me")).status_code == 401

    token = await register_and_login(auth_client, "fatou@example.com", SAMPLE_SECRET)
    headers = {"Authorization": f"Bearer {token}"}

    patch_resp = await auth_client.patch(
        "/api/v1/auth/me",
        json={
            "commune_residence": "Aubervilliers",
            "centres_interet": "numerique, emploi",
            "usager_profile": {"statut_prioritaire": True, "besoin_pmr": True},
        },
        headers=headers,
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()["data"]
    assert patched["commune_residence"] == "Aubervilliers"
    assert patched["centres_interet"] == "numerique, emploi"
    assert patched["usager_profile"] == {"statut_prioritaire": True, "besoin_pmr": True}

    bad_profile_resp = await auth_client.patch(
        "/api/v1/auth/me",
        json={"chauffeur_profile": {"num_permis": "P93"}},
        headers=headers,
    )
    assert bad_profile_resp.status_code == 422

    del_resp = await auth_client.delete("/api/v1/auth/me", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["success"] is True and del_resp.json()["data"] is None
    assert (await auth_client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    assert await _login_status(auth_client, "fatou@example.com", SAMPLE_SECRET) == 401


@pytest.mark.asyncio
async def test_api_change_password_and_reset_flow(
    auth_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    email = "youssef@example.com"
    assert (
        await auth_client.post(
            "/api/v1/auth/change-password",
            json={"current_password": SAMPLE_SECRET, "new_password": "NewPassword123!"},
        )
    ).status_code == 401

    access_token = await register_and_login(auth_client, email, SAMPLE_SECRET)
    headers = {"Authorization": f"Bearer {access_token}"}

    wrong_change = await auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "WrongPassword!", "new_password": "ChangedPass123!"},
        headers=headers,
    )
    assert wrong_change.status_code == 401

    ok_change = await auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": SAMPLE_SECRET, "new_password": "ChangedPass123!"},
        headers=headers,
    )
    assert ok_change.status_code == 200 and ok_change.json()["data"] is None
    assert await _login_status(auth_client, email, SAMPLE_SECRET) == 401
    assert await _login_status(auth_client, email, "ChangedPass123!") == 200

    unknown_forgot = await auth_client.post(
        "/api/v1/auth/forgot-password", json={"email": "unknown@example.com"}
    )
    assert unknown_forgot.status_code == 200
    assert unknown_forgot.json()["data"]["reset_token"] is None

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    known_forgot = await auth_client.post("/api/v1/auth/forgot-password", json={"email": email})
    assert known_forgot.status_code == 200
    reset_token = known_forgot.json()["data"]["reset_token"]
    assert isinstance(reset_token, str)

    me_reset = await auth_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {reset_token}"}
    )
    assert me_reset.status_code == 401
    assert (
        await auth_client.post(
            "/api/v1/auth/reset-password",
            json={"token": "short-tok", "new_password": "FinalPass123!"},
        )
    ).status_code == 422
    for bad_token in (access_token, "tampered.jwt.token.invalid"):
        resp = await auth_client.post(
            "/api/v1/auth/reset-password",
            json={"token": bad_token, "new_password": "FinalPass123!"},
        )
        assert resp.status_code == 401

    reset_ok = await auth_client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "FinalPass123!"},
    )
    assert reset_ok.status_code == 200
    assert await _login_status(auth_client, email, "ChangedPass123!") == 401
    assert await _login_status(auth_client, email, "FinalPass123!") == 200
    assert (
        await auth_client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": "ReplayedPass123!"},
        )
    ).status_code == 401


@pytest.mark.asyncio
async def test_api_delete_me_cascades_favoris_and_demarches(
    auth_client: AsyncClient,
    favori_repo: InMemoryFavoriRepository,
    demarche_repo: InMemoryDemarcheRepository,
) -> None:
    tok_a = await register_and_login(auth_client, "a@example.com", SAMPLE_SECRET)
    tok_b = await register_and_login(auth_client, "b@example.com", SAMPLE_SECRET)
    user_a_headers = {"Authorization": f"Bearer {tok_a}"}
    user_b_headers = {"Authorization": f"Bearer {tok_b}"}

    for headers, ent_id in ((user_a_headers, 101), (user_b_headers, 202)):
        assert (
            await auth_client.post(
                "/api/v1/favoris",
                json={"type_entite": "emploi", "id_entite": ent_id},
                headers=headers,
            )
        ).status_code == 201
        assert (
            await auth_client.post(
                "/api/v1/demarches",
                json={"type_demarche": "candidature_emploi", "reference_id": ent_id},
                headers=headers,
            )
        ).status_code == 201

    user_a_id = (await auth_client.get("/api/v1/auth/me", headers=user_a_headers)).json()["data"][
        "id_utilisateur"
    ]
    assert len(await favori_repo.list_by_user(user_a_id)) == 1
    assert len(await demarche_repo.list_by_user(user_a_id)) == 1

    del_resp = await auth_client.delete("/api/v1/auth/me", headers=user_a_headers)
    assert del_resp.status_code == 200
    assert await favori_repo.list_by_user(user_a_id) == []
    assert await demarche_repo.list_by_user(user_a_id) == []
    assert (await auth_client.get("/api/v1/auth/me", headers=user_a_headers)).status_code == 401
    user_b_favs = await auth_client.get("/api/v1/favoris", headers=user_b_headers)
    user_b_dems = await auth_client.get("/api/v1/demarches", headers=user_b_headers)
    assert len(user_b_favs.json()["data"]) == 1 and len(user_b_dems.json()["data"]) == 1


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
        "host": "db", "port": 3307, "user": "ingeco_user",
        "password": "ingeco_pass", "database": "ingeco_db", "charset": "utf8mb4",
        "connect_timeout": 5,
    }  # fmt: skip

    monkeypatch.setattr(settings, "DATABASE_HOST", None)
    assert isinstance(get_user_repository(), InMemoryUserRepository)
