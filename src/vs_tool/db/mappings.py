# --- Unfallatlas → Text-Mappings ---

# UKATEGORIE: 1=Getötete, 2=Schwerverletzte, 3=Leichtverletzte
UKATEGORIE_TO_SEVERITY = {
    1: "fatal",
    2: "serious",
    3: "light",
}

# ULICHTVERH: 0=Tageslicht, 1=Dämmerung, 2=Dunkelheit
ULICHTVERH_TO_TEXT = {
    0: "Tageslicht",
    1: "Dämmerung",
    2: "Dunkelheit",
}

# USTRZUSTAND: 0=trocken, 1=nass/feucht/schlüpfrig, 2=winterglatt
USTRZUSTAND_TO_TEXT = {
    0: "trocken",
    1: "nass/feucht/schlüpfrig",
    2: "winterglatt",
}

# UWOCHENTAG: 1=Sonntag ... 7=Samstag
UWOCHENTAG_TO_TEXT = {
    1: "Sonntag",
    2: "Montag",
    3: "Dienstag",
    4: "Mittwoch",
    5: "Donnerstag",
    6: "Freitag",
    7: "Samstag",
}

# UTYP1: Unfalltyp
UTYP1_TO_TEXT = {
    1: "Fahrunfall",
    2: "Abbiegeunfall",
    3: "Einbiegen / Kreuzen-Unfall",
    4: "Überschreiten-Unfall",
    5: "Unfall durch ruhenden Verkehr",
    6: "Unfall im Längsverkehr",
    7: "sonstiger Unfall",
}

# UART: Unfallart
UART_TO_TEXT = {
    0: "Unfall anderer Art",
    1: "Zusammenstoß mit anfahrendem / anhaltendem / ruhendem Fahrzeug",
    2: "Zusammenstoß mit vorausfahrendem / wartendem Fahrzeug",
    3: "Zusammenstoß mit seitlich in gleicher Richtung fahrendem Fahrzeug",
    4: "Zusammenstoß mit entgegenkommendem Fahrzeug",
    5: "Zusammenstoß mit einbiegendem / kreuzendem Fahrzeug",
    6: "Zusammenstoß zwischen Fahrzeug und Fußgänger",
    7: "Aufprall auf Fahrbahnhindernis",
    8: "Abkommen von Fahrbahn nach rechts",
    9: "Abkommen von Fahrbahn nach links",
}

# ULAND: Bundesland
ULAND_TO_TEXT = {
    "01": "Schleswig-Holstein",
    "02": "Hamburg",
    "03": "Niedersachsen",
    "04": "Bremen",
    "05": "Nordrhein-Westfalen",
    "06": "Hessen",
    "07": "Rheinland-Pfalz",
    "08": "Baden-Württemberg",
    "09": "Bayern",
    "10": "Saarland",
    "11": "Berlin",
    "12": "Brandenburg",
    "13": "Mecklenburg-Vorpommern",
    "14": "Sachsen",
    "15": "Sachsen-Anhalt",
    "16": "Thüringen",
}

# ============================================================
# GEMEINDESCHLÜSSEL LOADER
# ============================================================

from pathlib import Path
import re

