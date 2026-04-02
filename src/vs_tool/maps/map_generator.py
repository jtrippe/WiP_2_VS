from pathlib import Path
import json
import pandas as pd
import folium
from folium.plugins import HeatMap, MarkerCluster, Draw
import branca
import requests
import time

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker, Session
from typing import Optional

from vs_tool.config import get_settings
from vs_tool.db.models import AccidentRecord
from vs_tool.db.mappings import (
    UKATEGORIE_TO_SEVERITY,
    ULICHTVERH_TO_TEXT,
    USTRZUSTAND_TO_TEXT,
    UWOCHENTAG_TO_TEXT,
    UTYP1_TO_TEXT,
    UART_TO_TEXT,
    ULAND_TO_TEXT,
    UKREIS_TO_TEXT,
        find_kreis_name_in_file,
)

# ganz oben in map_generator.py (oder unter die anderen Helper)
def _records_to_df(records):
    rows = []
    for r in records:
        rows.append({
            "lat": float(r.ygcswgs84),
            "lon": float(r.xgcswgs84),
            "UKATEGORIE": r.ukategorie,
            "UTYP1": r.utyp1,
            "UART": r.uart,
            "ULICHTVERH": r.ulichtverh,
            "USTRZUSTAND": r.ustrzustand,
            "IstStrassenzustand": r.ustrzustand,
            "road_text": r.road_text,
            "UWOCHENTAG": r.uwochentag,
            "UJAHR": str(r.ujahr) if r.ujahr is not None else '',
            "UMONAT": str(r.umonat) if r.umonat is not None else '',
            "USTUNDE": str(r.ustunde) if r.ustunde is not None else '',
            "ULAND": r.uland,
            "UGEMEINDE": str(r.ugemeinde) if r.ugemeinde is not None else '',
            "GemeindeName": r.ugemeinde_text,
            "IstPKW": r.istpkw,
            "IstRad": r.istrad,
            "IstFuss": r.istfuss,
            "IstKrad": r.istkrad,
            "IstGkfz": r.istgkfz,
            "IstSonstige": r.istsonstige,
            "AGS": r.ags,
            "UKREIS": str(r.ukreis) if r.ukreis is not None else '',
            "UREGBEZ": str(r.uregbez) if r.uregbez is not None else '',
        })
    return pd.DataFrame(rows)



def _parse_coords(df):
    if 'XGCSWGS84' in df.columns and 'YGCSWGS84' in df.columns:
        df['lon'] = df['XGCSWGS84'].astype(str).str.replace(',', '.')
        df['lat'] = df['YGCSWGS84'].astype(str).str.replace(',', '.')
        df['lon'] = pd.to_numeric(df['lon'], errors='coerce')
        df['lat'] = pd.to_numeric(df['lat'], errors='coerce')
    return df


def _severity_color(cat):
    try:
        c = int(cat)
    except Exception:
        return 'gray'
    if c == 1:
        return 'red'      # Getötete (fatal)
    if c == 2:
        return 'orange'   # Schwerverletzte (serious)
    if c == 3:
        return 'yellow'   # Leichtverletzte (light)
    return 'gray'


def _coalesce(*vals):
    """Return the first value that is not None and not an empty/whitespace string.

    This preserves numeric zero (0) which is falsy in Python but a valid
    road-condition code that should be mapped (e.g. 0 -> 'trocken').
    """
    for v in vals:
        if v is None:
            continue
        if isinstance(v, str) and v.strip() == '':
            continue
        return v
    return ''


def _participants(row):
    """Return a human-readable comma-separated list of involved participant types."""
    mapping = [
        ('IstPKW', 'PKW'),
        ('IstRad', 'Radfahrer'),
        ('IstFuss', 'Fußgänger'),
        ('IstKrad', 'Krad'),
        ('IstGkfz', 'Gkfz'),
        ('IstSonstige', 'Sonstige'),
    ]
    parts = []
    for col, label in mapping:
        try:
            val = row.get(col, None)
        except Exception:
            val = None
        if val is None:
            continue
        s = str(val).strip()
        if not s:
            continue
        # Accept numeric >0 or common truthy markers
        try:
            if float(s.replace(',', '.')) > 0:
                parts.append(label)
                continue
        except Exception:
            pass
        if s.lower() in ('1', 'true', 'x', 'yes'):
            parts.append(label)
    return ', '.join(parts) if parts else 'keine Angabe'


