import json
import io
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from linjebok_routes import (
    AmbiguousStation, Network, TrafficPlace, _network_from_cache, _write_cache,
    load_network, main, page_label, traffic_places,
)
from rinf_data import DIRECTIONS, network_from_rows
from linjebok_types import apply_types, extract, load_records, parse_part_tables, parse_places, read_records

RINF_TYPE_PREFIX = "http://data.europa.eu/949/concepts/op-types/"


def graph(edges):
    network = Network()
    for vertex in sorted({v for a, b, _ in edges for v in (a, b)}):
        network.add_place(TrafficPlace(vertex, vertex))
    for a, b, length in edges:
        network.add_edge(a, b, length)
    network.fetched_at = "2026-01-01T00:00:00+00:00"
    return network


def row(a="a", b="b", length="1.25", direction="30", section="section"):
    values = {"s": section, "a": a, "b": b, "an": a, "bn": b, "len": length}
    if direction is not None:
        values["dir"] = "http://data.europa.eu/949/concepts/track-running-directions/" + direction
    return {key: {"value": value} for key, value in values.items() if value is not None}


class NetworkTests(unittest.TestCase):
    def test_reads_page_headers_and_traffic_places(self):
        self.assertEqual(page_label("TRAFIKVERKET UNDERLAG TILL LINJEBOK D32"), 32)
        self.assertEqual(
            traffic_places("457+366 40 Göteborgs central (G) *, dpd\n458+000 Lerum (Lr)"),
            [TrafficPlace("Göteborgs central", "G"), TrafficPlace("Lerum", "Lr")],
        )

    def test_distance_beats_number_of_stops_and_cache_invalidates(self):
        n = graph([("a", "b", 100), ("a", "c", 20), ("c", "b", 30)])
        self.assertEqual(n.find_routes("a", "b", 1), [["a", "c", "b"], ["a", "b"]])
        self.assertEqual(n.route_distance(["a", "c", "b"]), 50)
        with patch.object(n, "paths", side_effect=AssertionError("cache was not used")):
            self.assertEqual(n.find_routes("a", "b", 1)[0], ["a", "c", "b"])
        n.add_edge("a", "b", 10)
        self.assertEqual(n.find_routes("a", "b", 1)[0], ["a", "b"])
        self.assertEqual(n.find_routes("b", "a", 1), [])
        self.assertEqual(n.find_routes("a", "a", 0), [["a"]])
        with self.assertRaises(ValueError):
            n.find_routes("a", "b", -1)
        with self.assertRaises(ValueError):
            n.add_edge("a", "b", 0)

    def test_weighted_paths_match_exhaustive_directed_graphs(self):
        rng = random.Random(42)
        vertices = list("abcdef")
        for _ in range(60):
            n = graph([(a, b, rng.randrange(1, 6)) for a in vertices for b in vertices
                       if a != b and rng.random() < 0.3])
            for start, finish in (("a", "f"), ("f", "a"), ("a", "a")):
                pending = [[start]]
                expected = []
                while pending:
                    path = pending.pop()
                    if path[-1] == finish:
                        expected.append(path)
                    else:
                        pending.extend(path + [v] for v in n.edges.get(path[-1], set()) if v not in path)
                expected.sort(key=lambda path: (n.route_distance(path), tuple(path)))
                with self.subTest(start=start, finish=finish):
                    self.assertEqual(list(n.paths(start, finish)), expected)

    def test_duplicate_names_remain_distinct(self):
        n = Network()
        n.add_place(TrafficPlace("Samma", "X"), "id1")
        n.add_place(TrafficPlace("Samma", "Y"), "id2")
        with self.assertRaises(AmbiguousStation):
            n.resolve("Samma")
        self.assertEqual(n.resolve("X"), "id1")

    def test_routes_with_same_places_are_deduplicated_before_limit(self):
        n = graph([
            ("a", "b", 1), ("b", "c", 1), ("c", "d", 1),
            ("a", "c", 2), ("c", "b", 2), ("b", "d", 2),
            ("a", "e", 4), ("e", "d", 4),
        ])
        routes = n.find_routes("a", "d", 2)
        self.assertEqual(routes[:2], [["a", "b", "c", "d"], ["a", "b", "d"]])
        self.assertEqual(len(routes), 3)
        self.assertEqual(routes[2], ["a", "c", "d"])
        all_routes = n.find_routes("a", "d", 0)
        self.assertEqual(len(all_routes), len({frozenset(path) for path in all_routes}))
        self.assertNotIn(["a", "c", "b", "d"], all_routes)
        self.assertIn(["a", "e", "d"], all_routes)

    def test_only_duplicate_alternatives_do_not_cause_truncation(self):
        n = graph([
            ("a", "b", 1), ("b", "c", 1), ("c", "b", 2),
            ("a", "c", 2), ("b", "d", 4), ("c", "d", 5),
        ])
        with patch.object(n, "paths", return_value=iter([
            ["a", "b", "c", "d"], ["a", "c", "b", "d"],
        ])):
            self.assertEqual(n.find_routes("a", "d", 1), [["a", "b", "c", "d"]])
        with patch.object(n, "paths", side_effect=AssertionError("cache was not used")):
            self.assertEqual(n.find_routes("a", "d", 1), [["a", "b", "c", "d"]])

    def test_duplicates_before_another_result_do_not_fill_the_limit(self):
        n = graph([
            ("a", "b", 1), ("b", "c", 1), ("c", "d", 1),
            ("a", "c", 2), ("c", "b", 2), ("b", "d", 2),
            ("a", "e", 4), ("e", "d", 4),
        ])
        candidates = [["a", "b", "c", "d"], ["a", "c", "b", "d"], ["a", "e", "d"]]
        with patch.object(n, "paths", return_value=iter(candidates)):
            self.assertEqual(n.find_routes("a", "d", 1), [candidates[0], candidates[2]])
        self.assertEqual(n.find_routes("a", "d", 1), [candidates[0], candidates[2]])

    def test_equal_names_with_different_ids_are_not_merged(self):
        n = Network()
        for key, name in (("a", "A"), ("b1", "Samma"), ("b2", "Samma"), ("d", "D")):
            n.add_place(TrafficPlace(name, key), key)
        for edge in (("a", "b1"), ("b1", "d"), ("a", "b2"), ("b2", "d")):
            n.add_edge(*edge, 1)
        self.assertEqual(len(n.find_routes("a", "d", 0)), 2)

    def test_driftplatsdel_variants_are_deduplicated(self):
        n = graph([
            ("a", "b", 1), ("b", "d", 1),
            ("a", "c", 2), ("c", "d", 2),
            ("a", "e", 3), ("e", "d", 3),
        ])
        n.linjebok_types["b"].add("dpd")
        n.linjebok_types["c"].add("dpd")
        routes = n.find_routes("a", "d", 1)
        self.assertEqual(routes, [["a", "b", "d"], ["a", "e", "d"]])
        self.assertEqual(n.route_distance(routes[0]), 2)
        self.assertEqual(n.find_routes("a", "d", 0), routes)

    def test_uncertain_driftplatsdel_is_not_ignored(self):
        n = graph([
            ("a", "b", 1), ("b", "d", 1), ("a", "c", 2), ("c", "d", 2),
        ])
        n.linjebok_types["b"].update(("dpd", "hp"))
        n.linjebok_types["c"].add("dpd")
        self.assertEqual(n.find_routes("a", "d", 0), [["a", "b", "d"], ["a", "c", "d"]])

    def test_applying_types_invalidates_route_cache(self):
        n = graph([
            ("a", "b", 1), ("b", "d", 1), ("a", "c", 2), ("c", "d", 2),
        ])
        self.assertEqual(len(n.find_routes("a", "d", 1)), 2)
        records = [
            {"name": name, "abbreviation": name, "type": "dpd", "evidence": "explicit"}
            for name in ("b", "c")
        ]
        apply_types(n, records)
        self.assertEqual(n.find_routes("a", "d", 1), [["a", "b", "d"]])

    def test_cli_shows_distance_and_warning(self):
        n = graph([("a", "b", 1234)])
        n.linjebok_types["a"].add("hp")
        out, err = io.StringIO(), io.StringIO()
        with patch("linjebok_routes.load_network", return_value=n), \
                patch("sys.argv", ["linjebok_routes.py", "a", "b"]), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(), 0)
        self.assertIn("1.234 km", out.getvalue())
        self.assertIn("a (hp)", out.getvalue())
        self.assertIn("b (typ ej fastställd i linjeboken)", out.getvalue())
        self.assertIn("inte ett körbesked", err.getvalue())

    def test_cli_does_not_count_duplicate_routes(self):
        n = graph([
            ("a", "b", 1), ("b", "c", 1), ("c", "d", 1),
            ("a", "c", 2), ("c", "b", 2), ("b", "d", 2),
        ])
        candidates = [["a", "b", "c", "d"], ["a", "c", "b", "d"]]
        out, err = io.StringIO(), io.StringIO()
        with patch("linjebok_routes.load_network", return_value=n), \
                patch.object(n, "paths", return_value=iter(candidates)), \
                patch("sys.argv", ["linjebok_routes.py", "a", "d", "--max-routes", "2"]), \
                redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(), 0)
        self.assertIn("Totalt 1 kandidatvägar", out.getvalue())
        self.assertNotIn("2.", out.getvalue())


