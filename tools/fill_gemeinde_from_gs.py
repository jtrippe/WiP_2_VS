#!/usr/bin/env python3
from pathlib import Path
import csv
import re
import sys


def build_ags_to_name_map(gs_path: Path) -> dict:
    """Parse Gemeindeschluessel.txt and return mapping ags -> name.

    Rules (per user):
    - record type '6': AGS are characters 11-18 (1-based) -> slice 10:18
    - record type '5': AGS are chars 11-15 + 20-22 -> slices 10:15 and 19:22
    - record type '4': no fixed AGS, collect any 8-digit sequences on the line and map to the name (Kreis)
    Name is taken from line[19:].strip() with trailing numbers removed (same logic as loader).
    """
    ags_map = {}
    if not gs_path.exists():
        raise FileNotFoundError(gs_path)

    with gs_path.open('r', encoding='utf-8') as f:
        for raw in f:
            line = raw.rstrip('\n')
            if not line:
                continue
            record_type = line[0]
            name_raw = line[19:].strip() if len(line) > 19 else ''
            name = re.sub(r"\s+\d+\s*$", "", name_raw).strip()
            if not name:
                continue

            if record_type == '6':
                if len(line) >= 18:
                    ags = line[10:18]
                    if re.fullmatch(r"\d{8}", ags):
                        ags_map[ags] = name

            elif record_type == '5':
                part1 = line[10:15] if len(line) >= 15 else ''
                part2 = line[19:22] if len(line) >= 22 else ''
                ags = part1 + part2
                if re.fullmatch(r"\d{8}", ags):
                    ags_map[ags] = name

            elif record_type == '4':
                for m in re.finditer(r"\d{8}", line):
                    ags_map[m.group(0)] = name

    return ags_map


def fill_gemeinde(input_csv: Path, output_csv: Path, gs_path: Path):
    ags_to_name = build_ags_to_name_map(gs_path)

    total = 0
    filled = 0
    still_missing = 0

    with input_csv.open('r', encoding='utf-8') as inf, output_csv.open('w', encoding='utf-8', newline='') as outf:
        reader = csv.DictReader(inf, delimiter=';')
        fieldnames = list(reader.fieldnames or [])
        if 'GemeindeName' not in fieldnames:
            fieldnames.append('GemeindeName')
        writer = csv.DictWriter(outf, fieldnames=fieldnames, delimiter=';')
        writer.writeheader()

        for row in reader:
            total += 1
            existing = (row.get('GemeindeName') or '').strip()
            if existing:
                writer.writerow(row)
                continue

            ags = (row.get('AGS') or '').strip()
            name = ''
            if ags:
                name = ags_to_name.get(ags, '')

            if name:
                row['GemeindeName'] = name
                filled += 1
            else:
                still_missing += 1

            writer.writerow(row)

    return total, filled, still_missing


def main():
    base = Path('.')
    annotated = base / 'data' / 'raw' / 'Unfallorte2023_LinRef.annotated.csv'
    gs = base / 'Gemeindeschluessel.txt'
    out = base / 'data' / 'raw' / 'Unfallorte2023_LinRef.filled.csv'

    print('Building AGS->Name map from', gs)
    total, filled, missing = fill_gemeinde(annotated, out, gs)
    print(f'Total rows: {total}, filled: {filled}, still missing: {missing}')
    print('Wrote output to', out)


if __name__ == '__main__':
    main()
