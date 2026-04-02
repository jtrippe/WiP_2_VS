from __future__ import annotations

from typing import Optional, List, Tuple, Any, Union
from pydantic import BaseModel, Field
from pathlib import Path
import json
import requests

from sqlalchemy import select, and_, or_, text, func
from sqlalchemy.orm import sessionmaker

from vs_tool.config import get_settings
from vs_tool.db.models import AccidentRecord


class FilterParams(BaseModel):
    # time
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    months: Optional[List[int]] = None
    weekdays: Optional[List[int]] = None
    hour_range: Optional[Tuple[int, int]] = None  # inclusive (start_hour, end_hour)

    # spatial
    bbox: Optional[Tuple[float, float, float, float]] = None  # (min_lat, min_lon, max_lat, max_lon)
    radius_center: Optional[Tuple[float, float]] = None  # (lat, lon)
    radius_m: Optional[int] = None
    uland: Optional[Union[str, List[str]]] = None
    ags: Optional[str] = None

    # crash attributes
    severities: Optional[List[str]] = None  # "fatal", "serious", "light"
    ukategorie: Optional[List[int]] = None
    utyp1: Optional[List[int]] = None
    uart: Optional[List[int]] = None
    light_conditions: Optional[List[int]] = None
    road_conditions: Optional[List[int]] = None

    # vulnerable participants
    israd: Optional[bool] = None
    isped: Optional[bool] = None
    participants: Optional[List[str]] = None  # list of participant flag names, e.g. ['istrad','istfuss']
    # way geometry (MULTILINESTRING WKT) and buffer radius (meters)
    way_wkt: Optional[str] = None
    way_radius_m: Optional[int] = None
    # postal code (PLZ) filter: string like '35510' or '10115'
    postal_code: Optional[str] = None


def _get_session():
    settings = get_settings()
    engine = settings.get_engine() if hasattr(settings, 'get_engine') else None
    if engine is None:
        from sqlalchemy import create_engine
        engine = create_engine(settings.sqlalchemy_url())
    SessionLocal = sessionmaker(bind=engine)
    return SessionLocal()


def fetch_pois_overpass(bbox: Tuple[float, float, float, float], tags=('school', 'kindergarten')) -> List[Tuple[float, float, str, str]]:
    """Fetch POI points from Overpass within bbox. Returns list of (lat, lon, amenity, name)."""
    south, west, north, east = bbox
    tag_regex = '|'.join(tags)
    query = f"""
    [out:json][timeout:60];
    (
      node["amenity"~"^({tag_regex})$"]({south},{west},{north},{east});
      way["amenity"~"^({tag_regex})$"]({south},{west},{north},{east});
      relation["amenity"~"^({tag_regex})$"]({south},{west},{north},{east});
    );
    out center;
    """
    endpoints = [
        'https://overpass-api.de/api/interpreter',
        'https://overpass.openstreetmap.fr/api/interpreter',
    ]
    headers = {'User-Agent': 'vs_tool/1.0 (+https://github.com)'}
    last_exc = None
    for ep in endpoints:
        try:
            r = requests.post(ep, data={'data': query}, headers=headers, timeout=60)
            r.raise_for_status()
            data = r.json()
            features = []
            for el in data.get('elements', []):
                if 'center' in el:
                    lat = float(el['center']['lat'])
                    lon = float(el['center']['lon'])
                else:
                    lat = float(el.get('lat', 0))
                    lon = float(el.get('lon', 0))
                amen = el.get('tags', {}).get('amenity', '')
                name = el.get('tags', {}).get('name', '')
                features.append((lat, lon, amen, name))
            return features
        except Exception as e:
            last_exc = e
            continue
    raise RuntimeError(f"All Overpass endpoints failed: {last_exc}")


