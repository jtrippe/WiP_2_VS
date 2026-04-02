from __future__ import annotations

from datetime import datetime
from sqlalchemy import (
    Boolean,
    DateTime,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from geoalchemy2 import Geometry

class Base(DeclarativeBase):
    pass


class AccidentRecord(Base):
    __tablename__ = "accident_records"
    __table_args__ = {"schema": "verkehr"} #in eigenes schema überführt anstatt default .public

    accident_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # original fields
    unfallatlas_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


    # time (only available granularity)
    ujahr: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    umonat: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    uwochentag: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    uwochentag_text: Mapped[str | None] = mapped_column(String(16), nullable=True)
    ustunde: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    # admin
    uland: Mapped[str] = mapped_column(String(2), nullable=False)
    uland_text: Mapped[str | None] = mapped_column(String(64), nullable=True)

    uregbez: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    uregbez_text: Mapped[str | None] = mapped_column(String(128), nullable=True)

    ukreis: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ukreis_text: Mapped[str | None] = mapped_column(String(128), nullable=True)

    ugemeinde: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ugemeinde_text: Mapped[str | None] = mapped_column(String(256), nullable=True)

    # official Gemeindeschluessel (AGS) 8-stellig
    ags: Mapped[str | None] = mapped_column(String(8), nullable=True)


    # severity / types
    ukategorie: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)

    utyp1: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    utyp1_text: Mapped[str | None] = mapped_column(String(64), nullable=True)

    uart: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    uart_text: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # conditions / participants
    ulichtverh: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    light_text: Mapped[str | None] = mapped_column(String(16), nullable=True)

    ustrzustand: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    road_text: Mapped[str | None] = mapped_column(String(32), nullable=True)

    istrad: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    istpkw: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    istfuss: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    istkrad: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    istgkfz: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    istsonstige: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # geometry (WGS84)
    xgcswgs84: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)  # lon
    ygcswgs84: Mapped[float] = mapped_column(Numeric(9, 6), nullable=False)  # lat

    geom: Mapped[object | None] = mapped_column(Geometry("POINT", 4326), index=True)

    # extra
    import_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    #raw_row_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("unfallatlas_id", "ujahr", name="uq_accident_unfallatlasid_year"),
        Index("ix_accident_year_month", "ujahr", "umonat"),
        Index("ix_accident_import_year", "import_year"),
        Index("ix_accident_uland", "uland"),
        Index("ix_accident_uwochentag", "uwochentag"),
        {"schema": "verkehr"},
    )
