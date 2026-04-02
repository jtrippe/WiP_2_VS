#!/usr/bin/env python3
"""Annotate raw Unfallorte CSVs with AGS and names from Gemeindeschluessel.

Usage (demo):
  python tools/annotate_raw_csvs.py --input data/raw/Unfallorte2023_LinRef.csv --limit 50

If no --output is given, writes to the same folder with suffix `.annotated.csv`.
"""
from __future__ import annotations
import csv
import sys
from pathlib import Path
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vs_tool.db import mappings


def ags_from_row(row: dict) -> str:
    # Expect columns ULAND, UREGBEZ, UKREIS, UGEMEINDE
    return mappings.ags_from_components(row.get("ULAND") or row.get("Uland") or row.get("uland"),
                                        row.get("UREGBEZ") or row.get("Uregbez") or row.get("uregbez"),
                                        row.get("UKREIS") or row.get("Ukreis") or row.get("ukreis"),
                                        row.get("UGEMEINDE") or row.get("Ugemeinde") or row.get("ugemeinde"))


def annotate_file(input_path: Path, output_path: Path, limit: int | None = None, delimiter=';'):
    with input_path.open("r", encoding="utf-8") as inf:
        reader = csv.DictReader(inf, delimiter=delimiter)
        fieldnames = list(reader.fieldnames or [])
        extras = ["AGS", "GemeindeName", "KreisName", "RegBezName"]
        out_fieldnames = fieldnames + extras

        with output_path.open("w", encoding="utf-8", newline='') as outf:
            writer = csv.DictWriter(outf, fieldnames=out_fieldnames, delimiter=delimiter)
            writer.writeheader()
            for i, row in enumerate(reader):
                ags = ags_from_row(row)
                # build components key
                key = mappings.key_from_components(row.get("ULAND") or row.get("Uland") or row.get("uland"),
                                                   row.get("UREGBEZ") or row.get("Uregbez") or row.get("uregbez"),
                                                   row.get("UKREIS") or row.get("Ukreis") or row.get("ukreis"),
                                                   row.get("UGEMEINDE") or row.get("Ugemeinde") or row.get("ugemeinde"))
                gemeinde = mappings.UGEMEINDE_TO_TEXT.get(key) or ""
                kreis = mappings.UKREIS_TO_TEXT.get(key[:3]) if len(key) >= 3 else ""
                regbez = mappings.UREGBEZ_TO_TEXT.get(key[:2]) if len(key) >= 2 else ""

                out = dict(row)
                out.update({"AGS": ags, "GemeindeName": gemeinde, "KreisName": kreis, "RegBezName": regbez})
                writer.writerow(out)

                if limit and i + 1 >= limit:
                    break


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, help="Input CSV file (default: process all .csv in data/raw)")
    p.add_argument("--output", type=Path, help="Output CSV path")
    p.add_argument("--limit", type=int, default=None, help="Limit rows (for demo)")
    p.add_argument("--delimiter", default=';', help="CSV delimiter (default ';')")
    args = p.parse_args()

    raw_dir = Path("data/raw")
    if args.input:
        inputs = [args.input]
    else:
        inputs = sorted(raw_dir.glob("*.csv"))

    for inp in inputs:
        out = args.output or inp.with_name(inp.stem + ".annotated.csv")
        print(f"Annotating {inp} -> {out} (limit={args.limit})")
        annotate_file(inp, out, limit=args.limit, delimiter=args.delimiter)


if __name__ == "__main__":
    main()
