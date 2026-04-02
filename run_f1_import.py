from __future__ import annotations

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))

import argparse
from pathlib import Path

from vs_tool.etl import run_f1_import
from vs_tool.config import get_settings


def main():
    settings = get_settings()

    parser = argparse.ArgumentParser(description="F1 Unfallatlas CSV Import (minimal)")
    parser.add_argument("--year", type=int, required=True, help="Jahr der CSV (z.B. 2024)")
    parser.add_argument(
        "--file",
        type=str,
        required=False,
        help="Pfad zur CSV. Default: data/raw/Unfallorte<year>_LinRef.csv",
    )
    # Encoding-Argument komplett entfernt
    # parser.add_argument("--encoding", type=str, default="auto",
    #                     help="auto | utf-8 | iso-8859-1 ...")

    args = parser.parse_args()

    if args.file:
        csv_path = Path(args.file)
    else:
        # Default für deinen Dateinamen:
        # z.B. Unfallorte2024_LinRef.csv
        csv_path = settings.raw_dir / f"Unfallorte{args.year}_LinRef.csv"

    # Aufruf OHNE encoding → run_f1_import nimmt settings.csv_encoding ("utf-8")
    result = run_f1_import(str(csv_path), import_year=args.year)
    print(result)


if __name__ == "__main__":
    main()
