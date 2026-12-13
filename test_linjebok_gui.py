import tkinter as tk
import unittest
from unittest.mock import patch

from linjebok_gui import LinjebokApp
from linjebok_routes import Network, TrafficPlace


class StationValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tkinter display unavailable: {error}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch.object(LinjebokApp, "_load_network"):
            self.app = LinjebokApp(self.root)

        self.network = Network()
        for place in [
            TrafficPlace("Göteborgs central", "G"),
            TrafficPlace("Lerum", "Lr"),
            TrafficPlace("Lund C", "Lu"),
        ]:
            self.network.add_place(place)
        self.network.add_edge("goteborgcentral", "lerum", 1000)
        self.network.add_edge("lerum", "lundcentral", 2000)
        self.network.fetched_at = "2026-01-01"
        self.app.events.put(("loaded", self.network))
        self.app._process_events()

    def test_validation_updates_for_entry_selection_and_clearing(self) -> None:
        self.assertEqual(self.app.route_limit.get(), "1")
        self.app.origin_value.set("Inte en station")
        self.assertTrue(self.app.origin.instate(["invalid"]))
        self.assertIn("finns inte", self.app.origin_error.get())

        self.app.origin_value.set("Göteborg C")
        self.assertFalse(self.app.origin.instate(["invalid"]))
        self.assertEqual(self.app.origin_error.get(), "")

        self.app.origin_value.set("Lerum")
        self.assertFalse(self.app.origin.instate(["invalid"]))

        self.app.origin_value.set("")
        self.assertFalse(self.app.origin.instate(["invalid"]))
        self.assertEqual(self.app.origin_error.get(), "")

    def test_ambiguous_station_does_not_start_search(self) -> None:
        self.app.origin_value.set("L")
        self.app.destination_value.set("G")
        self.assertIn("Flera träffar", self.app.origin_error.get())
        self.assertFalse(self.app.origin.instate(["invalid"]))
        self.app._search()
        self.assertFalse(self.app.searching)
        self.assertEqual(self.app.status.get(), "Kontrollera orterna före sökning.")

    def test_destination_validation_and_reset_during_reload(self) -> None:
        self.app.destination_value.set("saknas")
        self.assertTrue(self.app.destination.instate(["invalid"]))
        with patch("linjebok_gui.threading.Thread"):
            self.app._load_network(force_rebuild=True)
        self.assertFalse(self.app.destination.instate(["invalid"]))
        self.assertEqual(self.app.destination_error.get(), "")
        self.app.events.put(("loaded", self.network))
        self.app._process_events()
        self.assertTrue(self.app.destination.instate(["invalid"]))

    def test_dropdown_contains_all_available_names(self) -> None:
        for number in range(100):
            self.network.add_place(TrafficPlace(f"Station {number}", f"zz{number}"))
        self.app.events.put(("loaded", self.network))
        self.app._process_events()
        self.assertEqual(len(self.app.origin.cget("values")), len(self.network.names))
        self.app.origin_value.set("Station")
        self.assertEqual(len(self.app.origin.cget("values")), 100)

    def test_results_show_distance_and_source_warning(self) -> None:
        self.network.linjebok_types["lerum"].add("hp")
        routes = self.network.find_routes("goteborgcentral", "lundcentral", 1)
        self.app.events.put(("routes", (self.network, "Göteborg", "Lund", routes, 1)))
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertIn("3.000 km", text)
        self.assertIn("Lerum (Lr) (hp)", text)
        self.assertIn("Lund C (Lu) (typ ej fastställd i linjeboken)", text)
        self.assertIn("RINF", text)
        self.assertIn("ofullständigt", text)
        self.assertIn("Rutt 1", text)
        self.assertLess(text.index("Göteborgs central"), text.index("Lerum"))
        self.assertLess(text.index("Lerum"), text.index("Lund C"))
        self.assertEqual(self.app.results.cget("state"), tk.DISABLED)

    def test_multiple_routes_and_truncation_are_readable(self) -> None:
        self.network.add_edge("goteborgcentral", "lundcentral", 4000)
        routes = self.network.find_routes("goteborgcentral", "lundcentral", 2)
        self.app.events.put(("routes", (self.network, "Göteborg", "Lund", routes, 2)))
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertIn("Rutt 1  ·  3.000 km", text)
        self.assertIn("Rutt 2  ·  4.000 km", text)
        self.assertIn("Totalt 2 kandidatvägar", text)
        self.app.events.put(("routes", (self.network, "Göteborg", "Lund", routes, 1)))
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertNotIn("Rutt 2", text)
        self.assertIn("Fler kan finnas", text)

    def test_only_driftplatser_are_bold(self) -> None:
        self.network.linjebok_types["goteborgcentral"].add("dp")
        self.network.linjebok_types["lerum"].add("dpd")
        self.network.linjebok_types["lundcentral"].add("hp")
        routes = self.network.find_routes("goteborgcentral", "lundcentral", 1)
        self.app.events.put(("routes", (self.network, "Göteborg", "Lund", routes, 1)))
        self.app._process_events()
        for text, bold in (("Göteborgs central (G) (dp)", True),
                           ("Lerum (Lr) (dpd)", False),
                           ("Lund C (Lu) (hp)", False)):
            position = self.app.results.search(text, "1.0", tk.END)
            self.assertTrue(position)
            self.assertEqual("driftplats" in self.app.results.tag_names(position), bold)

    def test_duplicate_routes_are_not_displayed_or_counted(self) -> None:
        self.network.add_place(TrafficPlace("Moholm", "Mh"))
        for origin, destination in (("lerum", "moholm"), ("moholm", "lundcentral"),
                                    ("goteborgcentral", "moholm"), ("moholm", "lerum")):
            self.network.add_edge(origin, destination, 1000)
        paths = [
            ["goteborgcentral", "lerum", "moholm", "lundcentral"],
            ["goteborgcentral", "moholm", "lerum", "lundcentral"],
        ]
        with patch.object(self.network, "paths", return_value=iter(paths)):
            self.app._search_worker(self.network, "Göteborg C", "Lund C", 1)
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertIn("Rutt 1", text)
        self.assertNotIn("Rutt 2", text)
        self.assertIn("Totalt 1 kandidatvägar", text)
        self.assertNotIn("Fler kan finnas", text)

    def test_driftplatsdel_variants_show_only_shortest_route(self) -> None:
        self.network.add_edge("goteborgcentral", "lundcentral", 4000)
        self.network.linjebok_types["lerum"].add("dpd")
        self.app._search_worker(self.network, "Göteborg C", "Lund C", 2)
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertIn("Rutt 1  ·  3.000 km", text)
        self.assertIn("Lerum (Lr) (dpd)", text)
        self.assertNotIn("Rutt 2", text)
        self.assertIn("Totalt 1 kandidatvägar", text)

    def test_graphically_groups_only_verified_driftplatsdelar(self) -> None:
        self.network.linjebok_types["goteborgcentral"].add("dpd")
        self.network.linjebok_types["lerum"].add("dpd")
        self.network.linjebok_types["lundcentral"].add("dpd")
        self.network.linjebok_parents["goteborgcentral"].add("Göteborgs")
        self.network.linjebok_parents["lerum"].add("Göteborgs")
        self.network.linjebok_parents["lundcentral"].update(("Lunds", "Annans"))
        routes = self.network.find_routes("goteborgcentral", "lundcentral", 1)
        self.app.events.put(("routes", (self.network, "Göteborg", "Lund", routes, 1)))
        self.app._process_events()
        text = self.app.results.get("1.0", tk.END)
        self.assertIn("◆  Göteborgs driftplats\n├─  Göteborgs central (G) (dpd)\n└─  Lerum (Lr) (dpd)", text)
        self.assertIn("●   Lund C (Lu) (dpd)", text)
        self.assertNotIn("Lunds driftplats", text)
        self.assertNotIn("del av en driftplats", text)


if __name__ == "__main__":
    unittest.main()