class RinfTests(unittest.TestCase):
    def parse(self, rows, expected=1):
        return network_from_rows(rows, expected, Network, TrafficPlace)

    def test_directions_and_kilometre_conversion(self):
        for direction, forward, reverse in (("10", True, False), ("20", False, True), ("30", True, True)):
            with self.subTest(direction=direction):
                n = self.parse([row(direction=direction)])
                self.assertEqual(("a", "b") in n.distances, forward)
                self.assertEqual(("b", "a") in n.distances, reverse)
                self.assertTrue(all(length == 1250 for length in n.distances.values()))
        self.assertEqual(len(DIRECTIONS), 3)

    def test_missing_direction_is_skipped(self):
        n = self.parse([row(direction=None), row(section="s2")], 2)
        self.assertEqual(n.skipped_sections, 1)
        n = self.parse([row(), row(direction=None), row(section="s2")], 2)
        self.assertEqual(n.skipped_sections, 1)

    def test_incomplete_or_invalid_data_fails(self):
        with self.assertRaisesRegex(ValueError, "ofullständigt"):
            self.parse([row()], 2)
        with self.assertRaisesRegex(ValueError, "Okänd körriktning"):
            self.parse([row(direction="99")])
        with self.assertRaises(ValueError):
            self.parse([row(length="NaN")])

    def test_alternative_names_and_parallel_sections(self):
        r = row()
        r2 = row()
        r2["bn"] = {"value": "beta"}
        n = self.parse([r, r2])
        self.assertEqual(n.resolve("beta"), "b")
        n = self.parse([row(length="4"), row(length="2", section="s2")], 2)
        self.assertEqual(n.distances[("a", "b")], 2000)

    def test_rinf_types_are_merged_across_sections(self):
        first = row()
        first["at"] = {"value": RINF_TYPE_PREFIX + "20"}
        second = row(a="a", b="c", section="s2")
        second["at"] = {"value": RINF_TYPE_PREFIX + "80"}
        second["bt"] = {"value": RINF_TYPE_PREFIX + "999"}
        n = self.parse([first, second], 2)
        self.assertEqual(n.place_types["a"], {RINF_TYPE_PREFIX + "20", RINF_TYPE_PREFIX + "80"})


