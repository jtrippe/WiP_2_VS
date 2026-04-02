from __future__ import annotations

import uuid
import threading
import shutil
from pathlib import Path
from typing import Dict, Any

from fastapi import FastAPI, Request, UploadFile, File, Form, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from vs_tool.config import get_settings
from vs_tool.etl.f1_import import run_f1_import
from vs_tool.api.f3 import router as f3_router
from vs_tool.db import mappings as db_mappings
from hashlib import sha1
import json
import traceback
from vs_tool.maps import map_generator
from vs_tool.f4 import analysis as f4_analysis

# Basisverzeichnis des Projekts
BASE = Path(__file__).resolve().parents[3]

# FastAPI-App
app = FastAPI(title="Verkehrssicherheitstool - Webapp")

# Settings & DB-Engine für F3
settings = get_settings()
engine = create_engine(settings.sqlalchemy_url(), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

# Dependency für DB-Session
def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# mount the project data folder so we can embed generated map HTML
data_dir = BASE / "data"
if data_dir.exists():
    app.mount("/data", StaticFiles(directory=str(data_dir)), name="data")

# static assets for the webapp
static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))

# in-memory task store (simple demo)
TASKS: Dict[str, Dict[str, Any]] = {}

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/upload", response_class=HTMLResponse)
async def upload_page(request: Request):
    return templates.TemplateResponse("upload.html", {"request": request})

@app.get("/map", response_class=HTMLResponse)
async def map_page(request: Request):
    # default map file name (if present in data)
    orig = "data/f2interactive__gen_06d175b8db.html"
    # serve a patched copy that injects client-side shim if available
    map_file = f"/data_patch/f2interactive__gen_06d175b8db.html" if (Path(BASE / 'data' / 'f2interactive__gen_06d175b8db.html')).exists() else orig
    return templates.TemplateResponse("map.html", {"request": request, "map_file": map_file,
                                                   "ULAND_TO_TEXT": db_mappings.ULAND_TO_TEXT,
                                                   "UWOCHENTAG_TO_TEXT": db_mappings.UWOCHENTAG_TO_TEXT,
                                                   "ULICHTVERH_TO_TEXT": db_mappings.ULICHTVERH_TO_TEXT,
                                                   "USTRZUSTAND_TO_TEXT": db_mappings.USTRZUSTAND_TO_TEXT,
                                                   "UTYP1_TO_TEXT": db_mappings.UTYP1_TO_TEXT,
                                                   "UART_TO_TEXT": db_mappings.UART_TO_TEXT,
                                                   "UKATEGORIE_TO_SEVERITY": db_mappings.UKATEGORIE_TO_SEVERITY,
                                                   })


@app.get("/filters", response_class=HTMLResponse)
async def filters_page(request: Request):
    return templates.TemplateResponse("filter.html", {"request": request,
                                                      "ULAND_TO_TEXT": db_mappings.ULAND_TO_TEXT,
                                                      "UWOCHENTAG_TO_TEXT": db_mappings.UWOCHENTAG_TO_TEXT,
                                                      "ULICHTVERH_TO_TEXT": db_mappings.ULICHTVERH_TO_TEXT,
                                                      "USTRZUSTAND_TO_TEXT": db_mappings.USTRZUSTAND_TO_TEXT,
                                                      "UTYP1_TO_TEXT": db_mappings.UTYP1_TO_TEXT,
                                                      "UART_TO_TEXT": db_mappings.UART_TO_TEXT,
                                                      "UKATEGORIE_TO_SEVERITY": db_mappings.UKATEGORIE_TO_SEVERITY,
                                                      "UREGBEZ_TO_TEXT": db_mappings.UREGBEZ_TO_TEXT,
                                                      "UKREIS_TO_TEXT": db_mappings.UKREIS_TO_TEXT,
                                                      "UGEMEINDE_TO_TEXT": db_mappings.UGEMEINDE_TO_TEXT,
                                                      })


@app.get("/f4", response_class=HTMLResponse)
async def f4_page(request: Request):
    return templates.TemplateResponse("f4_dashboard.html", {"request": request})



