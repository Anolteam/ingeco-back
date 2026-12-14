import hashlib
import math
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx

from app.repositories.address_catalog import (
    LOCAL_93_CATALOGUE,
    merge_suggestions,
    parse_ban_feature,
    suggest_local_addresses,
)
from app.schemas.mobilite_transport import AdresseSuggestionRead, ItineraireRead

_BAN_SEARCH_URL = "https://api-adresse.data.gouv.fr/search/"
_BAN_REVERSE_URL = "https://api-adresse.data.gouv.fr/reverse/"
_OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving"
_MAX_CACHE_ENTRIES = 512

_COMMUNE_COORDS: dict[str, tuple[float, float, str]] = {
    "saint-denis": (48.9362, 2.3574, "Saint-Denis (93200)"),
    "saint-ouen": (48.9119, 2.3342, "Saint-Ouen-sur-Seine (93400)"),
    "bobigny": (48.9086, 2.4452, "Bobigny (93000)"),
    "montreuil": (48.8638, 2.4485, "Montreuil (93100)"),
    "aubervilliers": (48.9147, 2.3832, "Aubervilliers (93300)"),
    "aulnay-sous-bois": (48.9386, 2.4906, "Aulnay-sous-Bois (93600)"),
    "blanc-mesnil": (48.9383, 2.4631, "Le Blanc-Mesnil (93150)"),
    "bondy": (48.9022, 2.4828, "Bondy (93140)"),
    "pantin": (48.8948, 2.4017, "Pantin (93500)"),
    "sevran": (48.9408, 2.5256, "Sevran (93270)"),
    "stains": (48.9553, 2.3822, "Stains (93240)"),
    "la courneuve": (48.9322, 2.3967, "La Courneuve (93120)"),
    "noisy-le-grand": (48.8478, 2.5528, "Noisy-le-Grand (93160)"),
    "noisy-le-sec": (48.8897, 2.4536, "Noisy-le-Sec (93130)"),
    "drancy": (48.9233, 2.4453, "Drancy (93700)"),
    "tremblay": (48.9503, 2.5722, "Tremblay-en-France (93290)"),
    "roissy": (49.0097, 2.5479, "Roissy CDG / Tremblay (93290)"),
    "villepinte": (48.9606, 2.5364, "Villepinte (93420)"),
    "gagny": (48.8833, 2.5333, "Gagny (93220)"),
    "livry-gargan": (48.9189, 2.5361, "Livry-Gargan (93190)"),
    "epinay": (48.9553, 2.3092, "Épinay-sur-Seine (93800)"),
    "bagnolet": (48.8692, 2.4181, "Bagnolet (93170)"),
    "rosny": (48.8731, 2.4853, "Rosny-sous-Bois (93110)"),
}

_MODIFIER_LABELS: dict[str, str] = {
    "right": "Tourner à droite",
    "sharp right": "Tourner fortement à droite",
    "slight right": "Serrer à droite",
    "left": "Tourner à gauche",
    "sharp left": "Tourner fortement à gauche",
    "slight left": "Serrer à gauche",
    "straight": "Continuer tout droit",
    "uturn": "Faire demi-tour",
}


def compute_solidarity_fare(distance_km: float) -> Decimal:
    """Compute subsidized solidarity ride fare: 3.00 € base + 0.60 €/km."""
    raw = Decimal("3.00") + Decimal(str(round(distance_km, 2))) * Decimal("0.60")
    return raw.quantize(Decimal("0.01"))


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a_val = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius_km * math.atan2(math.sqrt(a_val), math.sqrt(1 - a_val))


haversine_km = _haversine_km


def clean_ban_query(address: str) -> str:
    """Strip synthetic 93000 postal codes that conflict with non-Bobigny communes."""
    stripped = address.strip()
    if "93000" in stripped and "bobigny" not in stripped.lower():
        without_cp = re.sub(r"\b93000\b\s*", "", stripped)
        return re.sub(r"\s{2,}", " ", re.sub(r",\s*,+", ",", without_cp)).strip(" ,")
    return stripped