class LinjebokTypesTests(unittest.TestCase):
    def test_parse_explicit_types_and_ignore_implicit_or_signal_rows(self):
        text = "\n".join([
            "1541+850  Riksgränsen (Rgn), hp",
            "343+630 Falköpings central (F) *, dpd",
            "818+515 X - Växel, Nyåker (Nyå), * lp",
            "24+205 Ramnäs (Rmn) hst",
            "606+214 Hjärup (Hjp)*",
            "12+345 Msi (A 3), hp",
            "not a row (N), hp",
        ])
        self.assertEqual(parse_places(text), [
            ("Riksgränsen", "Rgn", "hp"), ("Falköpings central", "F", "dpd"),
            ("Nyåker", "Nyå", "lp"), ("Ramnäs", "Rmn", "hst"),
        ])

    def test_matching_requires_unambiguous_name_and_abbreviation(self):
        n = Network()
        n.add_place(TrafficPlace("Stångby", "Stb"), "one")
        n.add_place(TrafficPlace("Annat", "Stb"), "two")
        n.add_place(TrafficPlace("Stångby", "Other"), "three")
        records = [
            {"name": "Stångby", "abbreviation": "Stb", "type": "hp", "evidence": "explicit"},
            {"name": "Stångby", "abbreviation": "Stb", "type": "lp", "evidence": "explicit"},
            {"name": "Stångby", "abbreviation": "Other", "type": "hst", "evidence": "explicit"},
            {"name": "Saknas", "abbreviation": "Stb", "type": "dp", "evidence": "explicit"},
        ]
        apply_types(n, records)
        self.assertIn("hp / lp, flera uppgifter", n.display_place("one"))
        self.assertEqual(n.display_place("three"), "Stångby (hst)")
        self.assertIn("typ ej fastställd", n.display_place("two"))

    def test_cache_validation(self):
        data = {"version": 9, "pdf_sha256": {"b.pdf": "hash"}, "records": [
            {"name": "A", "abbreviation": "A", "type": "hp", "evidence": "explicit",
             "sources": [{"file": "b.pdf", "page": 1}]}]}
        self.assertEqual(len(read_records(data, {"b.pdf": "hash"})), 1)
        with self.assertRaises(ValueError):
            read_records(data, {"b.pdf": "changed"})
        data["records"][0]["type"] = "unknown"
        with self.assertRaises(ValueError):
            read_records(data, {"b.pdf": "hash"})

    def test_pdf_change_rebuilds_index_without_changing_rinf_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pdf_dir = root / "Linjeböcker"
            pdf_dir.mkdir()
            pdf = pdf_dir / "book.pdf"
            pdf.write_bytes(b"first")
            record = {"name": "A", "abbreviation": "A", "type": "hp", "evidence": "explicit",
                      "sources": [{"file": "book.pdf", "page": 1}]}
            with patch("linjebok_types.extract", return_value=[record]) as extract:
                self.assertEqual(load_records(pdf_dir), [record])
                self.assertEqual(load_records(pdf_dir), [record])
                self.assertEqual(extract.call_count, 1)
                pdf.write_bytes(b"second")
                self.assertEqual(load_records(pdf_dir), [record])
                self.assertEqual(extract.call_count, 2)

    def test_infers_station_from_signal_and_preserves_explicit_part(self):
        from unittest.mock import Mock

        pages = [
            "D5 UNDERLAG TILL LINJEBOK\n"
            "Falköpings driftplats\n"
            "123+000 Infsi (Gt21 och Gt51)\n"
            "123+500 Grimstorp (Gt) *\n"
            "124+000 Infsi (F 321, F 351)\n"
            "124+500 Falköpings central (F) *, dpd\n"
            "125+000 Infsi (XX 21)\n"
            "125+100 Första (XX)\n125+200 Andra (XX)\n"
            "126+000 Mblsi (An 21)\n126+100 Annat (An)\n"
            "127+000 Msi (Bb 31 <1>, Bb 61 <2>)\n127+500 Beby (Bb)\n"
            "128+000 Msi (XX 31)\n"
            "129+000 Msi (N461 <4>)\n"
            "130+000 Msi (Part 31)\n130+500 Delplats (Part), dpd\n"
            "131+000 Msi (Mot 31)\n131+500 Motstridig (Mot), hp\n"
            "132+000 Infsi (Y 201)\n    Ystad (Y) *\n"
            "133+000 Msi (Q 31)\n    Msi (Q 31)\n",
            "D6 UNDERLAG TILL LINJEBOK\n"
            "134+000 Infsi (N 21)\n134+500 Nässjö Central (N)\n"
            "135+000 Nässjö C (N)\n"
            "136+000 Infsi (Cst 21)\n    Stockholms central (Cst) *\n"
            "137+000 Enl. Hsi   Stockholms central (Cst)\n",
        ]
        reader = Mock()
        reader.pages = [Mock(extract_text=Mock(return_value=page)) for page in pages]
        with patch("linjebok_types.PdfReader", return_value=reader):
            records = extract([Path("book.pdf")])
        self.assertIn({"name": "Grimstorp", "abbreviation": "Gt", "type": "dp",
                       "evidence": "infsi", "parent": None, "sources": [{"file": "book.pdf", "page": 1}]}, records)
        self.assertIn({"name": "Beby", "abbreviation": "Bb", "type": "dp",
                       "evidence": "msi", "parent": None, "sources": [{"file": "book.pdf", "page": 1}]}, records)
        self.assertIn({"name": "Ystad", "abbreviation": "Y", "type": "dp",
                       "evidence": "infsi", "parent": None, "sources": [{"file": "book.pdf", "page": 1}]}, records)
        self.assertFalse(any(record["name"] == "Msi" for record in records))
        self.assertTrue(any(record["name"] == "Nässjö C" and record["evidence"] == "infsi"
                            for record in records))
        self.assertTrue(any(record["name"] == "Stockholms central" and record["evidence"] == "infsi"
                            for record in records))
        self.assertFalse(any(record["name"].startswith("Enl.") for record in records))
        self.assertFalse(any(record["name"] in ("Första", "Andra", "Annat") for record in records))
        n = Network()
        for name, abbr in (("Grimstorp", "Gt"), ("Falköpings central", "F"),
                           ("Beby", "Bb"), ("Delplats", "Part"), ("Motstridig", "Mot")):
            n.add_place(TrafficPlace(name, abbr))
        apply_types(n, records)
        self.assertEqual(n.display_place("grimstorp"), "Grimstorp (dp)")
        self.assertEqual(n.display_place("falkopingcentral"), "Falköpings central (dpd)")
        self.assertEqual(n.linjebok_parents["falkopingcentral"], {"Falköpings"})
        self.assertEqual(n.display_place("beby"), "Beby (dp)")
        self.assertEqual(n.display_place("delplats"), "Delplats (dpd)")
        self.assertIn("dp / hp, flera uppgifter", n.display_place("motstridig"))
        n.linjebok_types["delplats"].add("hp")
        self.assertIn("dpd / hp, flera uppgifter", n.display_place("delplats"))

    def test_parent_header_requires_unambiguous_name(self):
        from unittest.mock import Mock

        pages = [
            "D5 UNDERLAG TILL LINJEBOK\n"
            "Karlberg – Sundbyberg Stockholms driftplats\n"
            "1+000 Karlberg (Ke), dpd\n",
            "D6 UNDERLAG TILL LINJEBOK\n"
            "Första driftplats\nAndra driftplats\n"
            "2+000 Anläggning (A), dpd\n",
        ]
        reader = Mock()
        reader.pages = [Mock(extract_text=Mock(return_value=page)) for page in pages]
        with patch("linjebok_types.PdfReader", return_value=reader):
            records = extract([Path("book.pdf")])
        self.assertEqual(len(records), 2)
        self.assertTrue(all(record["parent"] is None for record in records))

    def test_explicit_part_table_overrides_signal_inference(self):
        from unittest.mock import Mock

        pages = [
            "D24 UNDERLAG TILL LINJEBOK\n"
            "Partille\nGöteborgs driftplats.\n"
            "446+940 Infsi (G 171)\n448+644 Partille (P) *\n"
            "448+827 Msi (G 305)\n",
            "E14 UNDERLAG TILL LINJEBOK\n"
            "Omfattning av Göteborgs driftplats\n"
            "Driftplatsdel Signatur Märkskyltar på hsi\n"
            "Partille P G\nSävedalen Sel G\n\n"
            "Orelaterad text P G som inte är tabell\n",
        ]
        reader = Mock()
        reader.pages = [Mock(extract_text=Mock(return_value=page)) for page in pages]
        with patch("linjebok_types.PdfReader", return_value=reader):
            records = extract([Path("book.pdf")])
        n = Network()
        n.add_place(TrafficPlace("Partille", "P"))
        apply_types(n, records)
        self.assertEqual(n.display_place("partille"), "Partille (dpd)")
        self.assertEqual(n.linjebok_parents["partille"], {"Göteborgs"})
        self.assertTrue(any(record["name"] == "Partille" and record["sources"] ==
                            [{"file": "book.pdf", "page": 2}] for record in records))
        self.assertFalse(any(record["name"].startswith("Orelaterad") for record in records))

    def test_part_table_does_not_guess_split_columns(self):
        text = ("Omfattning av Hallandsås driftplats\n"
                "Driftplatsdelar Signatur Märkskyltar\n"
                "Förslöv\nViarp\nFör\nVip\nHas\nHas\n")
        self.assertEqual(parse_part_tables(text), [])

    def test_parent_genitive_variants_do_not_hide_known_relationship(self):
        n = Network()
        n.add_place(TrafficPlace("Falköpings central", "F"))
        records = [
            {"name": "Falköpings central", "abbreviation": "F", "type": "dpd",
             "evidence": "explicit", "parent": parent}
            for parent in ("Falköping", "Falköpings")
        ]
        apply_types(n, records)
        self.assertEqual(n.linjebok_parents["falkopingcentral"], {"Falköpings"})


