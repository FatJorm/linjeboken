"""Download Swedish sections of line from the European Railway Agency's RINF."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from linjebok_routes import Network, TrafficPlace


ENDPOINT = "https://graph.data.era.europa.eu/repositories/rinf-plus"
PREFIX = "PREFIX era: <http://data.europa.eu/949/> "
COUNTRY = "<http://publications.europa.eu/resource/authority/country/SWE>"
COUNT_QUERY = (
    "SELECT (COUNT(DISTINCT ?s) AS ?count) WHERE { "
    f"?s a era:SectionOfLine; era:inCountry {COUNTRY}. }}"
)
SECTIONS_QUERY = f"""
SELECT ?s ?a ?b ?an ?bn ?ac ?bc ?at ?bt ?len ?track ?dir WHERE {{
  ?s a era:SectionOfLine; era:inCountry {COUNTRY}.
  OPTIONAL {{ ?s era:opStart ?a. }}
  OPTIONAL {{ ?s era:opEnd ?b. }}
  OPTIONAL {{ ?a era:opName ?an. }}
  OPTIONAL {{ ?b era:opName ?bn. }}
  OPTIONAL {{ ?a era:uopid ?ac. }}
  OPTIONAL {{ ?b era:uopid ?bc. }}
  OPTIONAL {{ ?a era:opType ?at. }}
  OPTIONAL {{ ?b era:opType ?bt. }}
  OPTIONAL {{ ?s era:lengthOfSectionOfLine ?len. }}
  OPTIONAL {{
    ?s era:hasPart ?track. ?track a era:RunningTrack.
    OPTIONAL {{ ?track era:trackDirection ?dir. }}
  }}
}}
"""
DIRECTIONS = {
    "http://data.europa.eu/949/concepts/track-running-directions/10": "N",
    "http://data.europa.eu/949/concepts/track-running-directions/20": "O",
    "http://data.europa.eu/949/concepts/track-running-directions/30": "B",
}


def _query(query: str) -> list[dict]:
    url = ENDPOINT + "?" + urlencode({"query": PREFIX + query})
    request = Request(url, headers={"Accept": "application/sparql-results+json"})
    try:
        with urlopen(request, timeout=90) as response:
            data = json.load(response)
        bindings = data["results"]["bindings"]
        if not isinstance(bindings, list):
            raise ValueError("Ogiltigt svar från RINF.")
        return bindings
    except (URLError, TimeoutError, json.JSONDecodeError, KeyError) as error:
        raise ValueError(f"Kunde inte hämta RINF-data: {error}") from error


def _value(row: dict, key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, dict) or not isinstance(value.get("value"), str):
        raise ValueError(f"Ogiltigt RINF-fält: {key}.")
    return value["value"]


def _section_count() -> int:
    rows = _query(COUNT_QUERY)
    try:
        count = int(_value(rows[0], "count"))
    except (IndexError, TypeError, ValueError) as error:
        raise ValueError("RINF returnerade inte ett giltigt antal sträckor.") from error
    if count <= 0:
        raise ValueError("RINF rapporterar inga svenska sträckor.")
    return count


def network_from_rows(
    rows: list[dict], expected_count: int,
    network_type: type[Network], place_type: type[TrafficPlace],
) -> Network:
    sections: dict[str, list[dict]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Ogiltig rad i RINF-svaret.")
        section = _value(row, "s")
        if not section:
            raise ValueError("En RINF-sträcka saknar identitet.")
        sections.setdefault(section, []).append(row)
    if len(sections) != expected_count:
        raise ValueError("RINF-svaret är ofullständigt; antalet sträckor stämmer inte.")

    network = network_type()
    network.fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for section_rows in sections.values():
        values = {}
        for field in ("a", "b", "an", "bn", "ac", "bc", "len"):
            found = {_value(row, field) for row in section_rows} - {None}
            if len(found) > 1 and field not in {"an", "bn"}:
                raise ValueError(f"Motstridiga RINF-uppgifter för sträckans {field}.")
            values[field] = sorted(found) if field in {"an", "bn"} else next(iter(found), None)
        if any(not values[field] for field in ("a", "b", "an", "bn", "len")):
            network.skipped_sections += 1
            continue
        try:
            length = Decimal(values["len"])
            if not length.is_finite() or length <= 0:
                raise ValueError("Sträckans längd är inte positiv och ändlig.")
            metres = int((length * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError) as error:
            raise ValueError("Ogiltig längd i RINF.") from error
        if metres <= 0:
            raise ValueError("RINF-sträckan är kortare än en meter.")

        directions = set()
        missing_direction = False
        for row in section_rows:
            direction = _value(row, "dir")
            if direction:
                if direction not in DIRECTIONS:
                    raise ValueError(f"Okänd körriktning i RINF: {direction}")
                directions.add(DIRECTIONS[direction])
            else:
                missing_direction = True
        if missing_direction or not directions:
            network.skipped_sections += 1
            continue
        a, b = values["a"], values["b"]
        for key, names, code in ((a, values["an"], values["ac"]), (b, values["bn"], values["bc"])):
            abbreviation = code[2:] if code and code.startswith("SE") else ""
            for name in names:
                network.add_place(place_type(name, abbreviation), key)
        for key, field in ((a, "at"), (b, "bt")):
            network.place_types[key].update(
                value for row in section_rows if (value := _value(row, field))
            )
        if directions & {"N", "B"}:
            network.add_edge(a, b, metres)
        if directions & {"O", "B"}:
            network.add_edge(b, a, metres)
    if not network.distances:
        raise ValueError("RINF innehåller inga användbara sträckor.")
    return network


def fetch_network(network_type: type[Network], place_type: type[TrafficPlace]) -> Network:
    expected = _section_count()
    rows = _query(SECTIONS_QUERY)
    if _section_count() != expected:
        raise ValueError("RINF-data ändrades under hämtningen. Försök igen.")
    return network_from_rows(rows, expected, network_type, place_type)
