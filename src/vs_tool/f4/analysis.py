"""F4 - Statistical analysis helpers

Provides student-friendly functions to compute monthly/yearly counts, trendlines,
YoY changes and simple KPI including accidents_per_km using PostGIS or Overpass.

Outputs CSV/JSON to data/f4_results.

Usage (module): import and call functions or run via CLI `python -m vs_tool.f4.analysis`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha1
from pathlib import Path
import json
import os
from urllib.parse import urlencode
from typing import Optional, Tuple, Dict, Any, List

import numpy as np
import pandas as pd
import requests
import calendar
from shapely.geometry import shape, mapping
from shapely.ops import transform
from pyproj import Transformer
from sqlalchemy import create_engine, text

from vs_tool.config import get_settings


RESULT_DIR = Path(__file__).resolve().parents[3] / 'data' / 'f4_results'
RESULT_DIR.mkdir(parents=True, exist_ok=True)


def _get_engine():
    settings = get_settings()
    try:
        return create_engine(settings.sqlalchemy_url())
    except Exception:
        # fallback if settings don't provide helper
        return create_engine(settings.sqlalchemy_url())


def _bbox_from_plz(plz: str):
    """Resolve PLZ -> bbox (min_lat,min_lon,max_lat,max_lon) via Nominatim with simple cache."""
    cache_dir = RESULT_DIR.parent / 'cache'
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f'plz_{plz}.json'
    if cache_file.exists():
        try:
            j = json.loads(cache_file.read_text())
            bb = j.get('boundingbox')
            return (float(bb[0]), float(j.get('lon_min', bb[2])), float(bb[1]), float(j.get('lon_max', bb[3])))
        except Exception:
            pass
    url = "https://nominatim.openstreetmap.org/search"
    params = {"postalcode": plz, "countrycodes": "de", "format": "json", "limit": 1}
    try:
        r = requests.get(url, params=params, headers={"User-Agent": "vs_tool_f4/1.0"}, timeout=10)
        r.raise_for_status()
        data = r.json()
        if not data:
            return None
        item = data[0]
        bb = item.get("boundingbox")  # [south_lat, north_lat, west_lon, east_lon]
        bbox = (float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3]))
        cache_file.write_text(json.dumps({"boundingbox": bb, "display_name": item.get("display_name")}))
        return bbox
    except Exception:
        return None


def extract_monthly_counts(start_date: Optional[str] = None, end_date: Optional[str] = None,
                           bbox: Optional[Tuple[float, float, float, float]] = None,
                           admin_region: Optional[str] = None,
                           ags: Optional[str] = None) -> pd.DataFrame:
    """Query DB and return monthly aggregates.

    Returns DataFrame with columns: month (datetime), accidents, injured, killed, avg_severity
    """
    engine = _get_engine()
    where_clauses = []
    params = {}
    if start_date:
        where_clauses.append("make_date(ujahr, umonat, 1) >= :start_date")
        params['start_date'] = start_date
    if end_date:
        where_clauses.append("make_date(ujahr, umonat, 1) <= :end_date")
        params['end_date'] = end_date
    if admin_region:
        where_clauses.append("uland = :admin_region")
        params['admin_region'] = admin_region
    # AGS (8-stellig) filter if provided — matches DB column `ags`
    if ags:
        # try exact string match, and if the column contains only digits allow numeric match
        if isinstance(ags, str) and ags.isdigit():
            where_clauses.append("(ags = :ags OR (ags ~ '^[0-9]+$' AND ags::bigint = :ags_int))")
            params['ags'] = ags
            try:
                params['ags_int'] = int(ags)
            except Exception:
                params['ags_int'] = None
        else:
            where_clauses.append("ags = :ags")
            params['ags'] = ags
    if bbox:
        # bbox: min_lat,min_lon,max_lat,max_lon
        where_clauses.append("geom && ST_MakeEnvelope(:xmin, :ymin, :xmax, :ymax, 4326)")
        params.update({'xmin': bbox[1], 'ymin': bbox[0], 'xmax': bbox[3], 'ymax': bbox[2]})

    where_sql = ('WHERE ' + ' AND '.join(where_clauses)) if where_clauses else ''

    sql = f"""
    SELECT make_date(ujahr, umonat, 1) AS month,
           count(*) AS accidents,
           SUM(CASE WHEN ukategorie IN (2,3) THEN 1 ELSE 0 END) AS injured,
           SUM(CASE WHEN ukategorie = 1 THEN 1 ELSE 0 END) AS killed,
           AVG(NULLIF(ukategorie,0)::float) AS avg_severity
    FROM verkehr.accident_records
    {where_sql}
    GROUP BY month
    ORDER BY month
    """

    df = pd.read_sql_query(text(sql), con=engine, params=params)
    if 'month' in df.columns:
        df['month'] = pd.to_datetime(df['month'])
    return df


def extract_accidents(start_date: Optional[str] = None, end_date: Optional[str] = None,
                      bbox: Optional[Tuple[float, float, float, float]] = None,
                      admin_region: Optional[str] = None,
                      ags: Optional[str] = None) -> pd.DataFrame:
    """Return raw accident rows matching filters.

    Returns DataFrame with columns including: ujahr, umonat, uwochentag, ustunde, lat, lon, ukategorie
    """
    engine = _get_engine()
    where_clauses = []
    params = {}
    if start_date:
        where_clauses.append("make_date(ujahr, umonat, 1) >= :start_date")
        params['start_date'] = start_date
    if end_date:
        where_clauses.append("make_date(ujahr, umonat, 1) <= :end_date")
        params['end_date'] = end_date
    if admin_region:
        where_clauses.append("uland = :admin_region")
        params['admin_region'] = admin_region
    if ags:
        if isinstance(ags, str) and ags.isdigit():
            where_clauses.append("(ags = :ags OR (ags ~ '^[0-9]+$' AND ags::bigint = :ags_int))")
            params['ags'] = ags
            try:
                params['ags_int'] = int(ags)
            except Exception:
                params['ags_int'] = None
        else:
            where_clauses.append("ags = :ags")
            params['ags'] = ags
    if bbox:
        where_clauses.append("geom && ST_MakeEnvelope(:xmin, :ymin, :xmax, :ymax, 4326)")
        params.update({'xmin': bbox[1], 'ymin': bbox[0], 'xmax': bbox[3], 'ymax': bbox[2]})

    where_sql = ('WHERE ' + ' AND '.join(where_clauses)) if where_clauses else ''

    sql = f"""
    SELECT ujahr, umonat, uwochentag, ustunde, ukategorie,
           ST_Y(ST_Transform(geom,4326)) AS lat,
           ST_X(ST_Transform(geom,4326)) AS lon
    FROM verkehr.accident_records
    {where_sql}
    AND geom IS NOT NULL
    ORDER BY ujahr, umonat
    """

    try:
        df = pd.read_sql_query(text(sql), con=engine, params=params)
    except Exception:
        # fallback: return empty DataFrame with expected columns
        df = pd.DataFrame(columns=['ujahr', 'umonat', 'uwochentag', 'ustunde', 'ukategorie', 'lat', 'lon'])
    return df


def compute_trendlines(df: pd.DataFrame, value_col: str = 'accidents') -> Dict[str, Any]:
    """Compute linear and exponential trend fits. Returns coefficients and a DataFrame with preds.
    Linear: slope, intercept. Exponential: slope_log, intercept_log (on log-scale) when applicable.
    """
    res = {}
    if df.empty:
        return res
    df = df.copy().reset_index(drop=True)
    df = df.sort_values('month')
    # time index as integer sequence
    t = np.arange(len(df))
    y = df[value_col].fillna(0).astype(float).values
    # linear fit
    try:
        lin_coef = np.polyfit(t, y, 1)
        slope, intercept = float(lin_coef[0]), float(lin_coef[1])
        df['linear_pred'] = intercept + slope * t
        res['linear'] = {'slope': slope, 'intercept': intercept}
    except Exception:
        res['linear'] = None
    # exponential fit on positive values
    try:
        positive_mask = y > 0
        if positive_mask.sum() >= 3:
            t_pos = t[positive_mask]
            y_pos = y[positive_mask]
            logy = np.log(y_pos)
            exp_coef = np.polyfit(t_pos, logy, 1)
            slope_log, intercept_log = float(exp_coef[0]), float(exp_coef[1])
            exp_pred = np.exp(intercept_log + slope_log * t)
            df['exp_pred'] = exp_pred
            res['exp'] = {'slope_log': slope_log, 'intercept_log': intercept_log}
        else:
            res['exp'] = None
    except Exception:
        res['exp'] = None

    # attach df as records
    res['df'] = df
    return res


def compute_yoy_and_change_rates(df: pd.DataFrame) -> pd.DataFrame:
    """Compute YoY absolute and percent change on monthly series.
    Expects df with 'month' datetime index or column and 'accidents' column.
    """
    df = df.copy()
    df = df.sort_values('month')
    df['accidents_prev_year'] = df['accidents'].shift(12)
    df['yoy_abs'] = df['accidents'] - df['accidents_prev_year']
    df['yoy_pct'] = df['yoy_abs'] / df['accidents_prev_year'].replace({0: np.nan}) * 100
    return df


def compute_accidents_per_km(total_accidents: int, bbox: Optional[Tuple[float, float, float, float]] = None) -> Optional[float]:
    """Compute accidents per km of road in bbox. Try DB first (table `osm_roads`), else Overpass.
    bbox: (min_lat, min_lon, max_lat, max_lon)
    """
    engine = _get_engine()
    road_km = None
    try:
        # try DB table
        sql = text("SELECT SUM(ST_Length(ST_Transform(geom,3857)))/1000.0 AS road_km FROM osm_roads WHERE geom && ST_MakeEnvelope(:xmin, :ymin, :xmax, :ymax, 4326)")
        if not bbox:
            return None
        params = {'xmin': bbox[1], 'ymin': bbox[0], 'xmax': bbox[3], 'ymax': bbox[2]}
        with engine.connect() as conn:
            r = conn.execute(sql, params).fetchone()
            if r and r[0] is not None:
                road_km = float(r[0])
    except Exception:
        road_km = None

    if road_km is None:
        # fallback: call Overpass and compute sum of way lengths
        if not bbox:
            return None
        # cache file
        bbox_str = f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}"
        h = sha1(bbox_str.encode('utf-8')).hexdigest()[:8]
        cache = Path(__file__).resolve().parents[3] / 'data' / f'osm_roads_bbox_{h}.geojson'
        if cache.exists():
            gj = json.load(open(cache, 'r', encoding='utf-8'))
        else:
            q = f"[out:json][timeout:60];(way[highway]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}););out geom;"
            try:
                r = requests.post('https://overpass-api.de/api/interpreter', data={'data': q}, timeout=90)
                r.raise_for_status()
                data = r.json()
                features = []
                for el in data.get('elements', []):
                    if el.get('type') != 'way':
                        continue
                    coords = []
                    for nd in el.get('geometry', []):
                        coords.append([nd['lon'], nd['lat']])
                    features.append({'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': coords}, 'properties': el.get('tags', {})})
                gj = {'type': 'FeatureCollection', 'features': features}
                cache.parent.mkdir(parents=True, exist_ok=True)
                json.dump(gj, open(cache, 'w', encoding='utf-8'), ensure_ascii=False)
            except Exception:
                return None
        # compute lengths in meters using pyproj transformer to 3857
        transformer = Transformer.from_crs('epsg:4326', 'epsg:3857', always_xy=True)
        total_m = 0.0
        for feat in gj.get('features', []):
            geom = shape(feat['geometry'])
            proj = transform(lambda x, y: transformer.transform(x, y), geom)
            total_m += proj.length
        road_km = total_m / 1000.0 if total_m else None

    if road_km and road_km > 0:
        return total_accidents / road_km
    return None


def compute_dashboard_kpis(monthly_df: pd.DataFrame, bbox: Optional[Tuple[float, float, float, float]] = None) -> Dict[str, Any]:
    """Compute dashboard KPIs and return dict.
    """
    total_accidents = int(monthly_df['accidents'].sum()) if not monthly_df.empty else 0
    injured_total = int(monthly_df['injured'].sum()) if 'injured' in monthly_df.columns else 0
    killed_total = int(monthly_df['killed'].sum()) if 'killed' in monthly_df.columns else 0
    avg_severity = float(monthly_df['avg_severity'].mean()) if 'avg_severity' in monthly_df.columns and not monthly_df.empty else None
    accidents_per_km = compute_accidents_per_km(total_accidents, bbox=bbox)
    kpis = {
        'accidents_total': total_accidents,
        'injured_total': injured_total,
        'killed_total': killed_total,
        'avg_severity': avg_severity,
        'accidents_per_km': accidents_per_km,
        'generation_timestamp': datetime.utcnow().isoformat() + 'Z'
    }

    # If caller wants weather KPIs they can compute them separately using
    # computeWeatherAverages() on the raw accidents DataFrame.
    return kpis


def fetchWeatherForAccident(accident: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch monthly weather from Open-Meteo for given accident record.

    Expects `accident` to provide 'lat', 'lon', 'ujahr', 'umonat'. Returns dict with keys:
    temperature, precipitation, wind_speed (values are float or None when missing).
    """
    try:
        lat = float(accident.get('lat'))
        lon = float(accident.get('lon'))
        year = int(accident.get('ujahr'))
        month = int(accident.get('umonat'))
    except Exception:
        return {'temperature': None, 'precipitation': None, 'wind_speed': None}

    # Prepare monthly date range (month only)
    try:
        start_date = f"{year}-{month:02d}-01"
        last_day = calendar.monthrange(year, month)[1]
        end_date = f"{year}-{month:02d}-{last_day:02d}"
    except Exception:
        return {'temperature': None, 'precipitation': None, 'wind_speed': None}

    url = "https://archive-api.open-meteo.com/v1/archive"
    def _cache_key_for_params(u: str, p: Dict[str, Any]) -> str:
        # deterministic key from url + sorted params
        key_src = u + '|' + json.dumps({k: p[k] for k in sorted(p.keys())}, ensure_ascii=False, default=str)
        return sha1(key_src.encode('utf-8')).hexdigest()

    def _request_with_cache(u: str, p: Dict[str, Any], timeout: int = 20) -> Optional[Dict[str, Any]]:
        cache_dir = RESULT_DIR.parent / 'cache' / 'open_meteo'
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = _cache_key_for_params(u, p)
        cache_file = cache_dir / f"{key}.json"
        if cache_file.exists():
            try:
                return json.loads(cache_file.read_text(encoding='utf-8'))
            except Exception:
                # fall through and re-request
                pass
        try:
            rr = requests.get(u, params=p, timeout=timeout)
            rr.raise_for_status()
            jj = rr.json()
            try:
                cache_file.write_text(json.dumps(jj, ensure_ascii=False), encoding='utf-8')
            except Exception:
                pass
            return jj
        except Exception:
            return None

    def _fetch_monthly_var(var_name: str) -> Optional[float]:
        p = {
            'latitude': lat,
            'longitude': lon,
            'start_date': start_date,
            'end_date': end_date,
            'monthly': var_name,
            'timezone': 'UTC'
        }
        jj = _request_with_cache(url, p, timeout=20)
        if not jj:
            return None
        monthly = jj.get('monthly') or {}
        times = monthly.get('time') or []
        idx = None
        for i, t in enumerate(times):
            if isinstance(t, str) and t.startswith(f"{year}-{month:02d}"):
                idx = i
                break
        if idx is None:
            return None
        arr = monthly.get(var_name) or []
        try:
            v = arr[idx]
            return float(v) if v is not None else None
        except Exception:
            return None

    # Fetch temperature first (this variable was observed to work reliably).
    temperature = _fetch_monthly_var('temperature_2m_mean')

    # Try precipitation and wind separately — some variable names or combined requests
    # were rejected by the archive API in earlier tests, so attempt individually.
    precipitation = _fetch_monthly_var('precipitation_sum')
    wind_speed = _fetch_monthly_var('windspeed_10m_mean')

    # If any monthly aggregates are missing, try an hourly fallback and aggregate
    if temperature is None or precipitation is None or wind_speed is None:
        try:
            hourly_vars = ['temperature_2m', 'precipitation', 'windspeed_10m']
            ph = {
                'latitude': lat,
                'longitude': lon,
                'start_date': start_date,
                'end_date': end_date,
                'hourly': ','.join(hourly_vars),
                'timezone': 'UTC'
            }
            rh = requests.get(url, params=ph, timeout=30)
            rh.raise_for_status()
            jh = rh.json()
            hourly = jh.get('hourly') or {}

            def mean_of_list(arr):
                try:
                    vals = [float(x) for x in arr if x is not None]
                    return float(np.mean(vals)) if vals else None
                except Exception:
                    return None

            def sum_of_list(arr):
                try:
                    vals = [float(x) for x in arr if x is not None]
                    return float(np.sum(vals)) if vals else None
                except Exception:
                    return None

            if temperature is None and 'temperature_2m' in hourly:
                temperature = mean_of_list(hourly.get('temperature_2m') or [])
            if precipitation is None and 'precipitation' in hourly:
                precipitation = sum_of_list(hourly.get('precipitation') or [])
            if wind_speed is None and 'windspeed_10m' in hourly:
                wind_speed = mean_of_list(hourly.get('windspeed_10m') or [])
        except Exception:
            # ignore and return whatever we have
            pass

    return {'temperature': temperature, 'precipitation': precipitation, 'wind_speed': wind_speed}


