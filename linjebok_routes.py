#!/usr/bin/env python3
"""Find distance-ranked routes using ERA's railway infrastructure data."""

from __future__ import annotations

import argparse
import heapq
import itertools
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

try:
    from pypdf import PdfReader
except ImportError:
    print("Saknar beroendet pypdf. Installera det med: py -m pip install -r requirements.txt")
    raise SystemExit(1)


ROOT = Path(__file__).resolve().parent
PDF_DIR = ROOT / "Linjeböcker"
CACHE_VERSION = 3
DEFAULT_MAX_ROUTES = 1
ARROWS = ("\uf0e0", "\uf0e8", "→", "↔", "->")
PAGE_LABEL = re.compile(
    r"(?:UNDERLAG\s+TILL\s+LINJEBOK\s+D\s*(\d+)|"
    r"\bD\s*(\d+)\s+UNDERLAG\s+TILL\s+LINJEBOK)",
    re.IGNORECASE,
)
KM_ROW = re.compile(r"^\s*\d{1,3}\+\d{3,6}\s+(.*?)\s*$")
PLACE_ROW = re.compile(r"^(?P<name>.+?)\s+\((?P<abbr>[^()]{1,10})\)\s*$")
NON_PLACES = re.compile(
    r"^(?:enl\s+hsi|hsi|infsi|utfsi|msi|ublsi|mblsi|lpsi|hatavla|vsi|"
    r"slutpunktsstopplykta|detektor|brosignal|sp[eå]rrsignal|"
    r"v[eä]xel|driftplatsgr[eä]ns|l[eä]ngdm[eä]tningsf[oö]r[aä]ndring)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RouteEntry:
    page: int
    title_places: tuple[str, ...]


@dataclass(frozen=True)
class TrafficPlace:
    name: str
    abbreviation: str


class StationNotFound(ValueError):
    pass


class AmbiguousStation(ValueError):
    pass


def normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", ascii_text)


def page_label(text: str) -> int | None:
    match = PAGE_LABEL.search(text[:300])
    return int(next(number for number in match.groups() if number is not None)) if match else None


def split_route_title(line: str) -> tuple[str, ...] | None:
    for arrow in ARROWS:
        if arrow in line:
            parts = tuple(part.strip(" \t-*") for part in line.split(arrow))
            places = tuple(part for part in parts if part)
            return places if len(places) >= 2 else None
    return None


def route_index(reader: PdfReader) -> list[RouteEntry]:
    index_pages: list[str] = []
    started = False

    for page in reader.pages:
        text = page.extract_text() or ""
        label = page_label(text)
        if not started:
            if "LINJEBESKRIVNING" in text.upper() and label == 1:
                started = True
                index_pages.append(text)
        elif label is not None and label <= 2:
            index_pages.append(text)
        elif label is not None or "LINJEBESKRIVNING" in text.upper():
            break

    entries: list[RouteEntry] = []
    current_page: int | None = None
    for text in index_pages:
        in_contents = False
        for line in text.splitlines():
            if re.search(r"\b(?:sid|sida)\b.*\b(?:inneh[aå]ll|inneh[aå]llsf[oö]rteckning)\b", line, re.I):
                in_contents = True
                continue
            if not in_contents:
                continue

            page_match = re.match(r"^\s*D\s*(\d+)\b(?:\s+(.*))?$", line, re.I)
            if page_match:
                current_page = int(page_match.group(1))
                line = page_match.group(2) or ""

            title = split_route_title(line)
            if title and current_page is not None:
                entries.append(RouteEntry(current_page, title))

    return entries


def traffic_places(text: str) -> list[TrafficPlace]:
    places: list[TrafficPlace] = []
    for line in text.splitlines():
        km_match = KM_ROW.match(line)
        if not km_match:
            continue
        body = km_match.group(1).strip()
        body = re.sub(r"\s+\*.*$", "", body)
        body = re.sub(r",\s*dpd\s*$", "", body, flags=re.IGNORECASE)
        body = re.sub(
            r"^(?:(?:\d{1,3}(?:/\d{1,3})?|x|-)\s+)+",
            "",
            body,
            flags=re.IGNORECASE,
        )
        place_match = PLACE_ROW.match(body)
        if not place_match:
            continue

        name = place_match.group("name").strip(" -*")
        abbreviation = place_match.group("abbr").strip()
        if not name or NON_PLACES.match(name):
            continue
        places.append(TrafficPlace(name, abbreviation))
    return places


def place_key(value: str) -> str:
    key = normalize(value)
    # Linjeböcker commonly use "central" where people type "C".
    if key.endswith("c") and len(key) > 1:
        key = key[:-1] + "central"
    if key.endswith("central") and key[:-len("central")].endswith("s"):
        key = key[:-len("central") - 1] + "central"
    return key


class Network:
    def __init__(self) -> None:
        self.edges: dict[str, set[str]] = defaultdict(set)
        self.distances: dict[tuple[str, str], int] = {}
        self.names: dict[str, str] = {}
        self.abbreviations: dict[str, set[str]] = defaultdict(set)
        self.aliases: dict[str, set[str]] = defaultdict(set)
        self.place_types: dict[str, set[str]] = defaultdict(set)
        self.linjebok_types: dict[str, set[str]] = defaultdict(set)
        self.linjebok_parents: dict[str, set[str]] = defaultdict(set)
        self.skipped_sections = 0
        self.fetched_at = ""
        self._route_cache: OrderedDict[
            tuple[str, str], tuple[tuple[tuple[str, ...], ...], bool]
        ] = OrderedDict()

    def add_place(self, place: TrafficPlace, key: str | None = None) -> str:
        key = key or place_key(place.name)
        self.names.setdefault(key, place.name)
        place_aliases = {place_key(place.name), normalize(place.name)}
        normalized_name = place_key(place.name)
        if normalized_name.endswith("central"):
            stem = normalized_name[:-len("central")]
            place_aliases.add(stem + "c")
            place_aliases.add(normalized_name)
        for alias in place_aliases:
            self.aliases[alias].add(key)
        if place.abbreviation:
            self.abbreviations[key].add(place.abbreviation)
            self.aliases[normalize(place.abbreviation)].add(key)
        return key

    def add_edge(self, origin: str, destination: str, metres: int) -> None:
        if origin not in self.names or destination not in self.names:
            raise ValueError("Sträckan hänvisar till en okänd trafikplats.")
        if isinstance(metres, bool) or not isinstance(metres, int) or metres <= 0:
            raise ValueError("Sträckans längd måste vara ett positivt antal meter.")
        self._route_cache.clear()
        edge = (origin, destination)
        self.edges[origin].add(destination)
        self.distances[edge] = min(metres, self.distances.get(edge, metres))

    def route_distance(self, path: list[str] | tuple[str, ...]) -> int:
        return sum(self.distances[(a, b)] for a, b in zip(path, path[1:]))

    def resolve(self, query: str) -> str:
        key = place_key(query)
        exact = self.aliases.get(key, set())
        if len(exact) == 1:
            return next(iter(exact))
        if len(exact) > 1:
            raise AmbiguousStation(f"Orten '{query}' matchar flera trafikplatser: {self.display(exact)}")

        fuzzy = {
            place
            for alias, places in self.aliases.items()
            if key and (alias.startswith(key) or key in alias)
            for place in places
        }
        if len(fuzzy) == 1:
            return next(iter(fuzzy))
        if fuzzy:
            raise AmbiguousStation(f"Otydlig ort '{query}'. Möjliga träffar: {self.display(fuzzy)}")
        raise StationNotFound(f"Hittar inte '{query}'. Kontrollera stavningen eller använd en trafikplatsförkortning.")

    def display(self, places: set[str]) -> str:
        return ", ".join(sorted(self.names[place] for place in places))

    def display_place(self, place: str) -> str:
        types = sorted(self.linjebok_types.get(place, set()))
        if not types:
            label = "typ ej fastställd i linjeboken"
        elif len(types) == 1:
            label = types[0]
        else:
            label = " / ".join(types) + ", flera uppgifter i linjeböckerna"
        codes = sorted(self.abbreviations.get(place, set()))
        abbreviation = f" ({' / '.join(codes)})" if codes else ""
        return f"{self.names[place]}{abbreviation} ({label})"

    def _shortest_path(
        self, origin: str, destination: str, blocked_nodes: set[str],
        blocked_edges: set[tuple[str, str]],
    ) -> tuple[str, ...] | None:
        queue: list[tuple[int, tuple[str, ...]]] = [(0, (origin,))]
        best: dict[str, tuple[int, tuple[str, ...]]] = {origin: (0, (origin,))}
        while queue:
            distance, path = heapq.heappop(queue)
            current = path[-1]
            if best.get(current) != (distance, path):
                continue
            if current == destination:
                return path
            for neighbour in sorted(self.edges.get(current, set())):
                if (
                    neighbour not in blocked_nodes
                    and (current, neighbour) not in blocked_edges
                ):
                    candidate = (distance + self.distances[(current, neighbour)], path + (neighbour,))
                    if neighbour not in best or candidate < best[neighbour]:
                        best[neighbour] = candidate
                        heapq.heappush(queue, candidate)
        return None

    def paths(self, origin: str, destination: str) -> Iterator[list[str]]:
        first = self._shortest_path(origin, destination, set(), set())
        if first is None:
            return

        accepted = [first]
        accepted_set = {first}
        candidates: list[tuple[int, tuple[str, ...]]] = []
        candidate_set: set[tuple[str, ...]] = set()
        yield list(first)
        while True:
            previous = accepted[-1]
            for index in range(len(previous) - 1):
                root = previous[:index + 1]
                blocked_edges = {
                    (path[index], path[index + 1])
                    for path in accepted
                    if len(path) > index + 1 and path[:index + 1] == root
                }
                spur = self._shortest_path(
                    root[-1], destination, set(root[:-1]), blocked_edges
                )
                if spur is None:
                    continue
                candidate = root[:-1] + spur
                if candidate not in accepted_set and candidate not in candidate_set:
                    heapq.heappush(candidates, (self.route_distance(candidate), candidate))
                    candidate_set.add(candidate)
            if not candidates:
                return
            _, next_path = heapq.heappop(candidates)
            candidate_set.remove(next_path)
            accepted.append(next_path)
            accepted_set.add(next_path)
            yield list(next_path)

    def find_routes(self, origin: str, destination: str, limit: int) -> list[list[str]]:
        """Return shortest routes with distinct sets of non-driftplatsdel places."""
        if limit < 0:
            raise ValueError("Antalet rutter måste vara 0 eller större.")
        key = (origin, destination)
        cached = self._route_cache.get(key)
        needed = limit + 1
        if cached is not None and (cached[1] or (limit and len(cached[0]) >= needed)):
            self._route_cache.move_to_end(key)
            paths = cached[0] if not limit else cached[0][:needed]
            return [list(path) for path in paths]

        def unique_paths() -> Iterator[list[str]]:
            seen: set[frozenset[str]] = set()
            for path in self.paths(origin, destination):
                places = frozenset(
                    place for place in path
                    if self.linjebok_types.get(place) != {"dpd"}
                )
                if places not in seen:
                    seen.add(places)
                    yield path

        iterator = unique_paths()
        paths = list(itertools.islice(iterator, needed)) if limit else list(iterator)
        if limit and needed <= 100:
            self._route_cache[key] = (tuple(tuple(path) for path in paths), len(paths) < needed)
            self._route_cache.move_to_end(key)
            if len(self._route_cache) > 16:
                self._route_cache.popitem(last=False)
        return paths


def _network_from_cache(data: object) -> Network:
    if not isinstance(data, dict):
        raise ValueError("JSON-filen innehåller inte ett objekt.")
    if data.get("version") != CACHE_VERSION or data.get("source") != "ERA RINF":
        raise ValueError("JSON-filen har fel källa eller formatversion.")

    names = data.get("names")
    edges = data.get("edges")
    aliases = data.get("aliases")
    place_types = data.get("place_types")
    abbreviations = data.get("abbreviations", {})
    if not isinstance(names, dict) or not names or not all(
        isinstance(key, str) and isinstance(value, str) and key and value
        for key, value in names.items()
    ):
        raise ValueError("JSON-filen har ogiltiga trafikplatsnamn.")
    if not isinstance(edges, dict) or not edges or not isinstance(aliases, dict):
        raise ValueError("JSON-filen har ogiltiga sträckor eller alias.")

    def valid_links(mapping: dict, allow_aliases: bool) -> bool:
        return all(
            isinstance(key, str)
            and bool(key)
            and (allow_aliases or key in names)
            and isinstance(values, list)
            and all(isinstance(value, str) and value in names for value in values)
            for key, values in mapping.items()
        )

    if not valid_links(aliases, True):
        raise ValueError("JSON-filen innehåller ogiltiga trafikplatsreferenser.")
    if not isinstance(abbreviations, dict) or not all(
        key in names and isinstance(values, list) and bool(values)
        and all(isinstance(value, str) and bool(value.strip()) for value in values)
        for key, values in abbreviations.items()
    ):
        raise ValueError("JSON-filen innehåller ogiltiga trafikplatsförkortningar.")
    if not isinstance(place_types, dict) or not all(
        key in names and isinstance(values, list)
        and all(isinstance(value, str) and value for value in values)
        for key, values in place_types.items()
    ):
        raise ValueError("JSON-filen innehåller ogiltiga trafikplatstyper.")

    network = Network()
    network.names.update(names)
    network.abbreviations.update({key: set(values) for key, values in abbreviations.items()})
    network.aliases.update({key: set(values) for key, values in aliases.items()})
    network.place_types.update({key: set(values) for key, values in place_types.items()})
    for origin, destinations in edges.items():
        if origin not in names or not isinstance(destinations, dict):
            raise ValueError("JSON-filen innehåller ogiltiga sträckor.")
        for destination, metres in destinations.items():
            network.add_edge(origin, destination, metres)
    if not network.distances:
        raise ValueError("JSON-filen saknar längdbestämda sträckor.")
    skipped = data.get("skipped_sections")
    fetched_at = data.get("fetched_at")
    if isinstance(skipped, bool) or not isinstance(skipped, int) or skipped < 0:
        raise ValueError("JSON-filen har ogiltig information om utelämnade sträckor.")
    if not isinstance(fetched_at, str) or not fetched_at:
        raise ValueError("JSON-filen saknar hämtningsdatum.")
    network.skipped_sections = skipped
    network.fetched_at = fetched_at
    return network


def _write_cache(path: Path, network: Network) -> None:
    data = {
        "version": CACHE_VERSION,
        "source": "ERA RINF",
        "fetched_at": network.fetched_at,
        "skipped_sections": network.skipped_sections,
        "names": network.names,
        "abbreviations": {key: sorted(values) for key, values in sorted(network.abbreviations.items()) if values},
        "place_types": {key: sorted(values) for key, values in sorted(network.place_types.items())},
        "edges": {
            key: {dest: network.distances[(key, dest)] for dest in sorted(values)}
            for key, values in sorted(network.edges.items())
        },
        "aliases": {key: sorted(values) for key, values in sorted(network.aliases.items())},
    }
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(data, temporary, ensure_ascii=False, indent=2, sort_keys=True)
            temporary.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def load_network(pdf_dir: Path, *, force_rebuild: bool = False) -> Network:
    from rinf_data import fetch_network
    from linjebok_types import apply_types, load_records
    cache_path = pdf_dir.parent / "routes.json"
    if not force_rebuild and cache_path.exists():
        try:
            with cache_path.open(encoding="utf-8") as source:
                data = json.load(source)
            network = _network_from_cache(data)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
            print(f"Hämtar nytt RINF-underlag: {error}", file=sys.stderr)
        else:
            print(f"Läste trafikplatsnätet från {cache_path.name}.", file=sys.stderr)
            apply_types(network, load_records(pdf_dir))
            return network

    network = fetch_network(Network, TrafficPlace)
    apply_types(network, load_records(pdf_dir))
    _write_cache(cache_path, network)
    return network


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Visa avståndsrangordnade trafikplatsvägar från ERA:s RINF-register."
    )
    parser.add_argument("från", nargs="?", help="Startort eller trafikplats")
    parser.add_argument("till", nargs="?", help="Målort eller trafikplats")
    parser.add_argument(
        "--max-routes",
        type=int,
        default=DEFAULT_MAX_ROUTES,
        metavar="N",
        help=f"Högsta antal vägar att visa; använd 0 för att söka utan gräns (standard: {DEFAULT_MAX_ROUTES})",
    )
    args = parser.parse_args()

    try:
        if args.max_routes < 0:
            raise ValueError("--max-routes måste vara 0 eller större.")
        network = load_network(PDF_DIR)
        origin_text = args.från or input("Från ort/trafikplats: ").strip()
        destination_text = args.till or input("Till ort/trafikplats: ").strip()
        origin = network.resolve(origin_text)
        destination = network.resolve(destination_text)
        routes = network.find_routes(origin, destination, args.max_routes)
    except (FileNotFoundError, ValueError, OSError) as error:
        print(f"Fel: {error}", file=sys.stderr)
        return 1

    print(
        f"Underlag: ERA RINF, hämtat {network.fetched_at}. "
        f"{network.skipped_sections} sträckor saknar nödvändiga uppgifter och ingår inte.",
        file=sys.stderr,
    )
    print(
        "Nätet kan vara ofullständigt. Spårförbindelser, fordonskrav och aktuell "
        "trafik måste kontrolleras separat; resultatet är inte ett körbesked.",
        file=sys.stderr,
    )
    print(
        "Trafikplatstyper kommer från linjeböckerna; hållplatser och andra platser "
        "som saknas i RINF-nätet visas inte.",
        file=sys.stderr,
    )
    if not routes:
        print(f"Ingen väg hittades mellan {network.names[origin]} och {network.names[destination]}.")
        return 0

    print(f"Kandidatvägar mellan {network.names[origin]} och {network.names[destination]}:")
    truncated = bool(args.max_routes and len(routes) > args.max_routes)
    if truncated:
        routes.pop()
    for number, route in enumerate(routes, start=1):
        names = [network.display_place(place) for place in route]
        print(f"{number}. {network.route_distance(route) / 1000:.3f} km: " + " -> ".join(names))
    if truncated:
        print(f"\nVisar de {len(routes)} kortaste vägarna; fler vägar kan finnas. Använd --max-routes 0 för att visa alla.")
    else:
        print(f"\nTotalt {len(routes)} kandidatvägar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