def resolve_local_point(address: str) -> tuple[float, float, str]:
    """Resolve an address deterministically to distinct 93 territory coordinates."""
    normalized = address.strip().lower().replace("é", "e")
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    for key, (lat, lon, label) in _COMMUNE_COORDS.items():
        if key in normalized:
            street_lat = (digest[2] / 255.0 - 0.5) * 0.009
            street_lon = (digest[3] / 255.0 - 0.5) * 0.013
            return (
                round(lat + street_lat, 5),
                round(lon + street_lon, 5),
                f"{address.strip()} — {label}",
            )
    lat_offset = (digest[0] / 255.0 - 0.5) * 0.06
    lon_offset = (digest[1] / 255.0 - 0.5) * 0.12
    return (
        round(48.915 + lat_offset, 5),
        round(2.435 + lon_offset, 5),
        f"{address.strip()} (Seine-Saint-Denis 93)",
    )


def _interpolate_polyline(
    start: tuple[float, float],
    end: tuple[float, float],
    segments: int = 5,
) -> list[tuple[float, float]]:
    lat1, lon1 = start
    lat2, lon2 = end
    points: list[tuple[float, float]] = []
    for idx in range(segments + 1):
        t = idx / segments
        curve = math.sin(math.pi * t) * 0.0025
        points.append(
            (
                round(lat1 + (lat2 - lat1) * t + curve, 5),
                round(lon1 + (lon2 - lon1) * t - curve * 0.6, 5),
            )
        )
    return points


def build_local_fallback_route(adresse_depart: str, adresse_arrivee: str) -> ItineraireRead:
    """Build a deterministic route estimate using distinct origin/destination coordinates."""
    lat1, lon1, label1 = resolve_local_point(adresse_depart)
    lat2, lon2, label2 = resolve_local_point(adresse_arrivee)
    if abs(lat1 - lat2) < 0.0005 and abs(lon1 - lon2) < 0.0005:
        lat2 = round(lat2 + 0.012, 5)
        lon2 = round(lon2 + 0.015, 5)
    crow_km = _haversine_km(lat1, lon1, lat2, lon2)
    road_km = max(round(crow_km * 1.28, 2), 1.2)
    duration_min = max(int(round((road_km / 24.0) * 60.0)), 5)
    return ItineraireRead(
        adresse_depart_resolue=label1,
        adresse_arrivee_resolue=label2,
        depart_lat=lat1,
        depart_lon=lon1,
        arrivee_lat=lat2,
        arrivee_lon=lon2,
        distance_km=road_km,
        duree_minutes=duration_min,
        geometrie=_interpolate_polyline((lat1, lon1), (lat2, lon2)),
        etapes=[
            f"Prise en charge au point de départ : {label1}.",
            f"Trajet routier estimé sur le réseau 93 ({road_km:.1f} km).",
            f"Dépose à destination : {label2}.",
        ],
        tarif_solidaire_estime=compute_solidarity_fare(road_km),
        source_calcul="estimation_locale",
    )


def _format_distance_fr(dist_m: float) -> str:
    if dist_m >= 1000.0:
        return f"{dist_m / 1000.0:.1f} km"
    return f"{max(int(round(dist_m)), 50)} m"


def _format_step_instruction(
    step: dict[str, Any],
    depart_label: str,
    arrivee_label: str,
) -> str | None:
    maneuver = step.get("maneuver") or {}
    m_type = str(maneuver.get("type") or "")
    modifier = str(maneuver.get("modifier") or "")
    name = str(step.get("name") or "").strip()
    dist_txt = _format_distance_fr(float(step.get("distance") or 0.0))

    if m_type == "depart":
        road = f" sur {name}" if name else ""
        return f"Départ de {depart_label}{road}."
    if m_type == "arrive":
        return f"Arrivée à {arrivee_label}."
    if m_type in ("roundabout", "rotary"):
        exit_num = maneuver.get("exit")
        exit_txt = f"prendre la {exit_num}e sortie" if exit_num else "traverser le rond-point"
        road = f" vers {name}" if name else ""
        return f"Au rond-point, {exit_txt}{road} ({dist_txt})."
    action = _MODIFIER_LABELS.get(modifier, "Continuer")
    if name:
        return f"{action} sur {name} ({dist_txt})."
    if m_type in ("turn", "fork", "on ramp", "off ramp"):
        return f"{action} pendant {dist_txt}."
    return None


def _format_osrm_steps(route: dict[str, Any], depart_label: str, arrivee_label: str) -> list[str]:
    legs = route.get("legs") or []
    steps: list[str] = []
    if legs and isinstance(legs[0], dict):
        for step in legs[0].get("steps") or []:
            formatted = _format_step_instruction(step, depart_label, arrivee_label)
            if formatted:
                steps.append(formatted)
    if not steps:
        steps = [f"Départ de {depart_label}.", f"Arrivée à {arrivee_label}."]
    return steps[:12]