@app.get("/data_patch/{name}", response_class=HTMLResponse)
async def data_patch(name: str):
    """Serve the requested data HTML but inject a small client-side shim that
    converts legacy coordinate alerts into calls to `/f3/query_spatial` and
    renders results in a side panel (local testing helper).
    """
    p = BASE / 'data' / name
    if not p.exists():
        return HTMLResponse(f"Not found: {name}", status_code=404)
    content = p.read_text(encoding='utf-8')
    # replace any blocking alerts emitted by legacy draw handlers
    # (e.g. alert(coords)) with non-blocking console logs to avoid modal dialogs
    content = content.replace('alert(coords);', "console.log('coords:', coords);")
    # small shim to append before closing </html>
    shim = '''\n<script>\n(function(){const _old=window.alert.bind(window);window.alert=function(msg){try{if(typeof msg==='string'){const parsed=JSON.parse(msg);if(parsed&& (parsed.type==='Feature'||parsed.type==='Polygon'||parsed.type==='Point'||parsed.type==='FeatureCollection')){const payload={start_year:2023,end_year:2023,israd:true,isped:true};if(parsed.type==='FeatureCollection'&&parsed.features&&parsed.features.length>0) parsed=parsed.features[0];let geom=(parsed.type==='Feature'?parsed.geometry:parsed);if(geom){if(geom.type==='Polygon'||geom.type==='MultiPolygon'){const coords=(geom.type==='Polygon')?geom.coordinates[0]:geom.coordinates[0][0];let lats=[],lons=[];coords.forEach(p=>{lons.push(p[0]);lats.push(p[1]);});payload.bbox=[Math.min(...lats),Math.min(...lons),Math.max(...lats),Math.max(...lons)];}else if(geom.type==='Point'){payload.radius_center=[geom.coordinates[1],geom.coordinates[0]];payload.radius_m=250;} }fetch('/f3/query_spatial',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(r=>r.json()).then(data=>{let panel=document.getElementById('f3_results_panel');if(!panel){panel=document.createElement('div');panel.id='f3_results_panel';panel.style.position='fixed';panel.style.top='80px';panel.style.right='12px';panel.style.width='420px';panel.style.maxHeight='70vh';panel.style.overflow='auto';panel.style.background='white';panel.style.boxShadow='0 10px 30px rgba(0,0,0,0.15)';panel.style.borderRadius='8px';panel.style.zIndex=10000;panel.style.padding='12px';panel.innerHTML='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><strong>Query Results</strong><button id="f3_close_panel" style="border:none;background:#eee;border-radius:6px;padding:4px 8px;cursor:pointer">OK</button></div><div id="f3_results_list"></div>';document.body.appendChild(panel);document.getElementById('f3_close_panel').onclick=()=>panel.remove();}const list=panel.querySelector('#f3_results_list');list.innerHTML='';if(!data||!data.features||data.features.length===0){list.innerHTML='<div style="color:#555">Keine Treffer</div>';return;}data.features.slice(0,200).forEach(f=>{const p=f.properties||{};const item=document.createElement('div');item.style.padding='8px';item.style.borderBottom='1px solid #f0f0f0';item.innerHTML=`<div style="font-weight:600">${p.ujahr||''} ${p.umonat?('-'+String(p.umonat).padStart(2,'0'):'')}</div><div style="font-size:12px;color:#333">${p.severity||''} — AGS: ${p.ags||''}</div><div style="font-size:12px;color:#666;margin-top:6px">Beteiligte: ${p.participants||p.participant||''}</div>`;list.appendChild(item);});}).catch(e=>console.error(e));return;} }catch(e){} _old(msg);};})();</script>\n'''
    if '</html>' in content:
        content = content.replace('</html>', shim + '</html>')
    else:
        content = content + shim
    return HTMLResponse(content)

@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...), import_year: int = Form(...)):
    settings_local = get_settings()
    raw_dir = settings_local.raw_dir
    raw_dir.mkdir(parents=True, exist_ok=True)

    task_id = str(uuid.uuid4())
    dest = raw_dir / file.filename
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    TASKS[task_id] = {"status": "pending", "progress": 0, "message": "queued"}

    def worker(tid: str, path: Path, year: int):
        TASKS[tid]["status"] = "running"
        TASKS[tid]["message"] = "import started"
        try:
            # define a callback to receive progress updates from the importer
            def _progress(upd: dict):
                try:
                    # map keys into TASKS entry for polling by client
                    TASKS[tid]["rows_read"] = upd.get('rows_read')
                    TASKS[tid]["rows_inserted"] = upd.get('rows_inserted')
                    TASKS[tid]["rows_skipped_duplicates"] = upd.get('rows_skipped_duplicates')
                    TASKS[tid]["rows_rejected_invalid"] = upd.get('rows_rejected_invalid')
                    pct = upd.get('progress_pct')
                    if pct is not None:
                        TASKS[tid]["progress"] = int(pct)
                    TASKS[tid]["message"] = "importing"
                    # if client requested cancel, signal importer to abort
                    if TASKS[tid].get("cancel_requested"):
                        TASKS[tid]["status"] = "cancelling"
                        TASKS[tid]["message"] = "cancellation requested"
                        return {"cancel": True}
                except Exception:
                    pass

            result = run_f1_import(str(path), import_year=year, progress_callback=_progress)
            # detect whether a cancel request was honored
            if TASKS[tid].get("cancel_requested") or TASKS[tid].get("status") == "cancelling":
                TASKS[tid]["status"] = "cancelled"
                TASKS[tid]["message"] = "import cancelled"
            else:
                TASKS[tid]["status"] = "done"
                TASKS[tid]["progress"] = 100
                TASKS[tid]["message"] = "import finished"
            # dataclass -> dict
            try:
                TASKS[tid]["result"] = vars(result)
            except Exception:
                TASKS[tid]["result"] = str(result)
        except Exception as e:
            TASKS[tid]["status"] = "error"
            TASKS[tid]["message"] = str(e)

    thread = threading.Thread(target=worker, args=(task_id, dest, import_year), daemon=True)
    thread.start()

    return JSONResponse({"task_id": task_id})

