from __future__ import annotations

#import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import chardet
import pandas as pd
import re
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import IntegrityError
from geoalchemy2.shape import from_shape
from shapely.geometry import Point

 #from geoalchemy2 import WKTElement


from vs_tool.config import get_settings
from vs_tool.db.models import Base, AccidentRecord
from vs_tool.db.mappings import (
    UKATEGORIE_TO_SEVERITY,
    ULICHTVERH_TO_TEXT,
    USTRZUSTAND_TO_TEXT,
    UWOCHENTAG_TO_TEXT,
    UTYP1_TO_TEXT,
    UART_TO_TEXT,
    ULAND_TO_TEXT,
    _load_gemeindeschluessel,  # NEU
    ags_from_components,
    find_kreis_name_in_file,
    find_line_by_ags_in_file,
    UREGBEZ_TO_TEXT,   # NEU: globales Mapping
    UKREIS_TO_TEXT,
    UGEMEINDE_TO_TEXT,
)


REQUIRED_COLUMNS = [
    "OID_",                # statt "ID" in deiner CSV
    "ULAND",
    "UREGBEZ",
    "UKREIS",
    "UGEMEINDE",
    "UJAHR",
    "UMONAT",
    "USTUNDE",
    "UWOCHENTAG",
    "UKATEGORIE",
    "UTYP1",
    "UART",
    "ULICHTVERH",
    "IstStrassenzustand",  # statt "USTRZUSTAND" in deiner CSV
    "IstRad",
    "IstPKW",
    "IstFuss",
    "IstKrad",
    "IstGkfz",
    "IstSonstige",
    "XGCSWGS84",
    "YGCSWGS84",
]


@dataclass
class ImportResult:
    source_file: str
    import_year: int
    rows_read: int
    rows_inserted: int
    rows_skipped_duplicates: int
    rows_rejected_invalid: int


def _detect_encoding(file_path: Path, sample_size: int = 50_000) -> str:
    raw = file_path.read_bytes()[:sample_size]
    guess = chardet.detect(raw)
    return guess.get("encoding") or "utf-8"


def _to_int(value) -> int | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip()
    if s == "" or s.lower() == "nan":
        return None
    return int(float(s))


def _to_float(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if s == "" or s.lower() == "nan":
        return None
    # handle German decimal comma
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _to_bool_01(value) -> bool | None:
    i = _to_int(value)
    if i is None:
        return None
    return bool(i)


def _within_germany_bounds(lon: float, lat: float) -> bool:
    return (5.87 <= lon <= 15.04) and (47.27 <= lat <= 55.06)



def _setup_logger() -> logging.Logger:
    settings = get_settings()
    log_file = settings.log_dir / "f1_import.log"

    logger = logging.getLogger("vs_tool.f1")
    logger.setLevel(logging.INFO)

    if not logger.handlers:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        sh = logging.StreamHandler()

        fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        fh.setFormatter(fmt)
        sh.setFormatter(fmt)

        logger.addHandler(fh)
        logger.addHandler(sh)

    return logger


def _ensure_db(engine) -> None:
    with engine.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis;"))
        conn.commit()
    Base.metadata.create_all(engine)


def _validate_required_columns(df_cols: Iterable[str]) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in set(df_cols)]
    if missing:
        raise ValueError(f"CSV fehlt Spalten: {missing}")


from typing import Callable


