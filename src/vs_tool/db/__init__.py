from __future__ import annotations

# Export only DB models to avoid circular imports with ETL modules
from .models import Base, AccidentRecord
from .mappings import (
    UKATEGORIE_TO_SEVERITY,
    ULICHTVERH_TO_TEXT,
    USTRZUSTAND_TO_TEXT,
    UWOCHENTAG_TO_TEXT,
    UTYP1_TO_TEXT,
    UART_TO_TEXT,
    ULAND_TO_TEXT,
)

__all__ = [
    "Base",
    "AccidentRecord",
    "UKATEGORIE_TO_SEVERITY",
    "ULICHTVERH_TO_TEXT",
    "USTRZUSTAND_TO_TEXT",
    "UWOCHENTAG_TO_TEXT",
    "UTYP1_TO_TEXT",
    "UART_TO_TEXT",
    "ULAND_TO_TEXT",
]