@app.get("/api/status/{task_id}")
async def api_status(task_id: str):
    info = TASKS.get(task_id)
    if not info:
        return JSONResponse({"error": "unknown task"}, status_code=404)
    return JSONResponse(info)


@app.post('/api/cancel/{task_id}')
async def api_cancel(task_id: str):
    info = TASKS.get(task_id)
    if not info:
        return JSONResponse({"error": "unknown task"}, status_code=404)
    # mark cancel requested; worker will observe via its progress callback
    info['cancel_requested'] = True
    info['message'] = 'cancel requested'
    return JSONResponse({'status': 'cancel_requested'})

@app.get("/api/list_maps")
async def api_list_maps():
    files = []
    if data_dir.exists():
        for p in data_dir.glob("*.html"):
            files.append(p.name)
    return JSONResponse({"maps": files})


@app.post('/map/generate')
async def api_generate_map(request: Request):
    """Generate a new interactive map HTML based on parameters.

    Expected JSON body: {"state_code": "06", "year": 2023} or
    {"state_code": "06", "years": [2020,2021], "fetch_pois": true}
    Returns: {"url": "/data/<file>.html"}
    """
    payload = await request.json()
    state = payload.get('state_code')
    year = payload.get('year')
    years = payload.get('years')
    fetch_pois = bool(payload.get('fetch_pois'))

    # create a deterministic short name based on params
    keyobj = {'state': state or '', 'year': year or '', 'years': years or [], 'fetch_pois': fetch_pois}
    h = sha1(json.dumps(keyobj, sort_keys=True).encode('utf-8')).hexdigest()[:10]
    fname = f"f2interactive__gen_{h}.html"
    out_path = BASE / 'data' / fname

    # If file already exists, return existing URL
    if out_path.exists():
        return JSONResponse({"url": f"/data/{fname}", "cached": True})

    try:
        # call generator (may take time)
        # pass years list when provided
        if years:
            map_generator.generate_map(output_path=str(out_path), state_code=state, fetch_pois=fetch_pois, years=years)
        else:
            map_generator.generate_map(output_path=str(out_path), state_code=state, fetch_pois=fetch_pois, year=year)
    except Exception as e:
        tb = traceback.format_exc()
        print("Error in /map/generate:\n", tb)
        return JSONResponse({"error": str(e), "trace": tb}, status_code=500)

    return JSONResponse({"url": f"/data/{fname}", "cached": False})


# include F3 router (mounted under /f3 -> endpoints: /f3/query_spatial, /f3/query ...)
app.include_router(f3_router, prefix="/f3")