class IRoutingGateway(ABC):
    """Outbound port for geocoding addresses and calculating driving itineraries."""

    @abstractmethod
    async def compute_route(self, adresse_depart: str, adresse_arrivee: str) -> ItineraireRead:
        """Compute coordinates, road distance, duration, geometry and solidarity fare."""

    @abstractmethod
    async def suggest_addresses(self, query: str, limit: int = 8) -> list[AdresseSuggestionRead]:
        """Return autocomplete address suggestions matching a partial user query."""

    @abstractmethod
    async def reverse_geocode(self, latitude: float, longitude: float) -> AdresseSuggestionRead:
        """Resolve GPS coordinates to the nearest verified territorial address."""


class DeterministicRoutingFallback(IRoutingGateway):
    """Offline-safe deterministic routing estimator centered on Seine-Saint-Denis (93)."""

    async def compute_route(self, adresse_depart: str, adresse_arrivee: str) -> ItineraireRead:
        return build_local_fallback_route(adresse_depart, adresse_arrivee)

    async def suggest_addresses(self, query: str, limit: int = 8) -> list[AdresseSuggestionRead]:
        return suggest_local_addresses(query, limit=limit)

    async def reverse_geocode(self, latitude: float, longitude: float) -> AdresseSuggestionRead:
        nearest = min(
            LOCAL_93_CATALOGUE,
            key=lambda item: _haversine_km(latitude, longitude, item.latitude, item.longitude),
        )
        return AdresseSuggestionRead(
            label=nearest.label,
            commune=nearest.commune,
            code_postal=nearest.code_postal,
            latitude=round(latitude, 6),
            longitude=round(longitude, 6),
            contexte=nearest.contexte,
            source="catalogue_93",
        )


def _parse_osrm_route(
    best: dict[str, Any],
    origin: tuple[float, float, str],
    destination: tuple[float, float, str],
) -> ItineraireRead:
    lat1, lon1, label1 = origin
    lat2, lon2, label2 = destination
    raw_coords = best.get("geometry", {}).get("coordinates") or []
    polyline = [(float(pt[1]), float(pt[0])) for pt in raw_coords if len(pt) >= 2]
    if len(polyline) < 2:
        polyline = [(lat1, lon1), (lat2, lon2)]
    distance_km = max(round(float(best.get("distance") or 0.0) / 1000.0, 2), 0.2)
    duree_minutes = max(int(round(float(best.get("duration") or 0.0) / 60.0)), 1)
    return ItineraireRead(
        adresse_depart_resolue=label1,
        adresse_arrivee_resolue=label2,
        depart_lat=lat1,
        depart_lon=lon1,
        arrivee_lat=lat2,
        arrivee_lon=lon2,
        distance_km=distance_km,
        duree_minutes=duree_minutes,
        geometrie=polyline,
        etapes=_format_osrm_steps(best, label1, label2),
        tarif_solidaire_estime=compute_solidarity_fare(distance_km),
        source_calcul="osrm",
    )


