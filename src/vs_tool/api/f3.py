from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional, List, Tuple, Union

from vs_tool.f3.core import FilterParams, execute_filters, count_filters
from typing import Dict

router = APIRouter()


class SpatialQuery(BaseModel):
    # bbox: min_lat, min_lon, max_lat, max_lon
    bbox: Optional[Tuple[float, float, float, float]] = None
    # circle: center [lat, lon], radius meters
    radius_center: Optional[Tuple[float, float]] = None
    radius_m: Optional[int] = None
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    israd: Optional[bool] = None
    isped: Optional[bool] = None
    uland: Optional[Union[str, List[str]]] = None
    severities: Optional[List[str]] = None
    participants: Optional[List[str]] = None
    weekdays: Optional[List[int]] = None
    hour_range: Optional[List[int]] = None
    # postal code (PLZ) string, e.g. '35510'
    postal_code: Optional[str] = None
    # street/way search
    street_name: Optional[str] = None
    highway: Optional[str] = None
    way_buffer_m: Optional[int] = 50


@router.post('/query')
def query_filters(params: FilterParams, limit: int = 1000):
    """Run filters and return basic summary and up to `limit` features as GeoJSON-like dict."""
    # compute total matching rows (ignoring the limit) and fetch up to `limit` rows
    total = count_filters(params)
    results = execute_filters(params, limit=limit)
    # compute participants summary for each result
    def _participants(r: Dict) -> str:
        parts = []
        mapping = [
            ('istpkw', 'PKW'),
            ('istrad', 'Radfahrer'),
            ('istfuss', 'Fußgänger'),
            ('istkrad', 'Krad'),
            ('istgkfz', 'Gkfz'),
            ('istsonstige', 'Sonstige'),
        ]
        for key, label in mapping:
            val = r.get(key)
            if val is None:
                continue
            if isinstance(val, bool):
                if val:
                    parts.append(label)
                continue
            try:
                if float(val) > 0:
                    parts.append(label)
            except Exception:
                if str(val).lower() in ('1', 'true', 'x', 'yes'):
                    parts.append(label)
        return ', '.join(parts) if parts else 'keine Angabe'

    for r in results:
        r['participants'] = _participants(r)
    return {
        'count': int(total),
        'features': results,
        'limit': int(limit) if limit is not None else None,
        'truncated': int(total) > len(results)
    }


@router.post('/query_spatial')
def query_spatial(q: SpatialQuery):
    """Accept spatial query (bbox or circle) and return GeoJSON FeatureCollection of matches."""
    params = FilterParams(
        start_year=q.start_year,
        end_year=q.end_year,
        severities=q.severities,
        israd=q.israd,
        isped=q.isped,
    )
    if q.bbox:
        params.bbox = q.bbox
    if q.uland:
        # accept single code or list of codes
        params.uland = q.uland if isinstance(q.uland, (list, tuple)) else [q.uland]
    if q.participants:
        params.participants = q.participants
    if q.weekdays:
        params.weekdays = q.weekdays
    if q.hour_range:
        params.hour_range = q.hour_range
    if q.radius_center and q.radius_m:
        params.radius_center = q.radius_center
        params.radius_m = q.radius_m

    if q.postal_code:
        params.postal_code = q.postal_code

    # if street_name provided, fetch matching ways from Overpass and use ST_DWithin
    if q.street_name:
        try:
            from vs_tool.f3.core import fetch_ways_overpass
            wkt = fetch_ways_overpass(name=q.street_name, highway=q.highway, bbox=q.bbox)
            if wkt:
                params.way_wkt = wkt
                params.way_radius_m = q.way_buffer_m or 50
        except Exception as e:
            return {"error": f"Failed to fetch ways: {e}"}

    features = execute_filters(params, limit=None)
    # convert to FeatureCollection
    geo = {'type': 'FeatureCollection', 'features': []}
    for r in features:
        # compute participants summary
        parts = []
        for key, label in [('istpkw','PKW'),('istrad','Radfahrer'),('istfuss','Fußgänger'),('istkrad','Krad'),('istgkfz','Gkfz'),('istsonstige','Sonstige')]:
            val = r.get(key)
            if val is None:
                continue
            if isinstance(val, bool):
                if val:
                    parts.append(label)
                continue
            try:
                if float(val) > 0:
                    parts.append(label)
                    continue
            except Exception:
                pass
            if str(val).lower() in ('1','true','x','yes'):
                parts.append(label)

        props = {k: v for k, v in r.items() if k not in ('lat','lon')}
        props['participants'] = ', '.join(parts) if parts else 'keine Angabe'
        geo['features'].append({
            'type': 'Feature',
            'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
            'properties': props
        })
    return geo