@app.post('/api/f4/run')
async def api_f4_run(request: Request):
    """Run F4 analysis on-demand and return JSON payload + paths to saved files.

    Expected JSON: {start, end, bbox, ags, plz}
    """
    payload = await request.json()
    start = payload.get('start')
    end = payload.get('end')
    bbox = payload.get('bbox')
    ags = payload.get('ags')
    plz = payload.get('plz')

    # normalize bbox string to tuple
    bbox_tuple = None
    if isinstance(bbox, str) and bbox.strip():
        parts = [p.strip() for p in bbox.split(',') if p.strip()]
        if len(parts) == 4:
            try:
                bbox_tuple = tuple(float(x) for x in parts)
            except Exception:
                bbox_tuple = None

    # normalize dates using helper in analysis
    try:
        start_n = f4_analysis._normalize_date_input(start)
        end_n = f4_analysis._normalize_date_input(end)
    except Exception:
        start_n = start; end_n = end

    # resolve PLZ to bbox if provided
    if bbox_tuple is None and plz:
        resolved = f4_analysis._bbox_from_plz(plz)
        if resolved:
            bbox_tuple = resolved

    try:
        # call extractor
        df = f4_analysis.extract_monthly_counts(start_date=start_n, end_date=end_n, bbox=bbox_tuple, admin_region=None, ags=ags)
        monthly = f4_analysis.compute_yoy_and_change_rates(df)
        yearly = f4_analysis.compute_yoy_yearly(monthly)
        kpis = f4_analysis.compute_dashboard_kpis(monthly, bbox=bbox_tuple)
        paths = f4_analysis.save_outputs(monthly, yearly, kpis)
        # convert filesystem paths to served URLs under /data
        url_paths = {}
        for k, v in paths.items():
            try:
                fname = str(Path(v).name)
                url_paths[k] = f"/data/f4_results/{fname}"
            except Exception:
                url_paths[k] = v

        # Enrich accidents with weather for dashboard KPIs
        try:
            accidents_df = f4_analysis.extract_accidents(start_date=start_n, end_date=end_n, bbox=bbox_tuple, admin_region=None, ags=ags)
            if accidents_df is not None and not accidents_df.empty:
                enriched = f4_analysis.add_weather_to_accidents(accidents_df)
                weather_avgs = f4_analysis.computeWeatherAverages(enriched)
                # add weather KPIs into kpis using keys expected by the frontend
                kpis['weather_avg_temperature_c'] = weather_avgs.get('avg_temperature')
                kpis['weather_avg_precip_mm'] = weather_avgs.get('avg_precipitation')
                kpis['weather_avg_windspeed_ms'] = weather_avgs.get('avg_wind_speed')
                # save enriched accidents CSV for download
                try:
                    out_dir = Path(paths.get('monthly')).resolve().parent
                except Exception:
                    out_dir = Path(__file__).resolve().parents[3] / 'data' / 'f4_results'
                out_dir.mkdir(parents=True, exist_ok=True)
                enriched_path = out_dir / 'f4_accidents_with_weather.csv'
                enriched.to_csv(enriched_path, index=False)
                url_paths['enriched_accidents'] = f"/data/f4_results/{enriched_path.name}"
                # Re-save outputs so the dashboard JSON/CSV include the newly added weather KPIs
                try:
                    paths = f4_analysis.save_outputs(monthly, yearly, kpis)
                    # rebuild url_paths from updated paths
                    url_paths = {}
                    for k, v in paths.items():
                        try:
                            fname = str(Path(v).name)
                            url_paths[k] = f"/data/f4_results/{fname}"
                        except Exception:
                            url_paths[k] = v
                    # ensure enriched_accidents entry remains
                    url_paths['enriched_accidents'] = f"/data/f4_results/{enriched_path.name}"
                except Exception:
                    pass
        except Exception:
            # if enrichment fails, continue without weather KPIs
            pass

        # make JSON-serializable copies (convert pandas Timestamp to ISO strings)
        monthly_records = monthly.to_dict(orient='records') if hasattr(monthly, 'to_dict') else []
        import math
        for r in monthly_records:
            if 'month' in r and hasattr(r['month'], 'isoformat'):
                try:
                    r['month'] = r['month'].isoformat()
                except Exception:
                    r['month'] = str(r['month'])
            # sanitize numeric NaN/inf -> None for JSON
            for k, v in list(r.items()):
                try:
                    if isinstance(v, float) and not math.isfinite(v):
                        r[k] = None
                except Exception:
                    pass
        yearly_records = yearly.to_dict(orient='records') if hasattr(yearly, 'to_dict') else []
        for r in yearly_records:
            for k, v in list(r.items()):
                try:
                    if isinstance(v, float) and not math.isfinite(v):
                        r[k] = None
                except Exception:
                    pass

        # include trend data (linear/exp fits + predicted series) if available
        trend_records = []
        trend_coefs = {}
        try:
            if isinstance(trend, dict) and trend.get('df') is not None:
                trend_df = trend.get('df')
                # ensure month is ISO string
                trend_records = trend_df.to_dict(orient='records')
                for r in trend_records:
                    if 'month' in r and hasattr(r['month'], 'isoformat'):
                        try:
                            r['month'] = r['month'].isoformat()
                        except Exception:
                            r['month'] = str(r['month'])
                    for k, v in list(r.items()):
                        try:
                            if isinstance(v, float) and not math.isfinite(v):
                                r[k] = None
                        except Exception:
                            pass
            trend_coefs = {'linear': trend.get('linear') if isinstance(trend, dict) else None,
                           'exp': trend.get('exp') if isinstance(trend, dict) else None}
        except Exception:
            trend_records = []
            trend_coefs = {}

        # sanitize KPIs
        for k, v in list(kpis.items()):
            try:
                if isinstance(v, float) and not math.isfinite(v):
                    kpis[k] = None
            except Exception:
                pass

        # return as JSON serialisable payload
        return JSONResponse({
            'monthly': monthly_records,
            'yearly': yearly_records,
            'kpis': kpis,
            'paths': url_paths,
            'trend': trend_records,
            'trend_coefs': trend_coefs
        })
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print('Error in /api/f4/run:\n', tb)
        return JSONResponse({'error': str(e), 'trace': tb}, status_code=500)