def add_weather_to_accidents(df: pd.DataFrame) -> pd.DataFrame:
    """Add weather columns to accidents DataFrame in-place (returns a copy).

    New columns: weather_temperature, weather_precipitation, weather_wind_speed
    Values are float or NaN when missing. Network calls are made per accident.
    """
    if df is None or df.empty:
        return df.copy() if df is not None else pd.DataFrame()
    out = df.copy()
    temps = []
    precs = []
    winds = []
    for _, row in out.iterrows():
        try:
            acc = row.to_dict()
            w = fetchWeatherForAccident(acc)
            temps.append(w.get('temperature'))
            precs.append(w.get('precipitation'))
            winds.append(w.get('wind_speed'))
        except Exception:
            temps.append(None); precs.append(None); winds.append(None)
    out['weather_temperature'] = pd.Series(temps, dtype='float')
    out['weather_precipitation'] = pd.Series(precs, dtype='float')
    out['weather_wind_speed'] = pd.Series(winds, dtype='float')
    return out


def computeWeatherAverages(accidents_df: pd.DataFrame) -> Dict[str, Optional[float]]:
    """Compute averages for temperature, precipitation and wind_speed ignoring nulls.

    Returns dict with keys: avg_temperature, avg_precipitation, avg_wind_speed (floats or None)
    """
    if accidents_df is None or accidents_df.empty:
        return {'avg_temperature': None, 'avg_precipitation': None, 'avg_wind_speed': None}
    res = {}
    for col, key in (('weather_temperature', 'avg_temperature'),
                     ('weather_precipitation', 'avg_precipitation'),
                     ('weather_wind_speed', 'avg_wind_speed')):
        if col in accidents_df.columns:
            vals = accidents_df[col].dropna()
            res[key] = float(vals.mean()) if not vals.empty else None
        else:
            res[key] = None
    return res


