
BEGIN;

TRUNCATE district, traditional_authority, school, flood_zone RESTART IDENTITY;

INSERT INTO district (name, geom)
SELECT adm2_name, ST_Multi(ST_CollectionExtract(ST_MakeValid(geom),3))
FROM stg_district;

INSERT INTO traditional_authority (name, geom)
SELECT adm3_name, ST_Multi(ST_CollectionExtract(ST_MakeValid(geom),3))
FROM stg_ta;

-- Schools mapped as points (already limited to the 5 km buffer in QGIS)
INSERT INTO school (name, source, geom)
SELECT name, 'OpenStreetMap', (ST_Dump(geom)).geom
FROM stg_school_points;

-- Schools mapped as polygons
INSERT INTO school (name, source, geom)
SELECT name, 'OpenStreetMap', ST_PointOnSurface(ST_MakeValid(geom))
FROM stg_school_polygons;

-- Modelled river flood hazard
INSERT INTO flood_zone (source, scenario, geom)
SELECT 'JRC', '100-year modelled',
       ST_Multi(ST_CollectionExtract(ST_MakeValid(geom),3))
FROM stg_flood;

-- Label school levels from their names
UPDATE school SET level = 'secondary'
WHERE name ~* 'secondary|cdss|\msec\M';

UPDATE school SET level = 'primary'
WHERE level = 'unknown'
  AND name ~* 'primary|\mfp|\mf\.\s?p|\mjp|\mj\.\s?p';

DELETE FROM school
WHERE id = 303 AND name ILIKE 'Mpale%';


COMMIT;