def _load_gemeindeschluessel(csv_path: str = "Gemeindeschluessel.txt") -> tuple[dict, dict, dict]:
    """Lädt Gemeindeschlüssel CSV in 3 Dicts."""
    uregbez_map = {}
    ukreis_map = {}
    ugemeinde_map = {}
    
    csv_file = Path(csv_path)
    if not csv_file.exists():
        print(f"⚠️ : {csv_path}")
        return uregbez_map, ukreis_map, ugemeinde_map
    
    try:
        with open(csv_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip('\r\n')
                if not line or len(line) < 20:
                    continue
                
                record_type = line[0]
                
                try:
                    if record_type == "6":  # Gemeinde
                        # Versuche ein 8-stelliges AGS in der Anfangsregion der Zeile zu finden.
                        # Früher wurde ein fester Slice verwendet (line[9:17]) — das ist
                        # fragil bei abweichenden Formaten. Hier verwenden wir eine
                        # reguläre Suche in den ersten 40 Zeichen der Zeile.
                        # Wähle das erste 8-stellige Zahlenmuster, das ab Position 9 liegt.
                        ags = None
                        # Verwende Lookahead, um überlappende 8-stellige Treffer zu finden
                        for mm in re.finditer(r"(?=(\d{8}))", line):
                            if mm.start() >= 9:
                                ags = mm.group(1)
                                break
                        if not ags:
                            continue

                        uland = ags[0:2]              # "01"
                        uregbez = int(ags[2])         # "0" -> 0 / 1 / ...
                        ukreis = int(ags[3:5])        # "51"
                        ugemeinde = int(ags[5:8])     # "044"

                        name_raw = line[19:].strip()
                        name = re.sub(r"\s+\d+\s*$", "", name_raw).strip()

                        if name:
                            # Gemeinde-Name
                            ugemeinde_map[(uland, uregbez, ukreis, ugemeinde)] = name
                            # Kreis-Name nur setzen, falls noch nicht vorhanden
                            ukreis_map.setdefault((uland, uregbez, ukreis), f"Kreis {ukreis}")
                            # RegBez-Name nur setzen, falls noch nicht vorhanden
                            uregbez_map.setdefault((uland, uregbez), f"Regbez {uregbez}")

                    
                    elif record_type == "4":  # Kreis Header
                        uland = line[1:3]
                        uregbez = int(line[3:5]) if line[3:5].strip() else 0
                        ukreis = int(line[5:7])
                        name_raw = line[19:].strip()
                        name = re.sub(r"\s+\d+\s*$", "", name_raw).strip()
                        
                        if name:
                            ukreis_map[(uland, uregbez, ukreis)] = name
                    
                    elif record_type == "5":  # Regierungsbezirk Header
                        uland = line[1:3]
                        uregbez = int(line[3:5]) if line[3:5].strip() else 0
                        name_raw = line[19:].strip()
                        name = re.sub(r"\s+\d+\s*$", "", name_raw).strip()
                        
                        if name and uregbez > 0:
                            uregbez_map[(uland, uregbez)] = name
                
                except (ValueError, IndexError):
                    pass
        # Post-pass: ensure that for every Gemeinde key we have a corresponding
        # Kreis entry in `ukreis_map`. Some files provide Gemeinde ('6') lines
        # but not explicit Kreis ('4') headers for every combination of
        # UREGBEZ/UKREIS; here we derive missing Kreis entries by copying an
        # existing Kreis name with the same ULand+UKreis (ignoring URegBez),
        # or falling back to a generic label.
        for (uland_k, ureg_k, ukr_k, geme_k) in list(ugemeinde_map.keys()):
            k = (uland_k, ureg_k, ukr_k)
            if k in ukreis_map:
                continue
            # try to find any existing ukreis_map entry with same uland and ukreis
            found = False
            for (e_uland, e_ureg, e_ukr), name in list(ukreis_map.items()):
                if e_uland == uland_k and e_ukr == ukr_k:
                    ukreis_map[k] = name
                    found = True
                    break
            if not found:
                # try with uregbez=0
                if (uland_k, 0, ukr_k) in ukreis_map:
                    ukreis_map[k] = ukreis_map[(uland_k, 0, ukr_k)]
                else:
                    ukreis_map[k] = f"Kreis {ukr_k}"

        print("✅")
        return uregbez_map, ukreis_map, ugemeinde_map
    
    except Exception as e:
        print(f"❌ FEHLER: {e}")
        return uregbez_map, ukreis_map, ugemeinde_map

# --- Helfer: AGS aus Komponenten und Dateisuche -----------------
def ags_from_components(uland: str | int, uregbez: int, ukreis: int, ugemeinde: int) -> str:
    """Baue eine 8-stellige AGS-String aus Komponenten.

    Format: ULand(2) + URegBez(1) + UKreis(2, zero-padded) + UGemeinde(3, zero-padded)
    Beispiel: ("01", 0, 51, 44) -> "01051044"
    """
    uland_s = str(uland).zfill(2)
    return f"{uland_s}{int(uregbez)}{int(ukreis):02d}{int(ugemeinde):03d}"


def key_from_components(uland: str | int, uregbez: int, ukreis: int, ugemeinde: int) -> tuple:
    """Konvertiert Komponenten in den Lookup-Key, wie er in den Maps verwendet wird."""
    return (str(uland).zfill(2), int(uregbez), int(ukreis), int(ugemeinde))


def lookup_by_components(uland: str | int, uregbez: int, ukreis: int, ugemeinde: int):
    """Schneller Lookup in `UGEMEINDE_TO_TEXT` mittels Komponenten.

    Gibt `None` zurück, wenn kein Treffer vorhanden ist.
    """
    key = key_from_components(uland, uregbez, ukreis, ugemeinde)
    return UGEMEINDE_TO_TEXT.get(key)


def find_line_by_ags_in_file(csv_path: str, ags: str) -> str | None:
    """Durchsucht die Datei nach einer Zeile, die die AGS enthält.

    Gibt die rohe Zeile (ohne Zeilenende) zurück oder `None`.
    Diese Hilfsfunktion ist tolerant und sucht nach dem AGS-Substring.
    """
    p = Path(csv_path)
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            if ags in line:
                return line.rstrip("\r\n")
    return None


def find_kreis_name_in_file(csv_path: str = "Gemeindeschluessel.txt", uland: str | int = None, uregbez: int | None = None, ukreis: int | None = None) -> str | None:
    """Search the Gemeindeschluessel file for a Kreis header matching the components.

    The file uses record type '4' for Kreis headers. Fields are at fixed slices:
    - uland: line[1:3]
    - uregbez: int(line[3:5]) or 0
    - ukreis: int(line[5:7])
    The human-readable name is at line[19:].
    Returns the name (str) or None if not found.
    """
    p = Path(csv_path)
    if not p.exists() or uland is None or ukreis is None:
        return None
    uland_s = str(uland).zfill(2)
    # Build a few patterns to search as contiguous digits that may appear in the file
    patterns = []
    try:
        if uregbez is not None:
            patterns.append(f"{str(uland_s)}{int(uregbez)}{int(ukreis):02d}")
        patterns.append(f"{str(uland_s)}{int(ukreis):02d}")
    except Exception:
        patterns.append(f"{str(uland_s)}{ukreis}")

    try:
        with open(p, "r", encoding="utf-8") as fh:
            for line in fh:
                if not line:
                    continue
                ls = line.strip('\n')
                for pat in patterns:
                    # require the code to be followed by at least two spaces before the name
                    m = re.search(re.escape(pat) + r"\s{2,}(.+)$", ls)
                    if m:
                        tail = m.group(1)
                        # split at longer sequences of spaces to isolate name blocks
                        parts = [p.strip() for p in re.split(r"\s{2,}", tail) if p.strip()]
                        if parts:
                            cand = parts[0]
                            # remove leading non-letter characters
                            cand = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", cand)
                            # strip trailing numeric footers
                            cand = re.sub(r"\s+\d+\s*$", "", cand).strip()
                            if re.search(r"[A-Za-zÄÖÜäöüß]", cand):
                                return cand
    except Exception:
        return None
    return None
# --- Ende Helfer ------------------------------------------------
# === BEIM START LADEN ===
try:
    UREGBEZ_TO_TEXT, UKREIS_TO_TEXT, UGEMEINDE_TO_TEXT = _load_gemeindeschluessel("Gemeindeschluessel.txt")
except Exception as e:
    #print(f"⚠️  Gemeindeschlüssel-Fehler: {e}")
    UREGBEZ_TO_TEXT = {}
    UKREIS_TO_TEXT = {}
    UGEMEINDE_TO_TEXT = {}
# --- Ende Gemeindeschlüssel Loader ---