def fetch_ways_overpass(name: Optional[str] = None, highway: Optional[str] = None, bbox: Optional[Tuple[float, float, float, float]] = None, timeout: int = 60) -> Optional[str]:
    """Fetch ways from Overpass matching a street name and/or highway class.

    Returns a MULTILINESTRING WKT or None.
    """
    if not name and not highway:
        return None
    name_filter = f'["name"~"{name}",i]' if name else ''
    hw_filter = f'["highway"="{highway}"]' if highway else ''
    bbox_part = ''
    if bbox:
        south, west, north, east = bbox
        bbox_part = f"({south},{west},{north},{east})"

    query = f"""
    [out:json][timeout:{timeout}];
    (
      way{name_filter}{hw_filter}{bbox_part};
    );
    out geom;
    """

    endpoints = [
        'https://overpass-api.de/api/interpreter',
        'https://overpass.openstreetmap.fr/api/interpreter',
    ]
    headers = {'User-Agent': 'vs_tool/1.0 (+https://github.com)'}
    last_exc = None
    for ep in endpoints:
        try:
            r = requests.post(ep, data={'data': query}, headers=headers, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            ways = []
            for el in data.get('elements', []):
                if el.get('type') != 'way':
                    continue
                geom = el.get('geometry') or el.get('nodes')
                if not geom:
                    continue
                coords = []
                for pt in geom:
                    lat = float(pt.get('lat'))
                    lon = float(pt.get('lon'))
                    coords.append(f"{lon} {lat}")
                if coords:
                    ways.append(f"({', '.join(coords)})")
            if not ways:
                return None
            if len(ways) == 1:
                wkt = f"LINESTRING{ways[0]}"
            else:
                wkt = f"MULTILINESTRING({', '.join(ways)})"
            return wkt
        except Exception as e:
            last_exc = e
            continue
    raise RuntimeError(f"All Overpass endpoints failed: {last_exc}")


# simple in-memory cache for PLZ lookups
_plz_cache: dict = {}


def get_postcode_geojson(plz: str, country: str = 'Germany') -> Optional[dict]:
    """Resolve a postal code (PLZ) to a GeoJSON geometry using Nominatim.

    Returns a GeoJSON geometry dict (Polygon or MultiPolygon) or None if not found.
    Results are cached in-memory for the process lifetime.
    """
    key = f"{plz}|{country}"
    if key in _plz_cache:
        return _plz_cache[key]

    endpoints = [
        'https://nominatim.openstreetmap.org/search',
        'https://nominatim.openstreetmap.org/search'
    ]
    headers = {'User-Agent': 'vs_tool/1.0 (+https://github.com)'}
    params = {
        'q': f'{plz}, {country}',
        'format': 'json',
        'polygon_geojson': 1,
        'limit': 1,
        'addressdetails': 1,
    }
    last_exc = None
    for ep in endpoints:
        try:
            r = requests.get(ep, params=params, headers=headers, timeout=15)
            r.raise_for_status()
            data = r.json()
            if not data:
                continue
            d = data[0]
            # prefer explicit geojson polygon
            if 'geojson' in d and d['geojson']:
                geom = d['geojson']
                _plz_cache[key] = geom
                return geom
            # fallback to boundingbox
            if 'boundingbox' in d:
                try:
                    south = float(d['boundingbox'][0])
                    north = float(d['boundingbox'][1])
                    west = float(d['boundingbox'][2])
                    east = float(d['boundingbox'][3])
                    coords = [[
                        [west, south],
                        [east, south],
                        [east, north],
                        [west, north],
                        [west, south]
                    ]]
                    geom = {'type': 'Polygon', 'coordinates': coords}
                    _plz_cache[key] = geom
                    return geom
                except Exception:
                    pass
            # nothing usable
            break
        except Exception as e:
            last_exc = e
            continue
    return None


def build_query(params: FilterParams):
    stmt = select(AccidentRecord)
    conds = []

    if params.start_year is not None:
        conds.append(AccidentRecord.ujahr >= params.start_year)
    if params.end_year is not None:
        conds.append(AccidentRecord.ujahr <= params.end_year)
    if params.months:
        conds.append(AccidentRecord.umonat.in_(params.months))
    if params.weekdays:
        conds.append(AccidentRecord.uwochentag.in_(params.weekdays))
    if params.hour_range:
        start_h, end_h = params.hour_range
        conds.append(AccidentRecord.ustunde >= start_h)
        conds.append(AccidentRecord.ustunde <= end_h)

    if params.ags:
        conds.append(AccidentRecord.ags == str(params.ags))
    if params.uland:
        # allow single ULAND code or list of codes
        if isinstance(params.uland, (list, tuple)):
            codes = [str(u).zfill(2) for u in params.uland]
            conds.append(AccidentRecord.uland.in_(codes))
        else:
            conds.append(AccidentRecord.uland == str(params.uland).zfill(2))

    if params.severities:
        conds.append(AccidentRecord.severity.in_(params.severities))
    if params.ukategorie:
        conds.append(AccidentRecord.ukategorie.in_(params.ukategorie))
    if params.utyp1:
        conds.append(AccidentRecord.utyp1.in_(params.utyp1))
    if params.uart:
        conds.append(AccidentRecord.uart.in_(params.uart))
    if params.light_conditions:
        conds.append(AccidentRecord.ulichtverh.in_(params.light_conditions))
    if params.road_conditions:
        conds.append(AccidentRecord.ustrzustand.in_(params.road_conditions))

    if params.israd is True:
        conds.append(AccidentRecord.istrad == True)
    if params.isped is True:
        conds.append(AccidentRecord.istfuss == True)
    # generic participant flags
    if params.participants:
        for p in params.participants:
            # only allow known fields to avoid SQL injection via attribute names
            if p in ('istpkw','istrad','istfuss','istkrad','istgkfz','istsonstige'):
                conds.append(getattr(AccidentRecord, p) == True)

    # apply bbox spatial filter using ST_MakeEnvelope
    if params.bbox:
        min_lat, min_lon, max_lat, max_lon = params.bbox
        # ST_MakeEnvelope expects (xmin,ymin,xmax,ymax) = (min_lon,min_lat,max_lon,max_lat)
        envelope = text("ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)")
        conds.append(text("ST_Within(verkehr.accident_records.geom, ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326))").bindparams(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat))

    # postal code (PLZ) spatial filter using OSM/Nominatim polygon (if available)
    if params.postal_code:
        try:
            plz_geom = get_postcode_geojson(str(params.postal_code))
            if plz_geom:
                # pass the geojson geometry as a JSON string to PostGIS
                conds.append(text("ST_Intersects(verkehr.accident_records.geom, ST_SetSRID(ST_GeomFromGeoJSON(:plz_geojson),4326))").bindparams(plz_geojson=json.dumps(plz_geom)))
        except Exception:
            # on lookup failure, ignore PLZ filter (fail safe)
            pass

    # radius search uses ST_DWithin on geography for meters
    if params.radius_center and params.radius_m:
        lat, lon = params.radius_center
        conds.append(text("ST_DWithin(verkehr.accident_records.geom::geography, ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography, :radius)").bindparams(lon=lon, lat=lat, radius=int(params.radius_m)))

    # way-based filtering: distance to a MULTILINESTRING WKT
    if params.way_wkt and params.way_radius_m:
        conds.append(text("ST_DWithin(verkehr.accident_records.geom::geography, ST_GeomFromText(:wkt,4326)::geography, :radius)").bindparams(wkt=params.way_wkt, radius=int(params.way_radius_m)))

    if conds:
        stmt = stmt.where(and_(*conds))
    return stmt


def execute_filters(params: FilterParams, limit: Optional[int] = 10000, output_geojson: Optional[str] = None) -> List[dict]:
    session = _get_session()
    try:
        stmt = build_query(params)
        if limit:
            stmt = stmt.limit(limit)
        rows = session.execute(stmt).scalars().all()
        results = []
        for r in rows:
            results.append({
                'accident_id': r.accident_id,
                'lat': float(r.ygcswgs84),
                'lon': float(r.xgcswgs84),
                'ujahr': int(r.ujahr),
                'umonat': int(r.umonat),
                'uwochentag': int(r.uwochentag),
                'uwochentag_text': r.uwochentag_text,
                'ustunde': int(r.ustunde),
                'ukategorie': int(r.ukategorie) if r.ukategorie is not None else None,
                'uland': r.uland,
                'uland_text': r.uland_text,
                'severity': r.severity,
                'utyp1_text': r.utyp1_text,
                'uart_text': r.uart_text,
                'road_text': r.road_text,
                'light_text': r.light_text,
                'istpkw': bool(r.istpkw) if r.istpkw is not None else None,
                'istrad': bool(r.istrad) if r.istrad is not None else None,
                'istfuss': bool(r.istfuss) if r.istfuss is not None else None,
                'istkrad': bool(r.istkrad) if r.istkrad is not None else None,
                'istgkfz': bool(r.istgkfz) if r.istgkfz is not None else None,
                'istsonstige': bool(r.istsonstige) if r.istsonstige is not None else None,
                'ags': r.ags,
                'ugemeinde_text': r.ugemeinde_text,
            })

        if output_geojson:
            features = []
            for r in results:
                features.append({
                    'type': 'Feature',
                    'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
                    'properties': {k: v for k, v in r.items() if k not in ('lat', 'lon')}
                })
            geo = {'type': 'FeatureCollection', 'features': features}
            Path(output_geojson).parent.mkdir(parents=True, exist_ok=True)
            with open(output_geojson, 'w', encoding='utf-8') as fh:
                json.dump(geo, fh, ensure_ascii=False, indent=2)

        return results
    finally:
        session.close()


def count_filters(params: FilterParams) -> int:
    session = _get_session()
    try:
        stmt = build_query(params)
        # convert to subquery and count
        sub = stmt.subquery()
        cnt_stmt = select(func.count()).select_from(sub)
        res = session.execute(cnt_stmt).scalar_one()
        return int(res)
    finally:
        session.close()
