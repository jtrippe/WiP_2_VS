# vs_tool/api/f3_service.py
from __future__ import annotations
from typing import List
from sqlalchemy.orm import Session
from sqlalchemy import select, func
from vs_tool.db.models import AccidentRecord
from .f3 import ColumnFilter, FilterRequest, FilterResponse, ExampleRecord

# Whitelist erlaubter Spalten, um Injection zu vermeiden
ALLOWED_COLUMNS = {
    "accident_id": AccidentRecord.accident_id,
    "unfallatlas_id": AccidentRecord.unfallatlas_id,
    "synthetic_key": AccidentRecord.synthetic_key,
    "ujahr": AccidentRecord.ujahr,
    "umonat": AccidentRecord.umonat,
    "uwochentag": AccidentRecord.uwochentag,
    "uwochentag_text": AccidentRecord.uwochentag_text,
    "ustunde": AccidentRecord.ustunde,
    "uland": AccidentRecord.uland,
    "uland_text": AccidentRecord.uland_text,
    "uregbez": AccidentRecord.uregbez,
    "uregbez_text": AccidentRecord.uregbez_text,
    "ukreis": AccidentRecord.ukreis,
    "ukreis_text": AccidentRecord.ukreis_text,
    "ugemeinde": AccidentRecord.ugemeinde,
    "ugemeinde_text": AccidentRecord.ugemeinde_text,
    "ags": AccidentRecord.ags,
    "ukategorie": AccidentRecord.ukategorie,
    "severity": AccidentRecord.severity,
    "utyp1": AccidentRecord.utyp1,
    "utyp1_text": AccidentRecord.utyp1_text,
    "uart": AccidentRecord.uart,
    "uart_text": AccidentRecord.uart_text,
    "ulichtverh": AccidentRecord.ulichtverh,
    "light_text": AccidentRecord.light_text,
    "ustrzustand": AccidentRecord.ustrzustand,
    "road_text": AccidentRecord.road_text,
    "istrad": AccidentRecord.istrad,
    "istpkw": AccidentRecord.istpkw,
    "istfuss": AccidentRecord.istfuss,
    "istkrad": AccidentRecord.istkrad,
    "istgkfz": AccidentRecord.istgkfz,
    "istsonstige": AccidentRecord.istsonstige,
    "xgcswgs84": AccidentRecord.xgcswgs84,
    "ygcswgs84": AccidentRecord.ygcswgs84,
    "import_year": AccidentRecord.import_year,
}

def _apply_single_filter(col, f: ColumnFilter):
    op = f.op
    v = f.value
    # try to coerce string values coming from the UI into the column's python type
    def _coerce_value(val):
        if val is None:
            return None
        try:
            # many SQLAlchemy column expressions expose a `.type.python_type`
            python_type = getattr(col.type, "python_type", None)
        except Exception:
            python_type = None
        if python_type is None:
            return val
        try:
            if python_type is bool:
                if isinstance(val, str):
                    v_l = val.strip().lower()
                    if v_l in ("1", "true", "yes", "y", "on"): return True
                    if v_l in ("0", "false", "no", "n", "off"): return False
                return bool(int(val)) if isinstance(val, (int, float, str)) and str(val).isdigit() else bool(val)
            if python_type is int:
                return int(float(val))
            if python_type is float:
                return float(val)
            # fallback: return as-is for strings etc.
            return val
        except Exception:
            return val
    if op == "eq":
        return col == v
    if op == "neq":
        return col != v
    if op == "lt":
        return col < v
    if op == "lte":
        return col <= v
    if op == "gt":
        return col > v
    if op == "gte":
        return col >= v
    if op == "between":
        return col.between(_coerce_value(f.value), _coerce_value(f.value2))
    if op == "in":
        vals = f.values or []
        coerced = []
        for it in vals:
            cv = _coerce_value(it)
            coerced.append(cv)
        return col.in_(coerced)
    if op == "contains":
        return col.ilike(f"%{str(_coerce_value(v))}%")
    if op == "startswith":
        return col.ilike(f"{str(_coerce_value(v))}%")
    if op == "endswith":
        return col.ilike(f"%{str(_coerce_value(v))}")
    raise ValueError(f"Unsupported op: {op}")

def query_accidents_with_filters(db: Session, req: FilterRequest) -> FilterResponse:
    stmt = select(AccidentRecord)
    for f in req.filters:
        col = ALLOWED_COLUMNS.get(f.column)
        if col is None:
            # alternativen: Fehler werfen oder Filter ignorieren
            continue
        cond = _apply_single_filter(col, f)
        stmt = stmt.where(cond)

    # Count
    total = None
    if req.include_total:
        count_stmt = select(func.count()).select_from(AccidentRecord)
        for f in req.filters:
            col = ALLOWED_COLUMNS.get(f.column)
            if col is None:
                continue
            cond = _apply_single_filter(col, f)
            count_stmt = count_stmt.where(cond)
        total = db.execute(count_stmt).scalar_one()

    # Beispiele
    examples: List[ExampleRecord] = []
    if not req.only_count:
        stmt_ex = stmt.offset(req.offset).limit(req.limit)
        records = db.execute(stmt_ex).scalars().all()
        for r in records:
            examples.append(
                ExampleRecord(
                    accident_id=r.accident_id,
                    ujahr=r.ujahr,
                    umonat=r.umonat,
                    uwochentag=r.uwochentag,
                    ustunde=r.ustunde,
                    severity=r.severity,
                    uland=r.uland,
                    uland_text=r.uland_text,
                    ukategorie=r.ukategorie,
                    ulichtverh=r.ulichtverh,
                    light_text=r.light_text,
                    ustrzustand=r.ustrzustand,
                    road_text=r.road_text,
                    istrad=r.istrad,
                    istpkw=r.istpkw,
                    istfuss=r.istfuss,
                    istkrad=r.istkrad,
                    istgkfz=r.istgkfz,
                    istsonstige=r.istsonstige,
                    xgcswgs84=float(r.xgcswgs84),
                    ygcswgs84=float(r.ygcswgs84),
                )
            )

    return FilterResponse(
        total_count=total,
        returned_count=len(examples),
        filters_applied=req.filters,
        examples=examples,
    )
