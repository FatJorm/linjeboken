"""Extract explicitly written traffic-place types from the linjebok PDFs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from pypdf import PdfReader

if TYPE_CHECKING:
    from linjebok_routes import Network


VERSION = 13
TYPES = frozenset({"dp", "dpd", "lp", "hp", "hst"})
PLACE_LINE = re.compile(
    r"^\s*=?\s*\d{1,4}\+\d{3,6}\s+"
    r"(?:(?:\d{1,3}(?:/\d{1,3})?|[xX\-–—])\s+)*"
    r"(?P<name>.+?)\s*\((?P<abbr>[^()]{1,10})\)\s*"
    r"\**\s*,?\s*\**\s*(?P<type>dpd|dp|lp|hp|hst)\b",
    re.IGNORECASE,
)
LOCATION_LINE = re.compile(
    r"^\s*=?\s*\d{1,4}\+\d{3,6}\s+"
    r"(?:(?:\d{1,3}(?:/\d{1,3})?|[xX\-–—])\s+)*"
    r"(?P<name>.+?)\s*\((?P<abbr>[^()]{1,10})\)"
    r"\s*\**\s*(?:,\s*\**\s*)?(?:(?:dpd|dp|lp|hp|hst)\b\s*\**)?\s*$",
    re.IGNORECASE,
)
LOCATION_CONTINUATION = re.compile(
    r"^\s*(?P<name>[^\d\s(=][^()]*)\s+\((?P<abbr>[^()]{1,10})\)"
    r"\s*\**\s*$",
    re.IGNORECASE,
)
STATION_SIGNAL = re.compile(
    r"^\s*\d{1,4}\+\d{3,6}\b[^\n]*?\b(?P<kind>Infsi|Msi)\s*\(\s*"
    r"(?P<abbr>[^\W\d_]+)(?:\s*(?=\d)|"
    r"\s+(?=(?-i:[A-ZÅÄÖ])(?:\s*\d+)?"
    r"(?:\s*/\s*(?:(?-i:[A-ZÅÄÖ])|\d+))?\s*[,)<]))",
    re.IGNORECASE,
)
SIGNAL_BOUNDARY = re.compile(
    r"^\s*\d{1,4}\+\d{3,6}\b[^\n]*?\b(?P<kind>Infsi|Ublsi)\s*\(",
    re.IGNORECASE,
)
STATION_LIMIT = re.compile(r"\bDriftplatsgräns\b", re.IGNORECASE)
SIGNAL_ANNOTATION = re.compile(r"^enl\.?\s+hsi\b", re.IGNORECASE)
PARENT_HEADER = re.compile(
    r"^\s*(?P<parent>[^\d(][^\n.()–—→]*?)\s+driftplats\s*(?:[.]|$)",
    re.IGNORECASE,
)
STATION_HEADER = re.compile(
    r"^\s*(?P<parent>[^\d(][^\n.()–—→]*?)\s+driftplats"
    r"(?:\s*\((?P<abbr>[^\W\d_]+)\))?\s*\.?\s*$",
    re.IGNORECASE,
)
SECTION_E = re.compile(
    r"(?:UNDERLAG\s+TILL\s+LINJEBOK\s+E\s*\d+|\bE\s*\d+\s+UNDERLAG\s+TILL\s+LINJEBOK)",
    re.IGNORECASE,
)
SCOPE_HEADER = re.compile(r"^\s*Omfattning av\s+(.+?)\s+driftplats\b", re.IGNORECASE)
PART_TABLE_HEADER = re.compile(r"^\s*Driftplatsdel(?:ar)?\s+Signatur\s+Märkskylt", re.IGNORECASE)
PART_TABLE_ROW = re.compile(
    r"^\s*(?P<name>.+?)\s+(?P<abbr>[^\W\d_]{1,10})\s+"
    r"(?:[^\W\d_]{1,10}|[”\"'])(?:\s*)$", re.IGNORECASE,
)


def parse_part_tables(text: str) -> list[tuple[str, str, str]]:
    """Read inline three-column tables; do not guess at separately extracted columns."""
    records = []
    parent = None
    in_table = False
    for line in text.splitlines():
        scope = SCOPE_HEADER.match(line)
        if scope:
            parent = scope.group(1).strip()
            in_table = False
        elif parent and PART_TABLE_HEADER.match(line):
            in_table = True
        elif in_table:
            row = PART_TABLE_ROW.fullmatch(line)
            if not row:
                in_table = False
            else:
                records.append((row["name"].strip(), row["abbr"], parent))
    return records


def _location_name_key(name: str) -> str:
    return re.sub(r"\s+c$", " central", " ".join(name.casefold().split()))


def _parent_name_key(name: str) -> str:
    key = " ".join(name.casefold().split())
    return key[:-1] if len(key) > 4 and key.endswith("s") and not key.endswith(("ss", "ås")) else key


def parse_places(text: str) -> list[tuple[str, str, str]]:
    from linjebok_routes import NON_PLACES

    places = []
    for line in text.splitlines():
        match = PLACE_LINE.match(line)
        if match:
            name = re.sub(r"^Växel\s*,?\s*", "", match["name"].strip(), flags=re.IGNORECASE)
            if name and not NON_PLACES.match(name):
                places.append((name, match["abbr"].strip(), match["type"].lower()))
    return places


def fingerprints(files: list[Path]) -> dict[str, str]:
    result = {}
    for path in files:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        result[path.name] = digest.hexdigest()
    return result


def extract(files: list[Path]) -> list[dict]:
    from linjebok_routes import NON_PLACES, page_label, split_route_title

    records: dict[tuple[str, str, str, str, str | None], set[tuple[str, int]]] = {}
    for path in files:
        reader = PdfReader(path)
        locations: dict[str, dict[str, dict[tuple[str, str], set[int]]]] = {}
        signals: dict[tuple[str, str], set[int]] = {}
        interval_start: int | None = None
        interval_places: list[tuple[str, str, int]] = []
        scope: tuple[str, str | None, int] | None = None
        scope_places: list[tuple[str, str, int]] = []
        previous_label: int | None = None
        previous_route: tuple[str, ...] | None = None
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if SECTION_E.search(text[:300]):
                for name, abbreviation, parent in parse_part_tables(text):
                    records.setdefault((name, abbreviation, "dpd", "explicit", parent), set()).add(
                        (path.name, number)
                    )
            label = page_label(text)
            if label is None:
                interval_start = None
                interval_places.clear()
                scope = None
                scope_places.clear()
                previous_label = None
                previous_route = None
                continue
            header = text.splitlines()[:8]
            route = next((title for line in header if (title := split_route_title(line))), None)
            if not (previous_label is not None and label == previous_label + 1
                    and route is not None and route == previous_route):
                interval_start = None
                interval_places.clear()
                scope = None
                scope_places.clear()
            previous_label, previous_route = label, route
            parents = {
                match["parent"].strip()
                for line in text.splitlines()
                if (match := PARENT_HEADER.match(line))
            }
            parent = next(iter(parents)) if len(parents) == 1 else None
            for name, abbreviation, kind in parse_places(text):
                records.setdefault((name, abbreviation, kind, "explicit", parent if kind == "dpd" else None), set()).add((path.name, number))
            for line in text.splitlines():
                if STATION_LIMIT.search(line):
                    if scope is not None:
                        parent_name, parent_code, start_page = scope
                        for name, abbreviation, place_page in scope_places:
                            if (_parent_name_key(name) != _parent_name_key(parent_name)
                                    and (not parent_code or abbreviation.casefold() != parent_code.casefold())):
                                records.setdefault((name, abbreviation, "dpd", "station_scope", parent_name), set()).update(
                                    (path.name, page) for page in {start_page, place_page, number}
                                )
                    scope = None
                    scope_places.clear()
                    interval_start = None
                    interval_places.clear()
                station = STATION_HEADER.fullmatch(line)
                if station:
                    station_name = station["parent"].strip()
                    station_code = station["abbr"]
                    if scope is None or _parent_name_key(scope[0]) != _parent_name_key(station_name):
                        scope = (station_name, station_code, number)
                        scope_places.clear()
                boundary = SIGNAL_BOUNDARY.match(line)
                signal = STATION_SIGNAL.match(line)
                if scope is not None and boundary and boundary["kind"].casefold() == "infsi":
                    if signal is None or scope[1] is None or signal["abbr"].casefold() != scope[1].casefold():
                        scope = None
                        scope_places.clear()
                if scope is not None and signal:
                    parent_name, parent_code, start_page = scope
                    if parent_code is None:
                        scope = (parent_name, signal["abbr"], start_page)
                if boundary:
                    if boundary["kind"].casefold() == "infsi":
                        interval_start = number
                        interval_places.clear()
                    elif interval_start is not None:
                        for name, abbreviation, place_page in interval_places:
                            records.setdefault((name, abbreviation, "dp", "signal_interval", None), set()).update(
                                (path.name, page) for page in {interval_start, place_page, number}
                            )
                        interval_start = None
                        interval_places.clear()
                if signal:
                    signals.setdefault((signal["abbr"].casefold(), signal["kind"].casefold()), set()).add(number)
                place = LOCATION_LINE.match(line) or LOCATION_CONTINUATION.match(line)
                if place and not station and not NON_PLACES.match(place["name"].strip()) and not SIGNAL_ANNOTATION.match(place["name"].strip()):
                    name = place["name"].strip()
                    abbreviation = place["abbr"].strip()
                    if scope is not None:
                        scope_places.append((name, abbreviation, number))
                    if interval_start is not None and not boundary:
                        interval_places.append((name, abbreviation, number))
                    locations.setdefault(abbreviation.casefold(), {}).setdefault(
                        _location_name_key(name), {}
                    ).setdefault((name, abbreviation), set()).add(number)
        for (abbreviation, kind), pages in signals.items():
            matches = locations.get(abbreviation, {})
            if len(matches) == 1:
                variants = next(iter(matches.values()))
                location_pages = set().union(*variants.values())
                for name, code in variants:
                    records.setdefault((name, code, "dp", kind, None), set()).update(
                        (path.name, page) for page in pages | location_pages
                    )
    return [
        {"name": name, "abbreviation": abbreviation, "type": kind, "evidence": evidence,
         "parent": parent,
         "sources": [{"file": filename, "page": page} for filename, page in sorted(sources)]}
        for (name, abbreviation, kind, evidence, parent), sources in sorted(
            records.items(), key=lambda item: tuple(value or "" for value in item[0])
        )
    ]


def read_records(data: object, hashes: dict[str, str]) -> list[dict]:
    if not isinstance(data, dict) or data.get("version") != VERSION or data.get("pdf_sha256") != hashes:
        raise ValueError("Trafikplatsfilen matchar inte aktuella PDF-filer.")
    records = data.get("records")
    if not isinstance(records, list) or not records or not all(
        isinstance(record, dict)
        and all(isinstance(record.get(key), str) and record[key] for key in ("name", "abbreviation"))
        and isinstance(record.get("type"), str) and record["type"] in TYPES
        and isinstance(record.get("evidence"), str) and record["evidence"] in {"explicit", "infsi", "msi", "signal_interval", "station_scope"}
        and (record["evidence"] == "explicit"
             or (record["evidence"] == "station_scope" and record["type"] == "dpd")
             or (record["evidence"] in {"infsi", "msi", "signal_interval"} and record["type"] == "dp"))
        and (record["evidence"] != "station_scope" or record.get("parent") is not None)
        and (record.get("parent") is None or (
            isinstance(record["parent"], str) and bool(record["parent"].strip())
            and record["type"] == "dpd" and record["evidence"] in {"explicit", "station_scope"}
        ))
        and isinstance(record.get("sources"), list) and bool(record["sources"])
        and all(isinstance(source, dict) and isinstance(source.get("file"), str)
                and source["file"] in hashes
                and isinstance(source.get("page"), int) and not isinstance(source["page"], bool)
                and source["page"] > 0 for source in record["sources"])
        for record in records
    ):
        raise ValueError("Trafikplatsfilen innehåller ogiltiga poster.")
    return records


def load_records(pdf_dir: Path) -> list[dict]:
    files = sorted(pdf_dir.glob("*.pdf"))
    if not files:
        raise FileNotFoundError(f"Inga linjeboks-PDF:er hittades i {pdf_dir}.")
    hashes = fingerprints(files)
    cache = pdf_dir.parent / "linjebok_types.json"
    if cache.exists():
        try:
            with cache.open(encoding="utf-8") as source:
                return read_records(json.load(source), hashes)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
            print(f"Bygger om {cache.name}: {error}", file=sys.stderr)

    records = extract(files)
    if sorted(pdf_dir.glob("*.pdf")) != files or fingerprints(files) != hashes:
        raise ValueError("Linjeböckerna ändrades under inläsningen. Försök igen.")
    if not records:
        raise ValueError("Inga trafikplatstyper hittades i linjeböckerna.")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=cache.parent, suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump({"version": VERSION, "pdf_sha256": hashes, "records": records},
                      temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        os.replace(temporary_path, cache)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return records


def apply_types(network: Network, records: list[dict]) -> None:
    from linjebok_routes import normalize, place_key

    network._route_cache.clear()
    network.linjebok_types.clear()
    network.linjebok_parents.clear()
    inferred: set[str] = set()
    inferred_parts: dict[str, set[str]] = {}
    for record in records:
        names = network.aliases.get(place_key(record["name"]), set())
        abbreviations = network.aliases.get(normalize(record["abbreviation"]), set())
        matches = {key for key in names & abbreviations
                   if place_key(network.names[key]) == place_key(record["name"])}
        if len(matches) == 1:
            key = next(iter(matches))
            if record["evidence"] in {"infsi", "msi", "signal_interval"}:
                inferred.add(key)
            elif record["evidence"] == "station_scope":
                inferred_parts.setdefault(key, set()).add(record["parent"])
            else:
                network.linjebok_types[key].add(record["type"])
                if record.get("parent"):
                    network.linjebok_parents[key].add(record["parent"])
    for key, parents in inferred_parts.items():
        if not network.linjebok_types.get(key, set()):
            network.linjebok_types[key].add("dpd")
            network.linjebok_parents[key].update(parents)
    for key in inferred:
        if not network.linjebok_types.get(key, set()):
            network.linjebok_types[key].add("dp")
    for key, parents in network.linjebok_parents.items():
        if len(parents) > 1 and len({_parent_name_key(parent) for parent in parents}) == 1:
            network.linjebok_parents[key] = {max(parents, key=lambda value: (len(value), value))}
