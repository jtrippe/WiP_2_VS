"""Runner for F2 interactive map generation."""
import sys
from pathlib import Path
# make 'src' importable when running the top-level script from project root
sys.path.insert(0, str(Path.cwd() / "src"))

from src.vs_tool.maps.map_generator import generate_map
import argparse

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--year", type=int)
    p.add_argument("--state", type=str)
    p.add_argument("--output", type=str)
    args = p.parse_args()

    html_path = generate_map(
        year=args.year,
        state_code=args.state,
        output_path=args.output,
        export_geojson=True,
    )
    print("Karte erzeugt:", html_path)

if __name__ == "__main__":
    main()