def save_outputs(monthly_df: pd.DataFrame, kpis_by_year: pd.DataFrame, dashboard_kpis: Dict[str, Any]):
    monthly_path = RESULT_DIR / 'f4_monthly_counts.csv'
    yearly_path = RESULT_DIR / 'f4_kpis_by_year.csv'
    dash_path = RESULT_DIR / 'f4_dashboard_kpis.json'
    monthly_df.to_csv(monthly_path, index=False)
    kpis_by_year.to_csv(yearly_path, index=False)
    # write dashboard JSON
    json.dump({'meta': {'generated': datetime.utcnow().isoformat()}, 'kpis': dashboard_kpis}, open(dash_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

    paths = {'monthly': str(monthly_path), 'yearly': str(yearly_path), 'dashboard': str(dash_path)}

    # If weather KPIs are present in dashboard_kpis, also write a small CSV summarising them
    weather_keys = ('weather_avg_temperature_c', 'weather_avg_precip_mm', 'weather_avg_windspeed_ms')
    has_weather = any(k in dashboard_kpis for k in weather_keys)
    if has_weather:
        weather_path = RESULT_DIR / 'f4_weather_kpis.csv'
        try:
            # write simple two-column CSV: key,value
            with open(weather_path, 'w', encoding='utf-8') as fh:
                fh.write('key,value\n')
                for k in weather_keys:
                    v = dashboard_kpis.get(k)
                    # normalize None/NaN
                    try:
                        if isinstance(v, float) and not np.isfinite(v):
                            v = ''
                    except Exception:
                        pass
                    fh.write(f"{k},{'' if v is None else v}\n")
            paths['weather'] = str(weather_path)
        except Exception:
            # ignore write failures
            pass

    return paths


def compute_yoy_yearly(monthly_df: pd.DataFrame) -> pd.DataFrame:
    df = monthly_df.copy()
    df['year'] = df['month'].dt.year
    agg = df.groupby('year').agg({'accidents': 'sum', 'injured': 'sum', 'killed': 'sum', 'avg_severity': 'mean'}).reset_index()
    agg['prev_year_accidents'] = agg['accidents'].shift(1)
    agg['yoy_abs'] = agg['accidents'] - agg['prev_year_accidents']
    agg['yoy_pct'] = agg['yoy_abs'] / agg['prev_year_accidents'].replace({0: np.nan}) * 100
    return agg


def _normalize_date_input(s: Optional[str]) -> Optional[str]:
    """Normalize input date strings. Accepts YYYY, YYYY-MM or YYYY-MM-DD.
    Returns ISO date string YYYY-MM-DD using first-of-month when month provided or Jan 1 when only year.
    """
    if not s:
        return None
    s = s.strip()
    # Year only
    if len(s) == 4 and s.isdigit():
        return f"{s}-01-01"
    # Year-month
    if len(s) == 7 and s[4] == '-':
        try:
            yyyy, mm = s.split('-')
            int(yyyy); int(mm)
            return f"{yyyy}-{mm}-01"
        except Exception:
            return None
    # assume full date
    return s


def main(start: Optional[str] = None, end: Optional[str] = None, bbox: Optional[str] = None, admin_region: Optional[str] = None, ags: Optional[str] = None, plz: Optional[str] = None):
    """CLI entry point. bbox as 'min_lat,min_lon,max_lat,max_lon'"""
    # normalize bbox if string provided
    bbox_tuple = None
    if isinstance(bbox, str) and bbox.strip():
        parts = [p.strip() for p in bbox.split(',') if p.strip()]
        if len(parts) == 4:
            try:
                bbox_tuple = tuple(float(x) for x in parts)
            except ValueError:
                bbox_tuple = None

    # Normalize start/end to first-of-month when appropriate
    start = _normalize_date_input(start)
    end = _normalize_date_input(end)

    # AGS is a separate filter (matches DB column `ags`). Do not map it to `uland`.

    # if no bbox yet but PLZ given, try to resolve
    if bbox_tuple is None and plz:
        resolved = _bbox_from_plz(plz)
        if resolved:
            bbox_tuple = resolved
    # call extractor with resolved params (pass ags separately)
    df = extract_monthly_counts(start_date=start, end_date=end, bbox=bbox_tuple, admin_region=admin_region, ags=ags)

    # If no records found, print a diagnostic to help the user
    if df.empty:
        print(f"F4: no records found for filters -> start={start}, end={end}, admin_region={admin_region}, ags={ags}, plz={plz}, bbox={bbox_tuple}")
    monthly = compute_yoy_and_change_rates(df)
    trend = compute_trendlines(monthly, value_col='accidents')
    yearly = compute_yoy_yearly(monthly)
    kpis = compute_dashboard_kpis(monthly, bbox=bbox_tuple)
    paths = save_outputs(monthly, yearly, kpis)
    print('F4 outputs written:', paths)


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description='Run F4 statistical analyses')
    p.add_argument('--start', type=str, default=None)
    p.add_argument('--end', type=str, default=None)
    p.add_argument('--bbox', type=str, default=None)
    p.add_argument('--admin_region', type=str, default=None)
    p.add_argument('--ags', type=str, default=None)
    p.add_argument('--plz', type=str, default=None)
    args = p.parse_args()
    main(start=args.start, end=args.end, bbox=args.bbox, admin_region=args.admin_region, ags=args.ags, plz=args.plz)
