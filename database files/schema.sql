-- Mangochi school accessibility + flood exposure
-- Geometries use EPSG:32736 (UTM 36S), so distances and areas are in metres.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE district (
  id serial PRIMARY KEY,
  name text NOT NULL,
  geom geometry(MultiPolygon, 32736) NOT NULL
);

CREATE TABLE traditional_authority (
  id serial PRIMARY KEY,
  name text NOT NULL,
  geom geometry(MultiPolygon, 32736) NOT NULL
);

CREATE TABLE school (
  id serial PRIMARY KEY,
  name text,
  level text NOT NULL DEFAULT 'unknown',  
  source text NOT NULL,
  geom geometry(Point, 32736) NOT NULL
);

CREATE TABLE flood_zone (
  id serial PRIMARY KEY,
  source text NOT NULL,
  scenario text NOT NULL,     
  geom geometry(MultiPolygon, 32736) NOT NULL
);

-- Population as points 
CREATE TABLE population_point (
  id serial PRIMARY KEY,
  people double precision NOT NULL CHECK (people >= 0),
  geom geometry(Point, 32736) NOT NULL
);

CREATE INDEX ON district USING gist (geom);
CREATE INDEX ON traditional_authority USING gist (geom);
CREATE INDEX ON school USING gist (geom);
CREATE INDEX ON flood_zone USING gist (geom);
CREATE INDEX ON population_point USING gist (geom);


CREATE VIEW school_flood_risk AS
WITH scenarios AS (SELECT DISTINCT scenario FROM flood_zone)
SELECT s.id AS school_id, s.name, sc.scenario, d.dist_m,
  CASE WHEN d.dist_m = 0     THEN 'inside'
       WHEN d.dist_m <= 500  THEN 'within 500 m'
       WHEN d.dist_m <= 1000 THEN 'within 1 km'
       ELSE 'over 1 km' END AS risk_class,
  s.geom
FROM school s
CROSS JOIN scenarios sc
CROSS JOIN LATERAL (
  SELECT min(ST_Distance(s.geom, f.geom)) AS dist_m
  FROM flood_zone f WHERE f.scenario = sc.scenario
) d
WHERE s.level = 'primary';

-- Straight-line distance from each population point to the nearest school
CREATE VIEW population_access AS
SELECT p.id, p.people, n.school_id, n.dist_m, p.geom
FROM population_point p
CROSS JOIN LATERAL (
  SELECT s.id AS school_id, ST_Distance(p.geom, s.geom) AS dist_m
  FROM school s
  WHERE s.level = 'primary'
  ORDER BY p.geom <-> s.geom
  LIMIT 1
) n;

-- 3. Share of population within 3 km of a primary school, per Traditional Authority.

CREATE VIEW ta_access AS
SELECT t.id, t.name,
  round(sum(a.people)) AS population,
  round((100 * sum(CASE WHEN a.dist_m <= 3000 THEN a.people ELSE 0 END)
        / NULLIF(sum(a.people), 0))::numeric, 1) AS pct_within_3km,
  t.geom
FROM traditional_authority t
JOIN population_access a ON ST_Intersects(t.geom, a.geom)
GROUP BY t.id, t.name, t.geom;

-- 4. Share of each TA's area within 3 km of a primary school 
CREATE VIEW ta_area_coverage AS
WITH cover AS (
  SELECT ST_Union(ST_Buffer(geom, 3000)) AS geom
  FROM school WHERE level = 'primary'
)
SELECT t.id, t.name,
  round((100 * coalesce(ST_Area(ST_Intersection(t.geom, c.geom)), 0)
        / ST_Area(t.geom))::numeric, 1) AS pct_area_within_3km,
  t.geom
FROM traditional_authority t CROSS JOIN cover c;
