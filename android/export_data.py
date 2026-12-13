"""Export the validated desktop caches as an offline Android data snapshot."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from linjebok_routes import PDF_DIR, _network_from_cache
from linjebok_types import apply_types, fingerprints, read_records


def main() -> None:
    with (ROOT / "routes.json").open(encoding="utf-8") as source:
        network = _network_from_cache(json.load(source))
    pdfs = sorted(PDF_DIR.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"Inga linjeboks-PDF:er hittades i {PDF_DIR}.")
    with (ROOT / "linjebok_types.json").open(encoding="utf-8") as source:
        records = read_records(json.load(source), fingerprints(pdfs))
    apply_types(network, records)
    data = {
        "version": 1,
        "fetched_at": network.fetched_at,
        "skipped_sections": network.skipped_sections,
        "names": network.names,
        "abbreviations": {key: sorted(values) for key, values in network.abbreviations.items() if values},
        "aliases": {key: sorted(values) for key, values in network.aliases.items()},
        "edges": {
            key: {destination: network.distances[key, destination] for destination in sorted(values)}
            for key, values in network.edges.items()
        },
        "types": {key: sorted(values) for key, values in network.linjebok_types.items()},
        "parents": {key: sorted(values) for key, values in network.linjebok_parents.items()},
    }
    destination = ROOT / "android" / "app" / "src" / "main" / "assets" / "network.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=destination.parent,
            suffix=".tmp", delete=False,
        ) as output:
            temporary_path = Path(output.name)
            json.dump(data, output, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            output.write("\n")
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    print(f"Exported {len(network.names)} places to {destination}")


if __name__ == "__main__":
    main()
