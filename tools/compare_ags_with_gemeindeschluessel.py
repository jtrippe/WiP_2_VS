#!/usr/bin/env python3
from pathlib import Path
import re
import sys


def load_ags_list(ags_file: Path) -> set:
    s = set()
    with ags_file.open('r', encoding='utf-8') as f:
        for line in f:
            v = line.strip()
            if v:
                s.add(v)
    return s


def parse_gemeindeschluessel(gs_file: Path) -> set:
    found = set()
    with gs_file.open('r', encoding='utf-8') as f:
        for line in f:
            if not line:
                continue
            record_type = line[0]
            # ensure line is long enough
            ln = line.rstrip('\n')
            if record_type == '6':
                # characters 11-18 (1-based) -> slice 10:18
                if len(ln) >= 18:
                    ags = ln[10:18]
                    if re.fullmatch(r"\d{8}", ags):
                        found.add(ags)

            elif record_type == '5':
                # characters 11-15 + 20-22 (1-based)
                # slices 10:15 and 19:22
                part1 = ln[10:15] if len(ln) >= 15 else ''
                part2 = ln[19:22] if len(ln) >= 22 else ''
                ags = part1 + part2
                if re.fullmatch(r"\d{8}", ags):
                    found.add(ags)

            elif record_type == '4':
                # For '4' records (Kreis header) the line contains the Kreis name.
                # We will also collect any 8-digit sequences present on the line as potential AGS.
                for m in re.finditer(r"\d{8}", ln):
                    found.add(m.group(0))

    return found


def main():
    base = Path('.')
    ags_file = base / 'data' / 'raw' / 'Unfallorte2023_LinRef.annotated.AGS.txt'
    gs_file = base / 'Gemeindeschluessel.txt'

    if not ags_file.exists():
        print('AGS list not found:', ags_file)
        sys.exit(1)
    if not gs_file.exists():
        print('Gemeindeschluessel.txt not found:', gs_file)
        sys.exit(1)

    ags_list = load_ags_list(ags_file)
    gs_ags = parse_gemeindeschluessel(gs_file)

    matched = ags_list & gs_ags
    unmatched = ags_list - gs_ags

    print(f'Total AGS in list: {len(ags_list)}')
    print(f'Total AGS found in Gemeindeschluessel (by rules): {len(gs_ags)}')
    print(f'Matched: {len(matched)}')
    print(f'Unmatched: {len(unmatched)}')

    out_unmatched = base / 'data' / 'raw' / 'UnmatchedAGS.txt'
    with out_unmatched.open('w', encoding='utf-8') as f:
        for a in sorted(unmatched):
            f.write(a + '\n')

    print('Wrote unmatched to', out_unmatched)


if __name__ == '__main__':
    main()