class OsrmBanRoutingGateway(IRoutingGateway):
    """Map API gateway combining French BAN geocoding and OSRM road routing with safe fallback."""

    def __init__(
        self,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        fallback: IRoutingGateway | None = None,
    ) -> None:
        self._client_factory = client_factory or (
            lambda: httpx.AsyncClient(
                timeout=8.0,
                headers={"User-Agent": "IngecoConnect-Mobilite93/1.0"},
            )
        )
        self._fallback = fallback or DeterministicRoutingFallback()
        self._geocode_cache: dict[str, tuple[float, float, str]] = {}
        self._route_cache: dict[tuple[str, str], ItineraireRead] = {}
        self._suggest_cache: dict[tuple[str, int], list[AdresseSuggestionRead]] = {}
        self._reverse_cache: dict[tuple[float, float], AdresseSuggestionRead] = {}

    async def reverse_geocode(self, latitude: float, longitude: float) -> AdresseSuggestionRead:
        cache_key = (round(latitude, 4), round(longitude, 4))
        cached = self._reverse_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            async with self._client_factory() as client:
                response = await client.get(
                    _BAN_REVERSE_URL,
                    params={"lat": latitude, "lon": longitude},
                )
                response.raise_for_status()
                features = response.json().get("features") or []
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return await self._fallback.reverse_geocode(latitude, longitude)

        parsed = parse_ban_feature(features[0]) if features else None
        resolved = (
            parsed
            if parsed is not None
            else await self._fallback.reverse_geocode(latitude, longitude)
        )
        if len(self._reverse_cache) >= _MAX_CACHE_ENTRIES:
            self._reverse_cache.clear()
        self._reverse_cache[cache_key] = resolved
        return resolved

    async def suggest_addresses(self, query: str, limit: int = 8) -> list[AdresseSuggestionRead]:
        cleaned = clean_ban_query(query)
        local_hits = suggest_local_addresses(cleaned, limit=limit)
        if len(cleaned) < 2:
            return local_hits
        cache_key = (cleaned.lower(), limit)
        cached = self._suggest_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            async with self._client_factory() as client:
                response = await client.get(
                    _BAN_SEARCH_URL,
                    params={"q": cleaned, "limit": limit, "lat": 48.915, "lon": 2.435},
                )
                response.raise_for_status()
                features = response.json().get("features") or []
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return local_hits

        ban_hits = [parsed for feat in features if (parsed := parse_ban_feature(feat)) is not None]
        merged = merge_suggestions(ban_hits, local_hits, limit=limit)
        if len(self._suggest_cache) >= _MAX_CACHE_ENTRIES:
            self._suggest_cache.clear()
        self._suggest_cache[cache_key] = merged
        return merged

    @staticmethod
    async def _geocode(client: httpx.AsyncClient, address: str) -> tuple[float, float, str] | None:
        response = await client.get(
            _BAN_SEARCH_URL,
            params={"q": clean_ban_query(address), "limit": 1, "lat": 48.915, "lon": 2.435},
        )
        response.raise_for_status()
        features = response.json().get("features") or []
        if not features:
            return None
        first = features[0]
        coords = first.get("geometry", {}).get("coordinates") or []
        if len(coords) < 2:
            return None
        lon, lat = float(coords[0]), float(coords[1])
        label = str(first.get("properties", {}).get("label") or address)
        return lat, lon, label

    async def _resolve_point_with_fallback(
        self,
        client: httpx.AsyncClient,
        address: str,
    ) -> tuple[float, float, str]:
        cache_key = address.strip().lower()
        cached = self._geocode_cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            geocoded = await self._geocode(client, address)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            geocoded = None
        resolved = geocoded if geocoded is not None else resolve_local_point(address)
        if len(self._geocode_cache) >= _MAX_CACHE_ENTRIES:
            self._geocode_cache.clear()
        self._geocode_cache[cache_key] = resolved
        return resolved

    async def compute_route(self, adresse_depart: str, adresse_arrivee: str) -> ItineraireRead:
        route_key = (adresse_depart.strip().lower(), adresse_arrivee.strip().lower())
        cached_route = self._route_cache.get(route_key)
        if cached_route is not None:
            return cached_route
        try:
            async with self._client_factory() as client:
                origin = await self._resolve_point_with_fallback(client, adresse_depart)
                destination = await self._resolve_point_with_fallback(client, adresse_arrivee)
                if (
                    abs(origin[0] - destination[0]) < 0.0005
                    and abs(origin[1] - destination[1]) < 0.0005
                ):
                    destination = (
                        round(destination[0] + 0.012, 5),
                        round(destination[1] + 0.015, 5),
                        destination[2],
                    )

                osrm_url = (
                    f"{_OSRM_ROUTE_URL}/{origin[1]},{origin[0]};{destination[1]},{destination[0]}"
                )
                route_resp = await client.get(
                    osrm_url,
                    params={"overview": "full", "geometries": "geojson", "steps": "true"},
                )
                route_resp.raise_for_status()
                payload = route_resp.json()
                routes = payload.get("routes") or []
                if payload.get("code") != "Ok" or not routes:
                    return await self._fallback.compute_route(adresse_depart, adresse_arrivee)
                computed = _parse_osrm_route(routes[0], origin, destination)
                if len(self._route_cache) >= _MAX_CACHE_ENTRIES:
                    self._route_cache.clear()
                self._route_cache[route_key] = computed
                return computed
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return await self._fallback.compute_route(adresse_depart, adresse_arrivee)


_global_routing_gateway = OsrmBanRoutingGateway()


def get_routing_gateway() -> IRoutingGateway:
    return _global_routing_gateway