def run_f1_import(csv_path: str, import_year: int, encoding: str | None = None, progress_callback: Callable[[dict], None] | None = None) -> ImportResult:
    settings = get_settings()
    logger = _setup_logger()

    # Verwende die Modul-Maps, die beim Import von `vs_tool.db.mappings`
    # einmalig geladen werden (vermeidet doppelte Ausgaben).
    uregbez_map, ukreis_map, ugemeinde_map = UREGBEZ_TO_TEXT, UKREIS_TO_TEXT, UGEMEINDE_TO_TEXT


    csv_file = Path(csv_path)
    if not csv_file.exists():
        raise FileNotFoundError(f"CSV nicht gefunden: {csv_file}")

    if encoding is None:
        encoding = settings.csv_encoding  # "utf-8"

    engine = create_engine(settings.sqlalchemy_url(), pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    _ensure_db(engine)

    rows_read = 0
    rows_inserted = 0
    rows_dup = 0
    rows_invalid = 0

    logger.info(f"Starte F1 Import: file={csv_file.name}, year={import_year}, encoding={encoding}")

    header_df = pd.read_csv(
        csv_file,
        sep=settings.csv_separator,
        encoding=encoding,
        nrows=0,
        dtype=str,
    )

    # Accept alternative column name "OBJECTID" by normalizing it to "OID_"
    cols = set(header_df.columns)
    rename_objectid = False
    if "OBJECTID" in cols and "OID_" not in cols:
        rename_objectid = True
        header_df = header_df.rename(columns={"OBJECTID": "OID_"})
    _validate_required_columns(header_df.columns)

    # estimate total rows for progress reporting (count lines - header)
    try:
        with open(csv_file, 'rb') as fh:
            total_lines = sum(1 for _ in fh)
        total_rows = max(0, total_lines - 1)
    except Exception:
        total_rows = None

    for chunk in pd.read_csv(
        csv_file,
        sep=settings.csv_separator,
        encoding=encoding,
        chunksize=settings.chunk_size,
        dtype=str,
        low_memory=False,
    ):
        # normalize chunk column name if needed so code can always use "OID_"
        if rename_objectid and "OBJECTID" in chunk.columns:
            chunk = chunk.rename(columns={"OBJECTID": "OID_"})
        rows_read += len(chunk)

        # eine Session pro Chunk
        session = SessionLocal()
        try:
            for _, r in chunk.iterrows():
                try:
                    lon = _to_float(r.get("XGCSWGS84"))
                    lat = _to_float(r.get("YGCSWGS84"))
                    if lon is None or lat is None:
                        logger.warning(f"INVALID coords: lon={r.get('XGCSWGS84')} lat={r.get('YGCSWGS84')}")
                        rows_invalid += 1
                        continue

                    if not _within_germany_bounds(lon, lat):
                        logger.warning(f"OUT OF BOUNDS: lon={lon} lat={lat}")
                        rows_invalid += 1
                        continue

                    ujahr = _to_int(r.get("UJAHR"))
                    umonat = _to_int(r.get("UMONAT"))
                    ustunde = _to_int(r.get("USTUNDE"))
                    uwochentag = _to_int(r.get("UWOCHENTAG"))
                    ukategorie = _to_int(r.get("UKATEGORIE"))
                    if (
                        ujahr is None or umonat is None or ustunde is None
                        or uwochentag is None or ukategorie is None
                    ):
                        logger.warning(
                            f"MISSING core: UJAHR={r.get('UJAHR')} UMONAT={r.get('UMONAT')} "
                            f"USTUNDE={r.get('USTUNDE')} UWOCHENTAG={r.get('UWOCHENTAG')} "
                            f"UKATEGORIE={r.get('UKATEGORIE')}"
                        )
                        rows_invalid += 1
                        continue

                    if not (1 <= umonat <= 12):
                        logger.warning(f"BAD MONTH: {umonat}")
                        rows_invalid += 1
                        continue

                    if not (0 <= ustunde <= 23):
                        logger.warning(f"BAD HOUR: {ustunde}")
                        rows_invalid += 1
                        continue

                    if not (1 <= uwochentag <= 7):
                        logger.warning(f"BAD WEEKDAY: {uwochentag}")
                        rows_invalid += 1
                        continue

                    if ukategorie not in (1, 2, 3):
                        logger.warning(f"BAD UKATEGORIE: {ukategorie}")
                        rows_invalid += 1
                        continue

                    uland = str(r.get("ULAND") or "").zfill(2)
                    if len(uland) != 2:
                        logger.warning(f"BAD ULAND: raw={r.get('ULAND')} norm={uland}")
                        rows_invalid += 1
                        continue

                    uland_text = ULAND_TO_TEXT.get(uland)
                    uwochentag_text = UWOCHENTAG_TO_TEXT.get(uwochentag)

                    uregbez = _to_int(r.get("UREGBEZ"))
                    ukreis = _to_int(r.get("UKREIS"))
                    ugemeinde = _to_int(r.get("UGEMEINDE"))

                    uregbez_text = None
                    ukreis_text = None
                    ugemeinde_text = None

                    if uregbez is not None:
                        uregbez_text = UREGBEZ_TO_TEXT.get((uland, uregbez))

                    if uregbez is not None and ukreis is not None:
                        key_kreis = (uland, uregbez, ukreis)
                        ukreis_text = ukreis_map.get(key_kreis)
                        # Fallbacks: try uregbez=0 (some sources use 0), then scan the
                        # Gemeindeschluessel.txt for a Kreis header if still missing.
                        if ukreis_text is None:
                            ukreis_text = ukreis_map.get((uland, 0, ukreis))
                        if ukreis_text is None:
                            try:
                                fk = find_kreis_name_in_file("Gemeindeschluessel.txt", uland=uland, uregbez=uregbez, ukreis=ukreis)
                                if fk:
                                    ukreis_text = fk
                            except Exception:
                                pass

                    if uregbez is not None and ukreis is not None and ugemeinde is not None:
                        key_gemeinde = (uland, uregbez, ukreis, ugemeinde)
                        ugemeinde_text = ugemeinde_map.get(key_gemeinde)


                    # Gemeinde: try full key, then alt key (uregbez=0), then search by AGS in file
                    if ugemeinde is not None and ukreis is not None:
                        key_gemeinde = (uland, uregbez if uregbez is not None else 0, ukreis, ugemeinde)
                        ugemeinde_text = ugemeinde_map.get(key_gemeinde)
                        if ugemeinde_text is None:
                            alt = ugemeinde_map.get((uland, 0, ukreis, ugemeinde))
                            if alt:
                                ugemeinde_text = alt
                            else:
                                try:
                                    ags = ags_from_components(uland, uregbez or 0, ukreis or 0, ugemeinde)
                                    line = find_line_by_ags_in_file("Gemeindeschluessel.txt", ags)
                                    if line:
                                        name_raw = line[19:].strip()
                                        name = re.sub(r"\s+\d+\s*$", "", name_raw).strip()
                                        if name:
                                            ugemeinde_text = name
                                except Exception:
                                    pass

                    # build AGS if components available
                    ags = None
                    if uregbez is not None and ukreis is not None and ugemeinde is not None:
                        ags = ags_from_components(uland, uregbez, ukreis, ugemeinde)

                    geom = from_shape(Point(lon, lat), srid=4326)    


                    utyp1 = _to_int(r.get("UTYP1"))
                    uart = _to_int(r.get("UART"))
                    utyp1_text = UTYP1_TO_TEXT.get(utyp1) if utyp1 is not None else None
                    uart_text = UART_TO_TEXT.get(uart) if uart is not None else None

                    ulichtverh = _to_int(r.get("ULICHTVERH"))
                    ustrzustand = _to_int(r.get("IstStrassenzustand"))

                    severity = UKATEGORIE_TO_SEVERITY.get(ukategorie, "light")
                    light_text = ULICHTVERH_TO_TEXT.get(ulichtverh) if ulichtverh is not None else None
                    road_text = USTRZUSTAND_TO_TEXT.get(ustrzustand) if ustrzustand is not None else None

                    rec = AccidentRecord(
                        unfallatlas_id=(
                            None
                            if r.get("OID_") is None
                            or str(r.get("OID_")).strip().lower() == "nan"
                            or str(r.get("OID_")).strip() == ""
                            else str(r.get("OID_")).strip()
                        ),
                        ujahr=ujahr,
                        umonat=umonat,
                        uwochentag=uwochentag,
                        uwochentag_text=uwochentag_text,
                        ustunde=ustunde,
                        uland=uland,
                        uland_text=uland_text,
                        uregbez=uregbez,
                        uregbez_text=uregbez_text,
                        ukreis=ukreis,
                        ukreis_text=ukreis_text,
                        ugemeinde=ugemeinde,
                        ugemeinde_text=ugemeinde_text,
                        ags=ags,
                        ukategorie=ukategorie,
                        severity=severity,
                        utyp1=utyp1,
                        utyp1_text=utyp1_text,
                        uart=uart,
                        uart_text=uart_text,
                        ulichtverh=ulichtverh,
                        light_text=light_text,
                        ustrzustand=ustrzustand,
                        road_text=road_text,
                        istrad=_to_bool_01(r.get("IstRad")),
                        istpkw=_to_bool_01(r.get("IstPKW")),
                        istfuss=_to_bool_01(r.get("IstFuss")),
                        istkrad=_to_bool_01(r.get("IstKrad")),
                        istgkfz=_to_bool_01(r.get("IstGkfz")),
                        istsonstige=_to_bool_01(r.get("IstSonstige")),
                        xgcswgs84=lon,
                        ygcswgs84=lat,
                        geom=geom,
                        import_year=import_year,
                    )

                    session.add(rec)
                    rows_inserted += 1

                except IntegrityError:
                    session.rollback()
                    rows_dup += 1
                except Exception as e:
                    session.rollback()
                    logger.exception(f"UNEXPECTED ERROR for OID_={r.get('OID_')}: {e}")
                    rows_invalid += 1

            # ein Commit für den gesamten Chunk
            session.commit()

        except Exception as e:
            session.rollback()
            logger.exception(f"UNEXPECTED CHUNK ERROR: {e}")
        finally:
            session.close()

        logger.info(
            f"Chunk verarbeitet. read={rows_read} inserted={rows_inserted} "
            f"dup={rows_dup} invalid={rows_invalid}"
        )
        # report progress via callback if provided
        try:
            if progress_callback:
                pct = None
                if total_rows and total_rows > 0:
                    pct = int(rows_read / total_rows * 100)
                resp = progress_callback({
                    'rows_read': rows_read,
                    'rows_inserted': rows_inserted,
                    'rows_skipped_duplicates': rows_dup,
                    'rows_rejected_invalid': rows_invalid,
                    'progress_pct': pct,
                })
                # progress_callback may return {'cancel': True} to request abort
                try:
                    if isinstance(resp, dict) and resp.get('cancel'):
                        logger.info('Import aborted by cancel request')
                        return ImportResult(
                            source_file=str(csv_file.name),
                            import_year=import_year,
                            rows_read=rows_read,
                            rows_inserted=rows_inserted,
                            rows_skipped_duplicates=rows_dup,
                            rows_rejected_invalid=rows_invalid,
                        )
                except Exception:
                    pass
        except Exception:
            pass

    # return result summary
    return ImportResult(
        source_file=str(csv_file.name),
        import_year=import_year,
        rows_read=rows_read,
        rows_inserted=rows_inserted,
        rows_skipped_duplicates=rows_dup,
        rows_rejected_invalid=rows_invalid,
    )