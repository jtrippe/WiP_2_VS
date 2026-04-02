"""Runner for F4 statistical analyses.

Usage:
  python run_f4_stats.py --start 2020-01-01 --end 2024-12-31 --bbox "50.4,8.5,50.6,8.7"

This script calls `vs_tool.f4.analysis` main() and prints output paths.
"""
import argparse
import sys
from pathlib import Path

# Ensure local `src/` is on sys.path so `vs_tool` is importable when running
# this script from the repository root without installing the package.
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
  sys.path.insert(0, str(SRC))

from vs_tool.f4 import analysis


def cli():
    p = argparse.ArgumentParser(description='Run F4 analyses and emit CSV/JSON in data/f4_results')
    p.add_argument('--start', type=str, default=None, help='Start date (YYYY-MM-DD)')
    p.add_argument('--end', type=str, default=None, help='End date (YYYY-MM-DD)')
    p.add_argument('--bbox', type=str, default=None, help='BBox: min_lat,min_lon,max_lat,max_lon')
    p.add_argument('--ags', type=str, default=None, help='AGS (8-stellig) für Admin-Filter')
    p.add_argument('--plz', type=str, default=None, help='Postleitzahl (PLZ) für räumliche Eingrenzung')
    p.add_argument('--admin_region', type=str, default=None, help='ULAND code (e.g. 06)')
    args = p.parse_args()
    analysis.main(start=args.start, end=args.end, bbox=args.bbox,
                  admin_region=args.admin_region, ags=args.ags, plz=args.plz)


if __name__ == '__main__':
    cli()