def _kreis_name(row):
    """Return the Kreis name using mapping loaded from Gemeindeschluessel.

    Falls kein Name gefunden wird, geben wir den rohen UKREIS-Wert zurück.
    """
    try:
        uland = str(row.get('ULAND', '')).zfill(2)
        uregbez = row.get('UREGBEZ', '')
        ukreis = row.get('UKREIS', '')
        if uregbez is None or uregbez == '':
            return str(ukreis)
        # cast to int where possible
        try:
            uregbez_i = int(str(uregbez))
        except Exception:
            return str(ukreis)
        try:
            ukreis_i = int(str(ukreis))
        except Exception:
            return str(ukreis)
        name = UKREIS_TO_TEXT.get((uland, uregbez_i, ukreis_i))
        if name:
            return name
        # fallback: try scanning the Gemeindeschluessel.txt for Kreis header
        try:
            fk = find_kreis_name_in_file(csv_path=str(Path(__file__).parents[3] / 'Gemeindeschluessel.txt'), uland=uland, uregbez=uregbez_i, ukreis=ukreis_i)
            if fk:
                return fk
        except Exception:
            pass
        return str(ukreis)
    except Exception:
        return str(row.get('UKREIS',''))


def generate_map(
    csv_paths=None,           # bleibt ungenutzt, wenn du nur DB willst
    output_path=None,
    export_geojson=False,
    state_code=None,
    fetch_pois=False,
    year=None,               # optional
    years: Optional[list] = None,  # optional list of years to include

):

    """Generate interactive Folium map from CSVs and optionally export GeoJSON.

    Parameters
    - csv_paths: iterable of CSV paths (semicolon-delimited, decimal-comma coords). If None, uses `data/raw/Unfallorte*_LinRef.csv`.
    - output_path: target HTML path. If None, writes `data/f2_interactive_map.html` in repo `data/`.
    - export_geojson: when True, writes a `.geojson` alongside the HTML.
    - state_code: optional string (e.g. '06') to filter records by AGS/ULAND for a single state.

    Returns: string path to the written HTML file.
    """
    print(f"[generate_map] START fetch_pois={fetch_pois}, state_code={state_code},year={year}, years={years}")
    poi_tags = ('school', 'kindergarten')
    base = Path(__file__).parents[3]

    settings = get_settings()
    engine = create_engine(settings.sqlalchemy_url())
    SessionLocal = sessionmaker(bind=engine)
    session: Session = SessionLocal()

    try:
        #from sqlalchemy import select  # falls oben schon importiert, weglassen
        stmt = select(AccidentRecord)

        if state_code:
            stmt = stmt.where(AccidentRecord.uland == str(state_code).zfill(2))
        if year:
            stmt = stmt.where(AccidentRecord.ujahr == int(year))
        elif years:
            try:
                years = [int(y) for y in years]
                stmt = stmt.where(AccidentRecord.ujahr.in_(years))
            except Exception:
                pass

        records = session.execute(stmt).scalars().all()
        if not records:
            raise RuntimeError("Keine Unfalldaten für die gewählten Filter gefunden")

        df = _records_to_df(records)
        df = df.dropna(subset=["lat", "lon"])
    finally:
        session.close()

         # Mittelpunkt für die Karte bestimmen
    mean_lat = df["lat"].astype(float).mean()
    mean_lon = df["lon"].astype(float).mean()
   


    # Helper: fetch POIs from Overpass (defined before use)
    def fetch_pois_overpass(bbox, out_path, tags=('school', 'kindergarten')):
        """Fetch POIs from Overpass API for given bbox and save GeoJSON to out_path.

        Uses a regex on the amenity tag to match multiple values, adds a timeout
        and User-Agent header, and tries multiple Overpass endpoints as fallback.
        bbox: (south, west, north, east)
        out_path: Path or string
        tags: iterable of amenity values
        """
        outp = Path(out_path)
        if outp.exists():
            print(f"POI cache exists: {outp}")
            return str(outp)

        # Overpass kann bei zu großen Bounding-Boxen Probleme haben:
        # deshalb splitten wir die bbox in Kacheln.
        tag_regex = '|'.join(tags)

        def _split_bbox(bbox, max_deg=0.3):
            south, west, north, east = bbox
            lat_span = max(0.0, north - south)
            lon_span = max(0.0, east - west)
            lat_tiles = max(1, int((lat_span / max_deg) + (0 if lat_span % max_deg == 0 else 1)))
            lon_tiles = max(1, int((lon_span / max_deg) + (0 if lon_span % max_deg == 0 else 1)))
            lat_step = lat_span / lat_tiles if lat_tiles > 0 else lat_span
            lon_step = lon_span / lon_tiles if lon_tiles > 0 else lon_span
            boxes = []
            for i in range(lat_tiles):
                s = south + i * lat_step
                n = south + (i + 1) * lat_step
                if i == lat_tiles - 1:
                    n = north
                for j in range(lon_tiles):
                    w = west + j * lon_step
                    e = west + (j + 1) * lon_step
                    if j == lon_tiles - 1:
                        e = east
                    boxes.append((s, w, n, e))
            return boxes

        endpoints = [
            'https://overpass-api.de/api/interpreter',
            'https://overpass.kumi.systems/api/interpreter',
            'https://overpass.openstreetmap.fr/api/interpreter',
        ]
        headers = {'User-Agent': 'vs_tool/1.0 (+https://github.com)'}

        # bbox in Kacheln aufteilen
        tiles = _split_bbox(bbox, max_deg=0.3)
        print(f"[POI] Tiles total={len(tiles)} for bbox={bbox}")

        seen = set()
        features = []

        for idx, tb in enumerate(tiles):
            print(f"[POI] Processing tile {idx+1}/{len(tiles)} bbox={tb}")
            q = f"""
            [out:json][timeout:120];
            (
            node["amenity"~"^({tag_regex})$"]({tb[0]},{tb[1]},{tb[2]},{tb[3]});
            way["amenity"~"^({tag_regex})$"]({tb[0]},{tb[1]},{tb[2]},{tb[3]});
            relation["amenity"~"^({tag_regex})$"]({tb[0]},{tb[1]},{tb[2]},{tb[3]});
            );
            out center;
            """

            data = None
            last_exc = None
            for ep in endpoints:
                try:
                    print(f"[POI] TRY  {ep} for tile {idx+1}/{len(tiles)}")
                    r = requests.post(ep, data={'data': q}, headers=headers, timeout=60)
                    r.raise_for_status()
                    data = r.json()
                    print(f"[POI] OK   {ep} for tile {idx+1}/{len(tiles)}")
                    break
                except Exception as e:
                    print(f"[POI] FAIL {ep} for tile {idx+1}/{len(tiles)}: {e}")
                    last_exc = e
                    time.sleep(1)
                    continue

            if data is None:
                print(f"[POI] All endpoints failed for tile {idx+1}/{len(tiles)}: {last_exc}")
                # wir brechen nicht komplett ab, sondern machen mit anderen Tiles weiter
                continue


            for el in data.get('elements', []):
                osm_type = el.get('type')
                osm_id = el.get('id')
                if osm_type is None or osm_id is None:
                    continue
                key = f"{osm_type}/{osm_id}"
                if key in seen:
                    continue

                if osm_type == 'node':
                    lon = el.get('lon'); lat = el.get('lat')
                else:
                    c = el.get('center') or {}
                    lon = c.get('lon'); lat = c.get('lat')
                if lat is None or lon is None:
                    continue

                props = el.get('tags', {}) or {}
                props['_osmid'] = osm_id
                props['_type'] = osm_type
                features.append({
                    'type': 'Feature',
                    'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
                    'properties': props
                })
                seen.add(key)

            # kleine Pause zwischen den Tiles, um den Overpass-Server nicht zu überlasten
            time.sleep(0.8)

        geo = {'type': 'FeatureCollection', 'features': features}
        outp.parent.mkdir(parents=True, exist_ok=True)
        with outp.open('w', encoding='utf-8') as fh:
            json.dump(geo, fh, ensure_ascii=False)
        print(f"WROTE POI GeoJSON: {outp} (features={len(features)})")
        return str(outp)


    # Optionally fetch and add POI layer (OSM Overpass) bounded by data extent
    if fetch_pois:
        min_lat = float(df['lat'].astype(float).min())
        max_lat = float(df['lat'].astype(float).max())
        min_lon = float(df['lon'].astype(float).min())
        max_lon = float(df['lon'].astype(float).max())
        # small padding to bbox
        pad_lat = max(0.02, (max_lat - min_lat) * 0.05)
        pad_lon = max(0.02, (max_lon - min_lon) * 0.05)
        bbox = (min_lat - pad_lat, min_lon - pad_lon, max_lat + pad_lat, max_lon + pad_lon)
        state_tag = state_code or 'all'
        poi_path = base / 'data' / f'pois_{state_tag}_schools_kitas.geojson'
        try:
            poi_file = fetch_pois_overpass(bbox, poi_path, tags=poi_tags)
            # load and add POIs
            try:
                with open(poi_file, 'r', encoding='utf-8') as pf:
                    gj = json.load(pf)
                poi_layer = folium.FeatureGroup(name='Schulen / Kitas')
                mc = MarkerCluster().add_to(poi_layer)
                for feat in gj.get('features', []):
                    coords = feat.get('geometry', {}).get('coordinates')
                    if not coords or len(coords) < 2:
                        continue
                    lon, lat = coords[0], coords[1]
                    props = feat.get('properties', {}) or {}
                    label = props.get('name') or props.get('official_name') or props.get('operator') or 'Schule / Kita'
                    popup = f"<b>{label}</b><br/>{props.get('amenity','') or ''}"
                    folium.Marker((lat, lon), popup=popup, icon=folium.Icon(icon='info-sign', color='blue')).add_to(mc)
                poi_layer.add_to(m)
            except Exception:
                pass
        except Exception:
            pass

    # (Overpass fetch helper defined above)


    # Base map: only OpenStreetMap
    m = folium.Map(location=[mean_lat, mean_lon], zoom_start=8, tiles='OpenStreetMap', width='100%', height=600)

    # Add draw controls so users can draw a rectangle or circle to query spatially.
    draw = Draw(export=True, draw_options={
        'polyline': False,
        'polygon': False,
        'marker': False,
        'circlemarker': False,
        'circle': True,
        'rectangle': True
    })
    draw.add_to(m)

    # Keep draw controls enabled so users can draw circles/rectangles,
    # but remove the injected JS that prompted for input or sent alerts.
    # Any interaction with drawn shapes is handled by the parent app (iframe).

    heat_data = df[['lat', 'lon']].astype(float).values.tolist()
    HeatMap(heat_data, radius=12, blur=10, min_opacity=0.3).add_to(folium.FeatureGroup(name='Heatmap').add_to(m))

    marker_cluster = MarkerCluster(name='Einzelereignisse').add_to(m)
    # Load cached POIs if available (used for proximity checks)
    state_tag = state_code or 'all'
    poi_cache_path = base / 'data' / f'pois_{state_tag}_schools_kitas.geojson'
    poi_list = []
    if poi_cache_path.exists():
        try:
            with poi_cache_path.open('r', encoding='utf-8') as pf:
                pj = json.load(pf)
            for feat in pj.get('features', []):
                geom = feat.get('geometry') or {}
                coords = geom.get('coordinates') or []
                if not coords or len(coords) < 2:
                    continue
                lon_p, lat_p = coords[0], coords[1]
                props = feat.get('properties') or {}
                name = props.get('name') or props.get('official_name') or props.get('operator') or ''
                amen = props.get('amenity') or ''
                poi_list.append((float(lat_p), float(lon_p), amen, name))
        except Exception:
            poi_list = []

    # Add visible POI markers (small icons) as a separate layer (off by default)
    if poi_list:
        poi_vis = folium.FeatureGroup(name='POI: Schulen/Kitas', show=False)
        for plat, plon, pam, pname in poi_list:
            try:
                color = 'blue' if pam == 'school' else 'green' if pam == 'kindergarten' else 'gray'
                label = pname or pam or 'Schule / Kita'
                folium.CircleMarker(location=(plat, plon), radius=3, color=color, fill=True, fill_color=color, fill_opacity=0.9, popup=folium.Popup(label, max_width=200)).add_to(poi_vis)
            except Exception:
                continue
        poi_vis.add_to(m)

    # distance helper (haversine) -> meters
    from math import radians, sin, cos, asin, sqrt
    def haversine_m(lat1, lon1, lat2, lon2):
        R = 6371000.0
        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)
        a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
        c = 2 * asin(sqrt(a))
        return R * c

    def nearest_poi(lat, lon, max_m=500):
        if not poi_list:
            return None
        # quick bbox prefilter: convert max_m to ~degrees (approx)
        deg_radius = max_m / 111320.0
        lat_min = lat - deg_radius
        lat_max = lat + deg_radius
        lon_min = lon - deg_radius
        lon_max = lon + deg_radius
        best = None
        best_d = float('inf')
        # only compute haversine for close candidates
        for plat, plon, pam, pname in poi_list:
            try:
                if not (lat_min <= plat <= lat_max and lon_min <= plon <= lon_max):
                    continue
                d = haversine_m(lat, lon, plat, plon)
            except Exception:
                continue
            if d < best_d:
                best_d = d
                best = (pam, pname, d)

        def _format_amen(amen_raw: str) -> str:
            if not amen_raw:
                return ''
            a = str(amen_raw).lower()
            if 'school' in a:
                return 'Schule'
            if 'kind' in a or 'kita' in a or 'tages' in a:
                return 'Kindergarten/Kita'
            return amen_raw

        if best is None:
            return None
        if best[2] <= max_m:
            pam, pname, pd = best
            return (_format_amen(pam), pname, pd)
        return None
    for _, row in df.iterrows():
        try:
            lat = float(row['lat'])
            lon = float(row['lon'])
        except Exception:
            continue
        # raw category (numeric) used for coloring
        raw_ukategorie = row.get('UKATEGORIE', '')
        color = _severity_color(raw_ukategorie)
        # Map codes -> human readable texts
        def _map(mapping, val, zfill=None):
            """Robust mapping helper: accepts int/str/numpy types and preserves 0.

            Returns a human-readable string or empty string when no mapping.
            """
            if val is None:
                return ''
            # zfill handling (for codes like ULand)
            if zfill is not None:
                try:
                    key = str(val).zfill(zfill)
                    return mapping.get(key, str(val))
                except Exception:
                    pass
            # direct lookup (handles int keys)
            try:
                if val in mapping:
                    return mapping.get(val, '')
            except Exception:
                pass
            # try integer conversion (handles numpy.int64, '0', etc.)
            try:
                ik = int(val)
                if ik in mapping:
                    return mapping.get(ik, '')
            except Exception:
                pass
            # try string key
            try:
                sval = str(val)
                if sval in mapping:
                    return mapping.get(sval, '')
            except Exception:
                pass
            # fallback: return pretty string of value or empty
            s = str(val)
            return s if s and s.lower() != 'nan' else ''
        # prepare date/hour display (available regardless of GemeindeName)
        yv = (row.get('UJAHR', '') or '').strip()
        mv = (row.get('UMONAT', '') or '').strip()
        hv = (row.get('USTUNDE', '') or '').strip()
        date_part = ''
        if yv and mv:
            date_part = f"{yv}-{mv}"
        elif yv:
            date_part = yv
        elif mv:
            date_part = mv
        if hv:
            if date_part:
                date_hour = f"{date_part}, {hv} Uhr"
            else:
                date_hour = f"{hv} Uhr"
        else:
            date_hour = date_part

        # default popup template (will be used if GemeindeName branch doesn't override)
        popup_html = ('<b>{date_hour}</b><br>'
                      '<b>Unfalltyp:</b> {typ}<br><b>Unfallart:</b> {uart}<br>'
                      '<b>Beteiligte:</b> {beteiligte}<br>'
                      '<b>Schwere:</b> {kat}<br>'
                      '<b>Licht:</b> {licht}<br><b>Fahrbahn:</b> {zustand}<br>'
                      '<b>Wochentag:</b> {wochentag}<br>'
                      '<span class="near-poi"><b>Nahe Einrichtung:</b> {near_poi}</span><br>'
                      '<small>AGS: {ags} / Bundesland: {ul} / Kreis: {k} / Gemeinde: {g}</small>')
        # prepare a params dict common to all branches so it's always defined
        params = {
            'date_hour': date_hour,
            'y': yv,
            'm': mv,
            'h': hv,
            'typ': _map(UTYP1_TO_TEXT, row.get('UTYP1', '')),
            'uart': _map(UART_TO_TEXT, row.get('UART', '')),
            'beteiligte': _participants(row),
            'kat': _map(UKATEGORIE_TO_SEVERITY, raw_ukategorie),
            'licht': _map(ULICHTVERH_TO_TEXT, row.get('ULICHTVERH', '')),
            'zustand': _map(USTRZUSTAND_TO_TEXT, _coalesce(row.get('USTRZUSTAND'), row.get('IstStrassenzustand'), row.get('STRZUSTAND'), row.get('Fahrbahnzustand'), '')),
            'wochentag': _map(UWOCHENTAG_TO_TEXT, row.get('UWOCHENTAG', '')),
            'g': 'keine Gemeinde',
            'ags': row.get('AGS', ''),
            'ul': _map(ULAND_TO_TEXT, row.get('ULAND', ''), zfill=2),
            'k': _kreis_name(row),
            'ug': row.get('UGEMEINDE', ''),
            'near_poi': 'keine Angabe',
        }
        # Show GemeindeName only if UREGBEZ is not '0'
        uregbez_val = (row.get('UREGBEZ') or '').strip()
        if uregbez_val == '0' or uregbez_val == '':
            gemeinde = 'keine Gemeinde'
        else:
            gval = row.get('GemeindeName')
            if pd.isna(gval) or (isinstance(gval, str) and gval.strip() == ''):
                gemeinde = 'keine Gemeinde'
            else:
                import re
                s = str(gval).strip()
                # remove digits
                s = re.sub(r"\d+", "", s)
                # remove non-letter characters (keep common Latin letters and spaces)
                s = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿÄÖÜäöüß\s]", " ", s)
                # collapse multiple spaces
                s = ' '.join(s.split())
                gemeinde = s if s else 'keine Gemeinde'
                # combine year-month and hour into one display string like "2024-11, 14 Uhr"
                yv = (row.get('UJAHR', '') or '').strip()
                mv = (row.get('UMONAT', '') or '').strip()
                hv = (row.get('USTUNDE', '') or '').strip()
                date_part = ''
                if yv and mv:
                    date_part = f"{yv}-{mv}"
                elif yv:
                    date_part = yv
                elif mv:
                    date_part = mv
                if hv:
                    if date_part:
                        date_hour = f"{date_part}, {hv} Uhr"
                    else:
                        date_hour = f"{hv} Uhr"
                else:
                    date_hour = date_part

                    popup_html = ('<b>{date_hour}</b><br>'
                        '<b>Unfalltyp:</b> {typ}<br><b>Unfallart:</b> {uart}<br>'
                        '<b>Beteiligte:</b> {beteiligte}<br>'
                        '<b>Schwere:</b> {kat}<br>'
                        '<b>Licht:</b> {licht}<br><b>Fahrbahn:</b> {zustand}<br>'
                        '<b>Wochentag:</b> {wochentag}<br>'
                        '<span class="near-poi"><b>Nahe Einrichtung:</b> {near_poi}</span><br>'
                        '<small>AGS: {ags} / Bundesland: {ul} / Kreis: {k} / Gemeinde: {g}</small>')

                params = {
                    'date_hour': date_hour,
                    'y': yv,
                    'm': mv,
                    'h': hv,
            'typ': _map(UTYP1_TO_TEXT, row.get('UTYP1', '')),
            'uart': _map(UART_TO_TEXT, row.get('UART', '')),
            'beteiligte': _participants(row),
            'kat': _map(UKATEGORIE_TO_SEVERITY, raw_ukategorie),
            'licht': _map(ULICHTVERH_TO_TEXT, row.get('ULICHTVERH', '')),
            # road condition: accept several possible source column names
            'zustand': _map(USTRZUSTAND_TO_TEXT, _coalesce(row.get('USTRZUSTAND'), row.get('IstStrassenzustand'), row.get('STRZUSTAND'), row.get('Fahrbahnzustand'), '')),
            'wochentag': _map(UWOCHENTAG_TO_TEXT, row.get('UWOCHENTAG', '')),
            'g': gemeinde,
            'ags': row.get('AGS', ''),
            'ul': _map(ULAND_TO_TEXT, row.get('ULAND', ''), zfill=2),
            'k': _kreis_name(row),
            'ug': row.get('UGEMEINDE', ''),
        }
        # proximity to nearest POI (school/kindergarten)
        try:
            near = nearest_poi(lat, lon, max_m=250)
            if near:
                amen, pname, distm = near
                pname_disp = pname or ''
                params['near_poi'] = f"{amen}: {pname_disp} ({int(distm)} m)"
            else:
                params['near_poi'] = 'keine in 250 m'
        except Exception:
            params['near_poi'] = 'keine Angabe'
        popup_html = popup_html.format(**params)
        folium.CircleMarker(location=(lat, lon), radius=5, color=color, fill=True, fill_color=color, fill_opacity=0.8, popup=folium.Popup(popup_html, max_width=300)).add_to(marker_cluster)

    legend_html = '''
<div style="position: fixed; bottom: 20px; left: 50px; width:170px; z-index:9999; font-size:14px;">
  <b>Legende</b><br>
  <i style="background:red;width:10px;height:10px;display:inline-block;margin-right:6px;"></i> Getötete<br>
  <i style="background:orange;width:10px;height:10px;display:inline-block;margin-right:6px;"></i> Schwerverletzte<br>
  <i style="background:yellow;width:10px;height:10px;display:inline-block;margin-right:6px;"></i> Leichtverletzte<br>
</div>
'''
    m.get_root().html.add_child(branca.element.Element(legend_html))
    # Control: toggle visibility of 'near-poi' lines inside popups
    control_html = '''
<div style="position: fixed; top: 10px; right: 10px; z-index:9999; background: white; padding:6px; border-radius:4px; box-shadow: 0 1px 4px rgba(0,0,0,0.2);">
    <label style="font-size:13px; font-family: sans-serif;"><input type="checkbox" id="toggleNearPoi"> Zeige nahe Einrichtungen in Popups</label>
</div>
<script>
(function(){
    const checkbox = document.getElementById('toggleNearPoi');
    function setVisibility(visible){
        document.querySelectorAll('.near-poi').forEach(el => el.style.display = visible ? '' : 'none');
    }
    checkbox.addEventListener('change', ()=> setVisibility(checkbox.checked));
    // start hidden
    setVisibility(false);
    // keep popups in sync when DOM changes
    const observer = new MutationObserver(()=> setVisibility(checkbox.checked));
    observer.observe(document.body, {childList:true, subtree:true});
})();
</script>
'''
    m.get_root().html.add_child(branca.element.Element(control_html))
    folium.LayerControl(collapsed=False).add_to(m)

    if output_path is None:
        output_path = base / 'data' / 'f2_interactive_map.html'
    else:
        output_path = Path(output_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(output_path))

    # Embed metadata about the generated map into the HTML so the frontend
    # can always read which state/year(s) the map contains.
    try:
        meta = {
            'state_code': state_code if state_code is not None else '',
            'year': int(year) if year is not None and str(year).strip() != '' else None,
            'years': [int(y) for y in years] if years else []
        }
        meta_script = '<script id="vs_tool_meta" type="application/json">' + json.dumps(meta, ensure_ascii=False) + '</script>'
        # Insert before closing </body> or </html>
        txt = output_path.read_text(encoding='utf-8')
        if '</body>' in txt:
            txt = txt.replace('</body>', meta_script + '\n</body>')
        elif '</html>' in txt:
            txt = txt.replace('</html>', meta_script + '\n</html>')
        else:
            txt = txt + '\n' + meta_script
        output_path.write_text(txt, encoding='utf-8')
    except Exception:
        # non-fatal: map still works without embedded meta
        pass

    if export_geojson:
        geojson_path = output_path.with_suffix('.geojson')
        features = []
        for _, row in df.iterrows():
            try:
                lat = float(row['lat'])
                lon = float(row['lon'])
            except Exception:
                continue
            props = {k: (v if pd.notna(v) else None) for k, v in row.items() if k not in ('lat', 'lon')}
            features.append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}, 'properties': props})
        geo = {'type': 'FeatureCollection', 'features': features}
        with open(geojson_path, 'w', encoding='utf-8') as fh:
            json.dump(geo, fh, ensure_ascii=False)

    # Redis caching removed — map HTML is written to disk only.

    print(f"[generate_map] DONE -> {output_path}")
    return str(output_path)