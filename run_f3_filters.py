#!/usr/bin/env python3
"""CLI runner for F3 filters. Call from VS Code terminal.

Examples:
  python run_f3_filters.py --start-year 2022 --end-year 2023 --months 1,2 --israd --limit 500
  python run_f3_filters.py --bbox 49.0,8.0,50.0,9.0 --poi-radius 250 --output-geojson out.geojson
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from vs_tool.f3.core import FilterParams, execute_filters, fetch_pois_overpass, count_filters
from vs_tool.db.mappings import ULAND_TO_TEXT, UWOCHENTAG_TO_TEXT


def _parse_list(s: str):
    return [int(x) for x in s.split(',') if x.strip()]


def _parse_bbox(s: str):
    parts = [float(x) for x in s.split(',')]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError('bbox must be min_lat,min_lon,max_lat,max_lon')
    return tuple(parts)


def _parse_point(s: str):
    parts = [float(x) for x in s.split(',')]
    if len(parts) != 2:
        raise argparse.ArgumentTypeError('point must be lat,lon')
    return (parts[0], parts[1])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--start-year', '--from-year', dest='start_year', type=int)
    p.add_argument('--end-year', '--to-year', dest='end_year', type=int)
    p.add_argument('--months', type=_parse_list)
    p.add_argument('--weekdays', type=_parse_list)
    p.add_argument('--hour-range', type=str, help='start-end (e.g. 7-9)')
    p.add_argument('--bbox', type=_parse_bbox, help='min_lat,min_lon,max_lat,max_lon')
    p.add_argument('--radius-center', type=_parse_point, help='lat,lon')
    p.add_argument('--radius-m', type=int)
    p.add_argument('--state', '--uland', dest='state', type=str, help='two-digit state code (ULAND), e.g. 06')
    p.add_argument('--severities', type=str, help='comma list of fatal,serious,light')
    p.add_argument('--israd', action='store_true')
    p.add_argument('--isped', action='store_true')
    p.add_argument('--limit', type=int, default=10000)
    p.add_argument('--output-geojson', type=str, help='write results to geojson')
    p.add_argument('--show-all', action='store_true', help='print all matching records (can be large)')
    p.add_argument('--output-csv', type=str, help='write all matches per year to CSV file')
    p.add_argument('--poi-radius', type=int, help='if set with --bbox, fetch POIs and run radius filters around each POI (meters)')

    args = p.parse_args()

    hour_range = None
    if args.hour_range:
        a, b = args.hour_range.split('-')
        hour_range = (int(a), int(b))

    severities = None
    if args.severities:
        severities = [s.strip() for s in args.severities.split(',') if s.strip()]

    params = FilterParams(
        start_year=args.start_year,
        end_year=args.end_year,
        months=args.months,
        weekdays=args.weekdays,
        hour_range=hour_range,
        bbox=args.bbox,
        radius_center=args.radius_center,
        radius_m=args.radius_m,
        uland=args.state,
        severities=severities,
        israd=args.israd or None,
        isped=args.isped or None,
    )

    # (no startup prints for Gemeindeschluessel when running CLI)

    # If poi-radius requested, fetch POIs then run per-POI
    if args.poi_radius and args.bbox:
        pois = fetch_pois_overpass(args.bbox)
        print(f'Found {len(pois)} POIs — filtering around each with radius {args.poi_radius} m')
        total_matches = 0
        aggregated = []
        for i, (plat, plon, pam, pname) in enumerate(pois, start=1):
            print(f'POI {i}: {pname or pam} @ {plat},{plon}')
            p2 = params.copy()
            p2.radius_center = (plat, plon)
            p2.radius_m = args.poi_radius
            out_geo = None
            if args.output_geojson:
                out_geo = f"{Path(args.output_geojson).with_suffix('')}_poi_{i}.geojson"
            matches = execute_filters(p2, limit=args.limit, output_geojson=out_geo)
            print(f' -> matches: {len(matches)}')
            total_matches += len(matches)
            aggregated.extend(matches)
        print(f'Total matches across POIs: {total_matches}')
        print(json.dumps({'total': total_matches, 'poi_count': len(pois)}))
        return

    # normal execution: if year range specified, produce per-year counts and examples
    if params.start_year is not None and params.end_year is not None:
        total = 0
        print()
        for year in range(params.start_year, params.end_year + 1):
            p_year = params.model_copy()
            p_year.start_year = year
            p_year.end_year = year
            cnt = count_filters(p_year)
            total += cnt
            print(f'\nJahr {year}: {cnt} Treffer (Beispiele):')
            if args.show_all:
                # fetch all matches for this year (no limit)
                matches = execute_filters(p_year, limit=None)
                # optionally write CSV
                if args.output_csv:
                    import csv
                    base_out = Path(args.output_csv)
                    stem = base_out.stem
                    suff = base_out.suffix or '.csv'
                    outp = base_out.with_name(f"{stem}_{year}{suff}")
                    outp.parent.mkdir(parents=True, exist_ok=True)
                    with outp.open('w', newline='', encoding='utf-8') as fh:
                        writer = csv.writer(fh)
                        writer.writerow(['accident_id','year','month','hour','land','ags','ukategorie','severity','istrad','istfuss','istkrad'])
                        for s in matches:
                            writer.writerow([
                                s.get('accident_id'), s.get('ujahr'), s.get('umonat'), s.get('ustunde'),
                                s.get('uland'), s.get('ags'), s.get('ukategorie'), s.get('severity'),
                                s.get('istrad'), s.get('istfuss'), s.get('istkrad')
                            ])
                    print(f'Wrote CSV: {outp}')
                else:
                    # print all to stdout
                    for s in execute_filters(p_year, limit=None):
                        aid = s.get('accident_id')
                        ym = f"{s.get('ujahr')}-{int(s.get('umonat')):02d}"
                        hour = s.get('ustunde')
                        # map land code to human readable text
                        land_code = s.get('uland')
                        land = ULAND_TO_TEXT.get(str(land_code).zfill(2), land_code) if land_code is not None else ''
                        ags = s.get('ags') or ''
                        kat = s.get('ukategorie')
                        sev = s.get('severity')
                        # participants: only show truthy ones
                        parts_map = [
                            ('istpkw', 'PKW'),
                            ('istrad', 'Radfahrer'),
                            ('istfuss', 'Fußgänger'),
                            ('istkrad', 'Krad'),
                            ('istgkfz', 'Gkfz'),
                            ('istsonstige', 'Sonstige'),
                        ]
                        participants = []
                        for key, label in parts_map:
                            val = s.get(key)
                            if val is None:
                                continue
                            try:
                                if isinstance(val, (int, float)) and float(val) > 0:
                                    participants.append(label)
                                    continue
                            except Exception:
                                pass
                            if str(val).lower() in ('1', 'true', 'x', 'yes'):
                                participants.append(label)
                        participants_str = ', '.join(participants) if participants else 'keine Angabe'
                        # weekday text before hour
                        wday = s.get('uwochentag')
                        weekday_text = UWOCHENTAG_TO_TEXT.get(int(wday)) if wday is not None else ''
                        if weekday_text is None:
                            weekday_text = str(wday) if wday is not None else ''
                        if weekday_text:
                            time_part = f"{weekday_text} Stunde {hour}"
                        else:
                            time_part = f"Stunde {hour}"
                        print(f"{aid}: {ym}, {time_part}, Bundesland: {land}, AGS {ags}, Schwere {kat} ({sev}), Beteiligte: {participants_str}")
            else:
                samples = execute_filters(p_year, limit=10)
                for s in samples[:9]:
                    aid = s.get('accident_id')
                    ym = f"{s.get('ujahr')}-{int(s.get('umonat')):02d}"
                    hour = s.get('ustunde')
                    land_code = s.get('uland')
                    land = ULAND_TO_TEXT.get(str(land_code).zfill(2), land_code) if land_code is not None else ''
                    ags = s.get('ags') or ''
                    kat = s.get('ukategorie')
                    sev = s.get('severity')
                    parts_map = [
                        ('istpkw', 'PKW'),
                        ('istrad', 'Radfahrer'),
                        ('istfuss', 'Fußgänger'),
                        ('istkrad', 'Krad'),
                        ('istgkfz', 'Gkfz'),
                        ('istsonstige', 'Sonstige'),
                    ]
                    participants = []
                    for key, label in parts_map:
                        val = s.get(key)
                        if val is None:
                            continue
                        try:
                            if isinstance(val, (int, float)) and float(val) > 0:
                                participants.append(label)
                                continue
                        except Exception:
                            pass
                        if str(val).lower() in ('1', 'true', 'x', 'yes'):
                            participants.append(label)
                    participants_str = ', '.join(participants) if participants else 'keine Angabe'
                    wday = s.get('uwochentag')
                    weekday_text = UWOCHENTAG_TO_TEXT.get(int(wday)) if wday is not None else ''
                    if weekday_text is None:
                        weekday_text = str(wday) if wday is not None else ''
                    if weekday_text:
                        time_part = f"{weekday_text} Stunde {hour}"
                    else:
                        time_part = f"Stunde {hour}"
                    print(f"{aid}: {ym}, {time_part}, Bundesland: {land}, AGS {ags}, Schwere {kat} ({sev}), Beteiligte: {participants_str}")
        print(f'\nGefundene Unfälle: {total}')
        return

    # fallback: single query
    res = execute_filters(params, limit=args.limit, output_geojson=args.output_geojson)
    print(f'Gefundene Unfälle: {len(res)}')
    if args.output_geojson is None:
        print(json.dumps(res[:5], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    from pathlib import Path
    main()