class CacheTests(unittest.TestCase):
    def test_round_trip_and_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf_dir = Path(folder) / "books"
            n = graph([("a", "b", 42)])
            n.place_types["a"].add(RINF_TYPE_PREFIX + "20")
            cache = Path(folder) / "routes.json"
            with patch("rinf_data.fetch_network", return_value=n) as fetch, \
                    patch("linjebok_types.load_records", return_value=[]):
                self.assertIs(load_network(pdf_dir), n)
                loaded = load_network(pdf_dir)
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(loaded.distances, n.distances)
                self.assertEqual(loaded.place_types, n.place_types)
                load_network(pdf_dir, force_rebuild=True)
                self.assertEqual(fetch.call_count, 2)
            data = json.loads(cache.read_text(encoding="utf-8"))
            data["edges"]["a"]["b"] = 0
            with self.assertRaises(ValueError):
                _network_from_cache(data)
            data["version"] = 1
            with self.assertRaises(ValueError):
                _network_from_cache(data)
            data["version"] = 3
            data["edges"]["a"]["b"] = 42
            data["place_types"] = {"missing": [RINF_TYPE_PREFIX + "20"]}
            with self.assertRaises(ValueError):
                _network_from_cache(data)

    def test_failed_refresh_does_not_replace_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "routes.json"
            _write_cache(cache, graph([("a", "b", 10)]))
            before = cache.read_bytes()
            with patch("rinf_data.fetch_network", side_effect=ValueError("offline")):
                with self.assertRaisesRegex(ValueError, "offline"):
                    load_network(Path(folder) / "books", force_rebuild=True)
            self.assertEqual(cache.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
