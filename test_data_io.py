import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

import rinf_data
from linjebok_routes import Network, TrafficPlace, _write_cache


ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("android_export_data", ROOT / "android" / "export_data.py")
export_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_data)


class RinfQueryTests(unittest.TestCase):
    def test_query_parses_sparql_bindings_and_sets_accept_header(self):
        body = json.dumps({"results": {"bindings": [{"a": {"value": "A"}}]}}).encode()
        with patch("rinf_data.urlopen", return_value=io.BytesIO(body)) as request:
            self.assertEqual(rinf_data._query("SELECT * {}"), [{"a": {"value": "A"}}])
        self.assertEqual(request.call_args.args[0].get_header("Accept"), "application/sparql-results+json")
        self.assertEqual(request.call_args.kwargs["timeout"], 90)

    def test_query_reports_network_invalid_json_and_invalid_shape(self):
        for error in (URLError("offline"), TimeoutError()):
            with self.subTest(error=error), patch("rinf_data.urlopen", side_effect=error):
                with self.assertRaisesRegex(ValueError, "Kunde inte hämta RINF-data"):
                    rinf_data._query("test")
        for body in (b"not json", b"{}", b'{"results":{"bindings":{}}}'):
            with self.subTest(body=body), patch("rinf_data.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(ValueError):
                    rinf_data._query("test")

    def test_section_count_and_changing_dataset(self):
        with patch("rinf_data._query", return_value=[{"count": {"value": "2"}}]):
            self.assertEqual(rinf_data._section_count(), 2)
        for result in ([], [{"count": {"value": "0"}}], [{"count": {"value": "bad"}}]):
            with self.subTest(result=result), patch("rinf_data._query", return_value=result):
                with self.assertRaises(ValueError):
                    rinf_data._section_count()
        with patch("rinf_data._section_count", side_effect=[2, 3]), \
                patch("rinf_data._query", return_value=[]):
            with self.assertRaisesRegex(ValueError, "ändrades"):
                rinf_data.fetch_network(Network, TrafficPlace)


class AndroidExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf_dir = self.root / "Linjeböcker"
        self.pdf_dir.mkdir()
        (self.pdf_dir / "book.pdf").write_bytes(b"test")
        network = Network()
        network.add_place(TrafficPlace("Alpha", "A"), "a")
        network.add_place(TrafficPlace("Beta", "B"), "b")
        network.add_edge("a", "b", 1234)
        network.fetched_at = "2026-01-01"
        _write_cache(self.root / "routes.json", network)
        records = [{"name": "Alpha", "abbreviation": "A", "type": "dpd",
                    "evidence": "explicit", "parent": "Central",
                    "sources": [{"file": "book.pdf", "page": 1}]}]
        from linjebok_types import fingerprints
        (self.root / "linjebok_types.json").write_text(json.dumps({
            "version": 13, "pdf_sha256": fingerprints([self.pdf_dir / "book.pdf"]),
            "records": records,
        }), encoding="utf-8")
        self.destination = self.root / "android" / "app" / "src" / "main" / "assets" / "network.json"

    def export(self):
        with patch.object(export_data, "ROOT", self.root), patch.object(export_data, "PDF_DIR", self.pdf_dir):
            export_data.main()

    def test_exports_network_types_and_parents(self):
        self.export()
        data = json.loads(self.destination.read_text(encoding="utf-8"))
        self.assertEqual(data["edges"]["a"]["b"], 1234)
        self.assertEqual(data["types"]["a"], ["dpd"])
        self.assertEqual(data["abbreviations"], {"a": ["A"], "b": ["B"]})
        self.assertEqual(data["parents"]["a"], ["Central"])
        self.assertEqual(data["fetched_at"], "2026-01-01")

    def test_refuses_stale_type_cache_without_overwriting_snapshot(self):
        self.destination.parent.mkdir(parents=True)
        self.destination.write_text("original", encoding="utf-8")
        (self.pdf_dir / "book.pdf").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "matchar inte"):
            self.export()
        self.assertEqual(self.destination.read_text(encoding="utf-8"), "original")

    def test_failed_replace_preserves_previous_snapshot_and_cleans_tempfile(self):
        self.destination.parent.mkdir(parents=True)
        self.destination.write_text("original", encoding="utf-8")
        with patch.object(export_data.os, "replace", side_effect=OSError("cannot replace")):
            with self.assertRaisesRegex(OSError, "cannot replace"):
                self.export()
        self.assertEqual(self.destination.read_text(encoding="utf-8"), "original")
        self.assertEqual(list(self.destination.parent.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
