#!/usr/bin/env python3
"""Desktop interface for searching routes in the downloaded linjeböcker."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from itertools import groupby
from tkinter import ttk

from linjebok_routes import (
    DEFAULT_MAX_ROUTES, AmbiguousStation, PDF_DIR, Network, StationNotFound, load_network,
)


class LinjebokApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Linjeboksrutter")
        self.root.geometry("1080x800")
        self.root.minsize(680, 600)
        self.root.configure(background="#f3f5f8")

        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.network: Network | None = None
        self.loading = False
        self.searching = False

        self._build_ui()
        self.root.after(100, self._process_events)
        self._load_network()

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Station.TCombobox", padding=8, fieldbackground="#ffffff",
                        foreground="#17263d", bordercolor="#c8d1de", arrowsize=14)
        style.map("Station.TCombobox",
                  foreground=[("disabled", "#7d899a"), ("invalid", "#b42318")],
                  bordercolor=[("invalid", "#b42318"), ("focus", "#2463a5")])
        style.configure("Route.TSpinbox", padding=8, fieldbackground="#ffffff",
                        foreground="#17263d", bordercolor="#c8d1de", arrowsize=14)
        style.configure("Primary.TButton", font=("TkDefaultFont", 10, "bold"),
                        padding=(20, 10), foreground="#ffffff", background="#1559a0",
                        borderwidth=0, focuscolor="#1559a0")
        style.map("Primary.TButton", background=[("disabled", "#a9b8cb"),
                                                  ("pressed", "#104477"),
                                                  ("active", "#1a6ab8")],
                  foreground=[("disabled", "#f0f3f7")])
        style.configure("Secondary.TButton", font=("TkDefaultFont", 9),
                        padding=(12, 8), foreground="#28415e", background="#ffffff",
                        bordercolor="#c8d1de", relief="solid")
        style.map("Secondary.TButton", background=[("disabled", "#f3f5f8"),
                                                    ("active", "#edf3f9")],
                  foreground=[("disabled", "#8b98a8")])

        header = tk.Frame(self.root, bg="#12243a", padx=28, pady=20)
        header.pack(fill=tk.X)
        tk.Label(header, text="LINJEBOK  /  RUTTPLANERARE", bg="#12243a", fg="#9cb8d2",
                 font=("TkDefaultFont", 9, "bold"), anchor="w").pack(fill=tk.X)
        tk.Label(header, text="Hitta rätt väg på järnvägen", bg="#12243a", fg="#ffffff",
                 font=("TkDefaultFont", 21, "bold"), anchor="w").pack(fill=tk.X, pady=(6, 2))
        tk.Label(header, text="Utforska trafikplatser och jämför sträckor efter avstånd.",
                 bg="#12243a", fg="#c1d0df", font=("TkDefaultFont", 10),
                 anchor="w").pack(fill=tk.X)

        frame = tk.Frame(self.root, bg="#f3f5f8", padx=24, pady=16)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        search_card = tk.Frame(frame, bg="#ffffff", highlightbackground="#dce3eb",
                               highlightthickness=1, padx=20, pady=16)
        search_card.grid(row=0, column=0, sticky="ew")
        search_card.columnconfigure(0, weight=1, uniform="station")
        search_card.columnconfigure(1, weight=1, uniform="station")
        tk.Label(search_card, text="Planera din rutt", bg="#ffffff", fg="#17263d",
                 font=("TkDefaultFont", 13, "bold"), anchor="w").grid(
                     row=0, column=0, columnspan=2, sticky="w")
        tk.Label(search_card, text="Ange trafikplatsens namn eller förkortning.",
                 bg="#ffffff", fg="#64748b", font=("TkDefaultFont", 9), anchor="w").grid(
                     row=1, column=0, columnspan=2, sticky="w", pady=(2, 12))

        origin_frame = tk.Frame(search_card, bg="#ffffff")
        origin_frame.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        origin_frame.columnconfigure(0, weight=1)
        tk.Label(origin_frame, text="FRÅN", bg="#ffffff", fg="#52647a",
                 font=("TkDefaultFont", 9, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        self.origin_value = tk.StringVar()
        self.origin = ttk.Combobox(
            origin_frame, state="disabled", textvariable=self.origin_value, style="Station.TCombobox"
        )
        self.origin.grid(row=1, column=0, sticky="ew", pady=(5, 0), ipady=2)
        self.origin_error = tk.StringVar()
        tk.Label(origin_frame, textvariable=self.origin_error, bg="#ffffff", fg="#b42318",
                 font=("TkDefaultFont", 9), anchor="w", wraplength=250).grid(
            row=2, column=0, sticky="ew"
        )

        destination_frame = tk.Frame(search_card, bg="#ffffff")
        destination_frame.grid(row=2, column=1, sticky="ew", padx=(8, 0))
        destination_frame.columnconfigure(0, weight=1)
        tk.Label(destination_frame, text="TILL", bg="#ffffff", fg="#52647a",
                 font=("TkDefaultFont", 9, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        self.destination_value = tk.StringVar()
        self.destination = ttk.Combobox(
            destination_frame, state="disabled", textvariable=self.destination_value,
            style="Station.TCombobox",
        )
        self.destination.grid(row=1, column=0, sticky="ew", pady=(5, 0), ipady=2)
        self.destination_error = tk.StringVar()
        tk.Label(destination_frame, textvariable=self.destination_error, bg="#ffffff", fg="#b42318",
                 font=("TkDefaultFont", 9), anchor="w", wraplength=250).grid(
            row=2, column=0, sticky="ew"
        )
        self.origin_value.trace_add(
            "write", lambda *_args: self._station_changed(self.origin, self.origin_error)
        )
        self.destination_value.trace_add(
            "write", lambda *_args: self._station_changed(self.destination, self.destination_error)
        )

        self.origin.bind("<Return>", lambda _event: self._search())
        self.destination.bind("<Return>", lambda _event: self._search())

        controls = tk.Frame(search_card, bg="#ffffff")
        controls.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        tk.Label(controls, text="Max antal rutter", bg="#ffffff", fg="#52647a",
                 font=("TkDefaultFont", 9, "bold")).pack(side=tk.LEFT)
        self.route_limit = tk.StringVar(value=str(DEFAULT_MAX_ROUTES))
        self.route_limit_box = ttk.Spinbox(
            controls, from_=1, to=5000, width=5, textvariable=self.route_limit,
            style="Route.TSpinbox",
        )
        self.route_limit_box.pack(side=tk.LEFT, padx=(10, 0))
        self.search_button = ttk.Button(
            controls, text="Sök rutter", command=self._search, state="disabled",
            style="Primary.TButton",
        )
        self.search_button.pack(side=tk.RIGHT)

        section_header = tk.Frame(frame, bg="#f3f5f8")
        section_header.grid(row=1, column=0, sticky="ew", pady=(17, 8))
        tk.Label(section_header, text="Rutter", bg="#f3f5f8", fg="#17263d",
                 font=("TkDefaultFont", 14, "bold")).pack(side=tk.LEFT)
        self.status = tk.StringVar(value="Startar…")
        tk.Label(section_header, textvariable=self.status, bg="#f3f5f8", fg="#52647a",
                 font=("TkDefaultFont", 9), anchor="e").pack(side=tk.RIGHT)

        result_frame = tk.Frame(frame, bg="#ffffff", highlightbackground="#dce3eb",
                                highlightthickness=1)
        result_frame.grid(row=2, column=0, sticky="nsew")
        result_frame.columnconfigure(0, weight=1)
        result_frame.rowconfigure(0, weight=1)

        self.results = tk.Text(
            result_frame, wrap=tk.WORD, state=tk.DISABLED, padx=22, pady=18,
            font=("TkDefaultFont", 10), foreground="#263b53", background="#ffffff",
            borderwidth=0, highlightthickness=0, selectbackground="#bed8f1",
            spacing1=1, spacing3=2,
        )
        self.results.tag_configure("heading", font=("TkDefaultFont", 12, "bold"),
                                   foreground="#17263d", spacing3=8)
        self.results.tag_configure("route", font=("TkDefaultFont", 11, "bold"),
                                   foreground="#1559a0", spacing1=10, spacing3=6)
        self.results.tag_configure("place", lmargin1=12, lmargin2=32, spacing3=3)
        self.results.tag_configure("driftplats", font=("TkDefaultFont", 10, "bold"))
        self.results.tag_configure("parent", font=("TkDefaultFont", 10, "bold"),
                                   foreground="#1559a0", lmargin1=12, lmargin2=32, spacing1=5)
        self.results.tag_configure("child", lmargin1=28, lmargin2=48, spacing3=3)
        self.results.tag_configure("detail", foreground="#64748b", spacing1=10, spacing3=5)
        scrollbar = ttk.Scrollbar(result_frame, orient=tk.VERTICAL, command=self.results.yview)
        self.results.configure(yscrollcommand=scrollbar.set)
        self.results.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self._show_result(
            "Välj två trafikplatser när RINF-data har lästs in. "
            "Du kan skriva ortsnamn eller välja ett förslag."
        )

        footer = tk.Frame(frame, bg="#f3f5f8")
        footer.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.reload_button = ttk.Button(
            footer, text="Uppdatera RINF-data", style="Secondary.TButton",
            command=lambda: self._load_network(force_rebuild=True),
        )
        self.reload_button.pack(side=tk.RIGHT, padx=(12, 0))
        warning = tk.Label(
            footer, bg="#f3f5f8", fg="#52647a", justify=tk.LEFT,
            font=("TkDefaultFont", 9), anchor="w",
            text="RINF-nätet kan vara ofullständigt. Kontrollera spårförbindelser och trafikbeslut separat; detta är inget körbesked.",
            wraplength=650,
        )
        warning.pack(side=tk.LEFT, fill=tk.X, expand=True)
        warning.bind("<Configure>", lambda event: warning.configure(wraplength=max(100, event.width)))

    def _show_result(self, text: str) -> None:
        self.results.configure(state=tk.NORMAL)
        self.results.delete("1.0", tk.END)
        self.results.insert("1.0", text)
        self.results.configure(state=tk.DISABLED)

    def _show_routes(
        self, network: Network, origin: str, destination: str,
        routes: list[list[str]], truncated: bool,
    ) -> None:
        self.results.configure(state=tk.NORMAL)
        self.results.delete("1.0", tk.END)
        self.results.insert(tk.END, f"{origin}  →  {destination}\n", "heading")
        for index, route in enumerate(routes, start=1):
            self.results.insert(
                tk.END, f"Rutt {index}  ·  {network.route_distance(route) / 1000:.3f} km\n", "route"
            )
            def parent_of(place: str) -> str | None:
                parents = network.linjebok_parents.get(place, set())
                types = network.linjebok_types.get(place, set())
                return next(iter(parents)) if types == {"dpd"} and len(parents) == 1 else None

            for parent, places in groupby(route, key=parent_of):
                group = list(places)
                if parent is not None:
                    self.results.insert(tk.END, f"◆  {parent} driftplats\n", "parent")
                    for child_index, place in enumerate(group):
                        branch = "└─" if child_index == len(group) - 1 else "├─"
                        self.results.insert(tk.END, f"{branch}  {network.display_place(place)}\n", "child")
                else:
                    for place in group:
                        tags = ("place", "driftplats") if "dp" in network.linjebok_types.get(place, set()) else ("place",)
                        self.results.insert(tk.END, f"●   {network.display_place(place)}\n", tags)
        if truncated:
            summary = f"Visar {len(routes)} rutter. Fler kan finnas — höj maxantalet för att se fler."
        else:
            summary = f"Totalt {len(routes)} kandidatvägar."
        self.results.insert(
            tk.END,
            f"\n{summary}\n\nRINF-data hämtade {network.fetched_at}; "
            f"{network.skipped_sections} sträckor saknar nödvändiga uppgifter och ingår inte. "
            "Nätet kan vara ofullständigt; hållplatser som saknas i RINF visas inte. "
            "Kontrollera spårförbindelser och trafikbeslut separat.",
            "detail",
        )
        self.results.configure(state=tk.DISABLED)
        self.results.yview_moveto(0)

    def _load_network(self, force_rebuild: bool = False) -> None:
        if self.loading or self.searching:
            return
        self.loading = True
        self.network = None
        self._validate_station(self.origin, self.origin_error)
        self._validate_station(self.destination, self.destination_error)
        self.search_button.configure(state="disabled")
        self.origin.configure(state="disabled")
        self.destination.configure(state="disabled")
        self.reload_button.configure(state="disabled")
        self.status.set("Läser in trafikplatsnätet. Det kan ta en stund…")
        self._show_result(
            "Läser in RINF-nätet och trafikplatstyper från linjeböckerna.\n\n"
            "Första inläsningen efter att PDF:erna ändrats kan ta en stund.\n\n"
            "Du kan fortsätta använda fönstret medan filerna läses."
        )
        threading.Thread(target=self._load_worker, args=(force_rebuild,), daemon=True).start()

    def _load_worker(self, force_rebuild: bool) -> None:
        try:
            network = load_network(PDF_DIR, force_rebuild=force_rebuild)
        except Exception as error:
            self.events.put(("load_error", str(error)))
        else:
            self.events.put(("loaded", network))

    def _search(self) -> None:
        if self.network is None or self.searching:
            return
        try:
            limit = int(self.route_limit.get())
            if not 1 <= limit <= 5000:
                raise ValueError
        except ValueError:
            self.status.set("Ange ett maxantal mellan 1 och 5000.")
            return

        origin_text = self.origin.get().strip()
        destination_text = self.destination.get().strip()
        if not origin_text or not destination_text:
            self.status.set("Ange både start- och målort.")
            return

        origin_valid = self._validate_station(self.origin, self.origin_error)
        destination_valid = self._validate_station(self.destination, self.destination_error)
        if not origin_valid or not destination_valid:
            self.status.set("Kontrollera orterna före sökning.")
            return

        self.searching = True
        self.search_button.configure(state="disabled")
        self.reload_button.configure(state="disabled")
        self.status.set("Söker efter möjliga rutter…")
        self._show_result("Söker i RINF-underlaget…")
        threading.Thread(
            target=self._search_worker,
            args=(self.network, origin_text, destination_text, limit),
            daemon=True,
        ).start()

    def _search_worker(
        self, network: Network, origin_text: str, destination_text: str, limit: int
    ) -> None:
        try:
            origin = network.resolve(origin_text)
            destination = network.resolve(destination_text)
            routes = network.find_routes(origin, destination, limit)
        except Exception as error:
            self.events.put(("search_error", str(error)))
        else:
            self.events.put(
                (
                    "routes",
                    (network, network.names[origin], network.names[destination], routes, limit),
                )
            )

    def _validate_station(self, field: ttk.Combobox, error: tk.StringVar) -> bool:
        value = self.origin_value if field is self.origin else self.destination_value
        query = value.get().strip()
        field.state(["!invalid"])
        error.set("")
        if self.network is None or not query:
            return False
        try:
            self.network.resolve(query)
        except StationNotFound:
            field.state(["invalid"])
            error.set("Trafikplatsen finns inte i RINF-underlaget.")
            return False
        except AmbiguousStation:
            error.set("Flera träffar. Ange ett tydligare namn eller välj i listan.")
            return False
        return True

    def _station_changed(self, field: ttk.Combobox, error: tk.StringVar) -> None:
        self._validate_station(field, error)
        if self.network is None:
            return
        value = self.origin_value if field is self.origin else self.destination_value
        query = value.get().casefold().strip()
        names = sorted(set(self.network.names.values()), key=str.casefold)
        matches = [name for name in names if query in name.casefold()] if query else names
        field.configure(values=matches)

    def _process_events(self) -> None:
        while True:
            try:
                event, payload = self.events.get_nowait()
            except queue.Empty:
                break

            if event == "loaded":
                if not isinstance(payload, Network):
                    self.loading = False
                    self.reload_button.configure(state="normal")
                    self.status.set("Kunde inte läsa in RINF-data.")
                    self._show_result("Fel vid inläsning: oväntat resultat från RINF-läsaren.")
                    continue
                self.network = payload
                names = sorted(set(self.network.names.values()), key=str.casefold)
                for field in (self.origin, self.destination):
                    field.configure(state="normal", values=names)
                self._validate_station(self.origin, self.origin_error)
                self._validate_station(self.destination, self.destination_error)
                self.loading = False
                self.reload_button.configure(state="normal")
                self.search_button.configure(state="normal")
                self.status.set(f"Redo: {len(names)} trafikplatser inlästa.")
                self._show_result(
                    f"RINF-data hämtade {self.network.fetched_at} är inlästa. "
                    f"{self.network.skipped_sections} sträckor saknar nödvändiga uppgifter och ingår inte.\n\n"
                    "Skriv en ort eller välj ett förslag, välj maxantal rutter och klicka "
                    "på ”Visa möjliga rutter”."
                )
            elif event == "load_error":
                self.loading = False
                self.reload_button.configure(state="normal")
                self.status.set("Kunde inte läsa in RINF-data.")
                self._show_result(f"Fel vid inläsning:\n{payload}")
            elif event == "search_error":
                self.searching = False
                self.search_button.configure(state="normal")
                self.reload_button.configure(state="normal")
                self.status.set("Sökningen misslyckades.")
                self._show_result(f"Fel vid sökning:\n{payload}")
            elif event == "routes":
                self.searching = False
                self.search_button.configure(state="normal")
                self.reload_button.configure(state="normal")
                network, origin, destination, routes, limit = payload
                if not routes:
                    self.status.set("Ingen väg hittades.")
                    self._show_result(
                        f"Ingen väg hittades mellan {origin} och {destination} i RINF-underlaget.\n"
                        f"{network.skipped_sections} sträckor saknar nödvändiga uppgifter och ingår inte. "
                        "Även andra sträckor kan saknas."
                    )
                else:
                    truncated = len(routes) > limit
                    if truncated:
                        routes = routes[:limit]
                    if truncated:
                        self.status.set(f"Visar {limit} rutter; fler kan finnas.")
                    else:
                        self.status.set(f"Hittade {len(routes)} kandidatvägar.")
                    self._show_routes(network, origin, destination, routes, truncated)

        self.root.after(100, self._process_events)


def main() -> None:
    root = tk.Tk()
    LinjebokApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
