from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pymysql
import pytest

from app.core.config import settings
from app.repositories.memory_offer_repository import get_offer_repository
from app.repositories.mysql_mobilite_transport_repository import MySQLMobiliteTransportRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.mobilite_transport import StatutActiviteChauffeur, StatutTrajet
from tests.helpers import StubConnection, StubCursor, overridden_client


class _FailingOfferRepository:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    async def list_all(self) -> list[Any]:
        raise self._exc


def test_open_mysql_connection_uses_configured_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_connect(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "fake-conn"

    monkeypatch.setattr(pymysql, "connect", fake_connect)
    monkeypatch.setattr(settings, "DATABASE_HOST", "db")
    monkeypatch.setattr(settings, "DATABASE_PORT", 3306)
    monkeypatch.setattr(settings, "DATABASE_USER", "ingeco_user")
    monkeypatch.setattr(settings, "DATABASE_PASSWORD", "ingeco_pass")  # noqa: S106
    monkeypatch.setattr(settings, "DATABASE_NAME", "ingeco_db")
    monkeypatch.setattr(settings, "DATABASE_CONNECT_TIMEOUT", 5)

    assert open_mysql_connection() == "fake-conn"
    assert captured["connect_timeout"] == 5


@pytest.mark.asyncio
async def test_health_endpoint_reports_in_memory_connected_and_degraded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with overridden_client({}) as client:
        monkeypatch.setattr(settings, "DATABASE_HOST", None)
        res_mem = await client.get("/health")
        assert res_mem.status_code == 200
        assert res_mem.json()["status"] == "ok"
        assert res_mem.json()["database"] == "in_memory"

        monkeypatch.setattr(settings, "DATABASE_HOST", "db")
        ok_cursor = StubCursor(one_row=(1,))
        monkeypatch.setattr(
            "app.main.open_mysql_connection",
            lambda: StubConnection(ok_cursor),
        )
        res_ok = await client.get("/health")
        assert res_ok.status_code == 200
        assert res_ok.json()["status"] == "ok"
        assert res_ok.json()["database"] == "connected"
        assert ("SELECT 1", ()) in ok_cursor.queries

        def fail_connect() -> Any:
            raise pymysql.err.OperationalError(2003, "Can't connect to MySQL server on 'db'")

        monkeypatch.setattr("app.main.open_mysql_connection", fail_connect)
        res_down = await client.get("/health")
        assert res_down.status_code == 503
        assert res_down.json()["status"] == "degraded"
        assert res_down.json()["database"] == "disconnected"


@pytest.mark.asyncio
async def test_mysql_errors_return_sanitized_json_responses() -> None:
    op_err = pymysql.err.OperationalError(2003, "Can't connect to MySQL server on 'db'")
    async with overridden_client(
        {get_offer_repository: lambda: _FailingOfferRepository(op_err)}
    ) as client:
        res_503 = await client.get("/api/v1/offers")
        assert res_503.status_code == 503
        body_503 = res_503.json()
        assert body_503 == {
            "success": False,
            "error": "Service de base de données temporairement indisponible.",
            "details": None,
        }
        assert "db" not in res_503.text

    prog_err = pymysql.err.ProgrammingError(1146, "Table 'ingeco_db.OFFRE_EMPLOI' doesn't exist")
    async with overridden_client(
        {get_offer_repository: lambda: _FailingOfferRepository(prog_err)}
    ) as client:
        res_500 = await client.get("/api/v1/offers")
        assert res_500.status_code == 500
        body_500 = res_500.json()
        assert body_500 == {
            "success": False,
            "error": "Erreur interne de base de données.",
            "details": None,
        }
        assert "OFFRE_EMPLOI" not in res_500.text


def _legacy_trajet_row(trajet_id: int, raw_status: str) -> tuple[Any, ...]:
    return (
        trajet_id,
        "web",
        "12 Rue de Paris, 93200 Saint-Denis",
        "3 Esplanade Jean Moulin, Bobigny",
        datetime.now() + timedelta(hours=2),
        raw_status,
        Decimal("12.00"),
        Decimal("12.00"),
        None,
        5,
        None,
        None,
        "Karim Benali",
        None,
        None,
    )


@pytest.mark.asyncio
async def test_mysql_transport_legacy_status_and_chauffeur_mappings() -> None:
    rows = [
        _legacy_trajet_row(1, "demande"),
        _legacy_trajet_row(2, "accepte"),
        _legacy_trajet_row(3, "en_cours"),
        _legacy_trajet_row(4, "termine"),
        _legacy_trajet_row(5, "annule"),
    ]
    repo = MySQLMobiliteTransportRepository(lambda: StubConnection(StubCursor(rows=rows)))
    trajets = await repo.list_all_trajets()
    assert [t.statut_trajet for t in trajets] == [
        StatutTrajet.EN_ATTENTE,
        StatutTrajet.CONFIRMEE,
        StatutTrajet.EN_COURS,
        StatutTrajet.TERMINEE,
        StatutTrajet.ANNULEE,
    ]

    for statut, expected_sql_values in (
        (StatutTrajet.CONFIRMEE, ("confirmee", "accepte")),
        (StatutTrajet.TERMINEE, ("terminee", "termine")),
        (StatutTrajet.ANNULEE, ("annulee", "annule")),
    ):
        filter_cursor = StubCursor(rows=[])
        filter_repo = MySQLMobiliteTransportRepository(lambda c=filter_cursor: StubConnection(c))
        await filter_repo.list_all_trajets(statut=statut)
        sql, params = filter_cursor.queries[0]
        assert "t.statut_trajet IN (%s, %s)" in sql
        assert tuple(params) == expected_sql_values

    offline_driver_row = (
        7,
        "93-PERM-007",
        None,
        "oui",
        "hors_ligne",
        None,
        None,
        None,
        None,
        None,
        None,
    )
    profil = await MySQLMobiliteTransportRepository(
        lambda: StubConnection(StubCursor(one_row=offline_driver_row))
    ).get_chauffeur_profil(7)
    assert profil is not None
    assert profil.statut_activite == StatutActiviteChauffeur.HORS_SERVICE
