import unicodedata
from typing import Any

from app.schemas.mobilite_transport import AdresseSuggestionRead


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


LOCAL_93_CATALOGUE: tuple[AdresseSuggestionRead, ...] = (
    AdresseSuggestionRead(
        label="12 Rue de la République, 93200 Saint-Denis",
        commune="Saint-Denis",
        code_postal="93200",
        latitude=48.9362,
        longitude=2.3574,
    ),
    AdresseSuggestionRead(
        label="Place du Caquet (Gare RER D), 93200 Saint-Denis",
        commune="Saint-Denis",
        code_postal="93200",
        latitude=48.9355,
        longitude=2.3458,
    ),
    AdresseSuggestionRead(
        label="3 Esplanade Jean Moulin (Préfecture), 93000 Bobigny",
        commune="Bobigny",
        code_postal="93000",
        latitude=48.9086,
        longitude=2.4452,
    ),
    AdresseSuggestionRead(
        label="125 Avenue de Stalingrad (Hôpital Avicenne), 93000 Bobigny",
        commune="Bobigny",
        code_postal="93000",
        latitude=48.9145,
        longitude=2.4241,
    ),
    AdresseSuggestionRead(
        label="24 Rue de Paris (Croix de Chavaux), 93100 Montreuil",
        commune="Montreuil",
        code_postal="93100",
        latitude=48.8583,
        longitude=2.4357,
    ),
    AdresseSuggestionRead(
        label="1 Place Jean Jaurès (Mairie), 93100 Montreuil",
        commune="Montreuil",
        code_postal="93100",
        latitude=48.8638,
        longitude=2.4485,
    ),
    AdresseSuggestionRead(
        label="18 Avenue de la Gare, 93600 Aulnay-sous-Bois",
        commune="Aulnay-sous-Bois",
        code_postal="93600",
        latitude=48.9322,
        longitude=2.4956,
    ),
    AdresseSuggestionRead(
        label="Zone Paris Nord 2 — 22 Avenue des Nations, 93420 Villepinte",
        commune="Villepinte",
        code_postal="93420",
        latitude=48.9718,
        longitude=2.5174,
    ),
    AdresseSuggestionRead(
        label="2 Rue de la Commune de Paris, 93300 Aubervilliers",
        commune="Aubervilliers",
        code_postal="93300",
        latitude=48.9147,
        longitude=2.3832,
    ),
    AdresseSuggestionRead(
        label="84 Avenue Jean Lolive, 93500 Pantin",
        commune="Pantin",
        code_postal="93500",
        latitude=48.8948,
        longitude=2.4017,
    ),
    AdresseSuggestionRead(
        label="Esplanade Claude Fuzier, 93140 Bondy",
        commune="Bondy",
        code_postal="93140",
        latitude=48.9022,
        longitude=2.4828,
    ),
    AdresseSuggestionRead(
        label="28 Avenue du Général Leclerc, 93270 Sevran",
        commune="Sevran",
        code_postal="93270",
        latitude=48.9408,
        longitude=2.5256,
    ),
    AdresseSuggestionRead(
        label="200 Boulevard du Mont d'Est (RER A), 93160 Noisy-le-Grand",
        commune="Noisy-le-Grand",
        code_postal="93160",
        latitude=48.8398,
        longitude=2.5504,
    ),
    AdresseSuggestionRead(
        label="Avenue de la Division Leclerc (Gare RER B), 93150 Le Blanc-Mesnil",
        commune="Le Blanc-Mesnil",
        code_postal="93150",
        latitude=48.9325,
        longitude=2.4754,
    ),
    AdresseSuggestionRead(
        label="Place de l'Hôtel de Ville, 93700 Drancy",
        commune="Drancy",
        code_postal="93700",
        latitude=48.9233,
        longitude=2.4453,
    ),
    AdresseSuggestionRead(
        label="1 Place Gabriel Péri, 93120 La Courneuve",
        commune="La Courneuve",
        code_postal="93120",
        latitude=48.9322,
        longitude=2.3967,
    ),
    AdresseSuggestionRead(
        label="6 Avenue de la Liberté, 93240 Stains",
        commune="Stains",
        code_postal="93240",
        latitude=48.9553,
        longitude=2.3822,
    ),
    AdresseSuggestionRead(
        label="7 Place Jean Jaurès, 93400 Saint-Ouen-sur-Seine",
        commune="Saint-Ouen-sur-Seine",
        code_postal="93400",
        latitude=48.9119,
        longitude=2.3342,
    ),
    AdresseSuggestionRead(
        label="1 Rue Quétigny (Gare Épinay-Villetaneuse), 93800 Épinay-sur-Seine",
        commune="Épinay-sur-Seine",
        code_postal="93800",
        latitude=48.9585,
        longitude=2.3289,
    ),
    AdresseSuggestionRead(
        label="16 Avenue du Général de Gaulle (Rosny 2), 93110 Rosny-sous-Bois",
        commune="Rosny-sous-Bois",
        code_postal="93110",
        latitude=48.8806,
        longitude=2.4813,
    ),
)


def suggest_local_addresses(query: str, limit: int = 8) -> list[AdresseSuggestionRead]:
    """Return curated Seine-Saint-Denis addresses matching query (or top entries if empty)."""
    normalized = _strip_accents(query)
    if not normalized:
        return list(LOCAL_93_CATALOGUE[:limit])
    tokens = [tok for tok in normalized.split() if tok]
    matches: list[AdresseSuggestionRead] = []
    for item in LOCAL_93_CATALOGUE:
        haystack = _strip_accents(f"{item.label} {item.commune} {item.code_postal}")
        if all(tok in haystack for tok in tokens):
            matches.append(item)
            if len(matches) >= limit:
                break
    return matches


def parse_ban_feature(feature: dict[str, Any]) -> AdresseSuggestionRead | None:
    """Parse one GeoJSON feature from api-adresse.data.gouv.fr into AdresseSuggestionRead."""
    coords = feature.get("geometry", {}).get("coordinates") or []
    props = feature.get("properties") or {}
    label = str(props.get("label") or "").strip()
    if len(coords) < 2 or not label:
        return None
    commune = str(props.get("city") or "").strip() or "Île-de-France"
    code_postal = str(props.get("postcode") or "").strip()
    contexte = str(props.get("context") or "93, Seine-Saint-Denis, Île-de-France").strip()
    return AdresseSuggestionRead(
        label=label,
        commune=commune,
        code_postal=code_postal,
        latitude=float(coords[1]),
        longitude=float(coords[0]),
        contexte=contexte,
        source="ban",
    )


def merge_suggestions(
    primary: list[AdresseSuggestionRead],
    secondary: list[AdresseSuggestionRead],
    limit: int = 8,
) -> list[AdresseSuggestionRead]:
    """Merge primary and secondary suggestions without duplicate labels."""
    seen: set[str] = set()
    merged: list[AdresseSuggestionRead] = []
    for item in (*primary, *secondary):
        key = _strip_accents(item.label)
        if key not in seen:
            seen.add(key)
            merged.append(item)
            if len(merged) >= limit:
                break
    return merged
