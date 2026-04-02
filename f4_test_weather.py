"""CLI wrapper to test F4 weather enrichment.

Usage examples:
  $env:PYTHONPATH='src'; python f4_test_weather.py --start 2023-01 --end 2023-12
  $env:PYTHONPATH='src'; python f4_test_weather.py --start 2023-06 --bbox "54.0,9.5,55.0,11.0"

The script loads raw accidents via `extract_accidents`, enriches each accident
with monthly weather from Open-Meteo (no caching), computes averages and prints
summary statistics. If no DB is available the extractor may return an empty
DataFrame.
"""
import argparse
import sys
import os
from pathlib import Path
import pandas as pd

# Ensure local src/ is importable when run from project root
if 'src' not in sys.path:
    sys.path.insert(0, os.path.join(str(Path(__file__).resolve().parents[0]), 'src'))

from src.vs_tool.f4 import analysis


def parse_bbox(s: str):
    parts = [p.strip() for p in s.split(',') if p.strip()]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError('bbox must be min_lat,min_lon,max_lat,max_lon')
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3]))
    except Exception as e:
        raise argparse.ArgumentTypeError('bbox contains non-numeric values')


def main():
    p = argparse.ArgumentParser(description='F4 weather test CLI')
    p.add_argument('--start', type=str, default=None, help='Start date (YYYY or YYYY-MM or YYYY-MM-DD)')
    p.add_argument('--end', type=str, default=None, help='End date (YYYY or YYYY-MM or YYYY-MM-DD)')
    p.add_argument('--bbox', type=parse_bbox, default=None, help='Bounding box min_lat,min_lon,max_lat,max_lon')
    p.add_argument('--admin_region', type=str, default=None, help='uland code (e.g. 06)')
    p.add_argument('--ags', type=str, default=None, help='AGS (8-digit)')
    p.add_argument('--sample', type=int, default=10, help='Show up to N sample enriched rows')
    p.add_argument('--save', type=str, default=None, help='Optional CSV path to save enriched accidents')
    args = p.parse_args()

    start = analysis._normalize_date_input(args.start) if args.start else None
    end = analysis._normalize_date_input(args.end) if args.end else None

    print(f'Extracting accidents start={start} end={end} bbox={args.bbox} admin_region={args.admin_region} ags={args.ags}')
    try:
        acc_df = analysis.extract_accidents(start_date=start, end_date=end, bbox=args.bbox, admin_region=args.admin_region, ags=args.ags)
    except Exception as e:
        print('Error extracting accidents:', e)
        return 2

    if acc_df is None or acc_df.empty:
        print('No accidents found for the given filters.')
        return 0

    print(f'Found {len(acc_df)} accident rows — enriching with Open-Meteo (this may take time)')
    enriched = analysis.add_weather_to_accidents(acc_df)

    avgs = analysis.computeWeatherAverages(enriched)

    print('\n=== Weather averages (filtered accidents) ===')
    print(f"Avg temperature: {avgs.get('avg_temperature')}")
    print(f"Avg precipitation: {avgs.get('avg_precipitation')}")
    print(f"Avg wind speed: {avgs.get('avg_wind_speed')}")

    # show summary of how many rows have weather info
    has_temp = enriched['weather_temperature'].notna().sum() if 'weather_temperature' in enriched.columns else 0
    has_prec = enriched['weather_precipitation'].notna().sum() if 'weather_precipitation' in enriched.columns else 0
    has_wind = enriched['weather_wind_speed'].notna().sum() if 'weather_wind_speed' in enriched.columns else 0
    print('\nWeather coverage:')
    print(f"  temperature: {has_temp}/{len(enriched)} rows")
    print(f"  precipitation: {has_prec}/{len(enriched)} rows")
    print(f"  wind_speed: {has_wind}/{len(enriched)} rows")

    # print sample rows
    print('\nSample enriched rows:')
    sample_n = max(1, min(args.sample, len(enriched)))
    sample = enriched.head(sample_n)
    # limit wide cell outputs
    with pd.option_context('display.max_colwidth', 120):
        print(sample[['ujahr', 'umonat', 'lat', 'lon', 'weather_temperature', 'weather_precipitation', 'weather_wind_speed']].to_string(index=False))

    if args.save:
        try:
            enriched.to_csv(args.save, index=False)
            print(f'Saved enriched accidents to {args.save}')
        except Exception as e:
            print('Failed to save file:', e)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
