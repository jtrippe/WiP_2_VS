-- 1) SRID 4326 in public.spatial_ref_sys anlegen (falls nicht vorhanden)
INSERT INTO public.spatial_ref_sys (srid, auth_name, auth_srid, srtext, proj4text)
SELECT 4326, 'EPSG', 4326,
       'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],' ||
       'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]',
       '+proj=longlat +datum=WGS84 +no_defs'
WHERE NOT EXISTS (
    SELECT 1 FROM public.spatial_ref_sys WHERE srid = 4326
);

-- 2) Geometrie-Spalte hinzufügen (falls noch nicht vorhanden)
ALTER TABLE verkehr.accident_records
    ADD COLUMN IF NOT EXISTS geom geometry(Point, 4326);

-- 3) Werte aus xgcswgs84/ygcswgs84 übernehmen
UPDATE verkehr.accident_records
SET geom = ST_SetSRID(ST_Point(xgcswgs84, ygcswgs84), 4326)
WHERE geom IS NULL;

-- 4) Index für Geometrie
CREATE INDEX IF NOT EXISTS idx_accident_records_geom
ON verkehr.accident_records
USING GIST (geom);
