#!/usr/bin/env python3
"""Generiert ein file://-freundliches Leaflet-HTML mit eingebettetem GeoJSON
für Berlin (Bounding Box). Ergebnis: data/leaflet_embedded_berlin.html
"""
import json
import os
import sys

ROOT = os.getcwd()
SRC = os.path.join(ROOT, 'data', 'f2_interactive_map.geojson')
OUT_HTML = os.path.join(ROOT, 'data', 'leaflet_embedded_berlin.html')

BERLIN_BBOX = (13.0884, 52.3383, 13.7606, 52.6755)

def in_bbox(coord, bbox):
    lon, lat = coord[0], coord[1]
    return bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]

def filter_berlin(features):
    out = []
    for f in features:
        geom = f.get('geometry')
        if not geom:
            continue
        t = geom.get('type')
        coords = geom.get('coordinates')
        if not coords:
            continue
        if t == 'Point':
            if in_bbox(coords, BERLIN_BBOX):
                out.append(f)
        elif t == 'MultiPoint':
            for c in coords:
                if in_bbox(c, BERLIN_BBOX):
                    out.append(f)
                    break
        else:
            def extract(obj):
                if isinstance(obj, (list, tuple)) and len(obj) >= 2 and isinstance(obj[0], (int, float)):
                    yield (obj[0], obj[1])
                elif isinstance(obj, (list, tuple)):
                    for sub in obj:
                        for p in extract(sub):
                            yield p
            for p in extract(coords):
                if in_bbox(p, BERLIN_BBOX):
                    out.append(f)
                    break
    return out

def build_html(geojson_obj):
    # Use Leaflet + MarkerCluster from CDN. GeoJSON is embedded as variable.
    geojson_str = json.dumps(geojson_obj)
    html = f'''<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Embedded Leaflet - Berlin</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css" />
  <style>html,body,#map{{height:100%;margin:0;padding:0}}</style>
</head>
<body>
  <div id="map"></div>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
  <script>
    const geojsonData = {geojson_str};
    const map = L.map('map').setView([52.52, 13.405], 11);
        L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'}}).addTo(map);

        const UART_LABELS = {{
            '1': 'Zusammenstoß mit anfahrendem/anhaltendem/ruhendem Fahrzeug',
            '2': 'Zusammenstoß mit vorausfahrendem/wartendem Fahrzeug',
            '3': 'Zusammenstoß mit seitlich in gleicher Richtung fahrendem Fahrzeug',
            '4': 'Zusammenstoß mit entgegenkommendem Fahrzeug',
            '5': 'Zusammenstoß mit einbiegendem/kreuzendem Fahrzeug',
            '6': 'Zusammenstoß zwischen Fahrzeug und Fußgänger',
            '7': 'Aufprall auf Fahrbahnhindernis',
            '8': 'Abkommen von Fahrbahn nach rechts',
            '9': 'Abkommen von Fahrbahn nach links',
            '0': 'Unfall anderer Art'
        }};

        const UTYP1_LABELS = {{
            '1': 'Fahrunfall',
            '2': 'Abbiegeunfall',
            '3': 'Einbiegen / Kreuzen-Unfall',
            '4': 'Überschreiten-Unfall',
            '5': 'Unfall durch ruhenden Verkehr',
            '6': 'Unfall im Längsverkehr',
            '7': 'sonstiger Unfall'
        }};

        const LIGHT_LABELS = {{
            '0': 'Tageslicht',
            '1': 'Dämmerung',
            '2': 'Dunkelheit'
        }};

        const ROAD_LABELS = {{
            '0': 'trocken',
            '1': 'nass/feucht/schlupfrig',
            '2': 'winterglatt'
        }};

        const CATEGORY_LABELS = {{
            '1': 'Unfall mit Getöteten',
            '2': 'Unfall mit Schwerverletzten',
            '3': 'Unfall mit Leichtverletzten'
        }};

        const markers = L.markerClusterGroup();
        function onEach(feature, layer) {{
            if (feature && feature.properties) {{
                const props = feature.properties || {{}};
                const id = props.UIDENTSTLAE || props.OID_ || '';
                const date = (props.UJAHR ? String(props.UJAHR) : '') + (props.UMONAT ? '-' + String(props.UMONAT).padStart(2,'0') : '');
                const timeRaw = props.USTUNDE ? String(props.USTUNDE) : (props.UZEIT ? String(props.UZEIT) : '');
                const time = timeRaw ? (timeRaw + ' Uhr') : '';
                const unfallart = (props.UART && (UART_LABELS[String(props.UART)] || props.UART)) || (props.UTYP1 && (UTYP1_LABELS[String(props.UTYP1)] || props.UTYP1)) || '';
                const schwere = (props.UKATEGORIE && (CATEGORY_LABELS[String(props.UKATEGORIE)] || props.UKATEGORIE)) || (props.SCHWERE || '');
                const licht = LIGHT_LABELS[String(props.ULICHTVERH)] || props.ULICHTVERH || '';
                const strassenzustand = ROAD_LABELS[String(props.IstStrassenzustand)] || props.IstStrassenzustand || '';

                function hasParticipant(key) {{
                    const v = props[key];
                    return v === 1 || v === '1' || v === true || v === 'true';
                }}

                const parts = [];
                if (hasParticipant('IstPKW')) parts.push('PKW');
                if (hasParticipant('IstRad')) parts.push('Rad');
                if (hasParticipant('IstFuss')) parts.push('Fußgänger');
                if (hasParticipant('IstKrad')) parts.push('Krad');
                if (hasParticipant('IstGkfz')) parts.push('Gkfz');
                if (hasParticipant('IstSonstige')) parts.push('Sonstige');
                const beteiligt = parts.length ? parts.join(', ') : 'keine';

                let content = '<b>Unfall ID</b>: ' + id + '<br>' +
                              '<b>Datum</b>: ' + date + '<br>' +
                              '<b>Uhrzeit</b>: ' + time + '<br>' +
                              '<b>Unfallart</b>: ' + unfallart + '<br>' +
                              '<b>Schweregrad</b>: ' + schwere + '<br>' +
                              '<b>Straßenzustand</b>: ' + strassenzustand + '<br>' +
                              '<b>Lichtverhältnisse</b>: ' + licht + '<br>' +
                              '<b>Beteiligte</b>: ' + (beteiligt);

                layer.bindPopup(content);
            }}
        }}

    const gj = L.geoJSON(geojsonData, {{
      pointToLayer: function(feature, latlng) {{
        return L.circleMarker(latlng, {{radius:4, color:'red', fillOpacity:0.6}});
      }},
      onEachFeature: onEach
    }});
    markers.addLayer(gj);
    map.addLayer(markers);
    // fit to data bounds if available
    try {{
      const bounds = gj.getBounds();
      if (bounds.isValid()) map.fitBounds(bounds);
    }} catch(e){{console.warn(e)}}
  </script>
</body>
</html>'''
    return html

def main():
    if not os.path.exists(SRC):
        print('Quelle nicht gefunden:', SRC)
        sys.exit(2)
    with open(SRC, encoding='utf-8') as fh:
        data = json.load(fh)
    feats = data.get('features') or []
    filtered = filter_berlin(feats)
    print('Features für HTML:', len(filtered))
    out_obj = {'type':'FeatureCollection', 'features': filtered}
    html = build_html(out_obj)
    with open(OUT_HTML, 'w', encoding='utf-8') as fh:
        fh.write(html)
    print('Wrote:', OUT_HTML)

if __name__ == '__main__':
    main()
