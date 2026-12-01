"""Database access for the Mangochi GIS app (PostgreSQL + PostGIS).

All connection details come from environment variables (optionally loaded from a
local ``.env`` file). Nothing secret is stored in the source code.

    DB_HOST      default: localhost
    DB_PORT      default: 5432
    DB_NAME      default: mangochi_gis
    DB_USER      default: postgres
    DB_PASSWORD  required (no default)
    NEAR_DISTANCE_METERS   default: 1000
    FLOOD_SCENARIO         default: 100-year modelled

The code works with psycopg 3 (preferred) or psycopg2; whichever is installed.
"""
import os
from contextlib import contextmanager

from dotenv import load_dotenv

load_dotenv()

try:  # psycopg 3
    import psycopg
    from psycopg.rows import dict_row

    def _connect(**kwargs):
        return psycopg.connect(row_factory=dict_row, **kwargs)

except ImportError:  # psycopg2 fallback
    import psycopg2
    from psycopg2.extras import RealDictCursor

    def _connect(**kwargs):
        return psycopg2.connect(cursor_factory=RealDictCursor, **kwargs)


NEAR_DISTANCE_METERS = int(os.getenv("NEAR_DISTANCE_METERS", "1000"))
SCENARIO = os.getenv("FLOOD_SCENARIO", "100-year modelled")


def _settings():
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": os.getenv("DB_PORT", "5432"),
        "dbname": os.getenv("DB_NAME", "mangochi_gis"),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD"),
    }


def describe_target():
    s = _settings()
    return f"{s['dbname']} on {s['host']}:{s['port']}"


def get_connection():
    return _connect(**_settings())


@contextmanager
def cursor():
    """One transaction: commit on success, roll back on error, always close."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_all(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]


def fetch_one(sql, params=None):
    with cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None


def insert_many(cur, insert_sql, row_template, rows, chunk=500):
    """Multi-row INSERT in chunks (fast on both psycopg and psycopg2).

    insert_sql    e.g. "INSERT INTO roads (geom) VALUES"
    row_template  e.g. "(ST_GeomFromWKB(%s, 4326))"  (one %s per value in a row)
    rows          list of tuples
    """
    for start in range(0, len(rows), chunk):
        part = rows[start:start + chunk]
        sql = insert_sql + " " + ", ".join([row_template] * len(part))
        cur.execute(sql, [value for row in part for value in row])


def analyze_database():
    """Refresh planner statistics after a bulk load (must run outside a transaction)."""
    conn = get_connection()
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("ANALYZE")
    finally:
        conn.close()


def run_schema(path):
    with open(path, encoding="utf-8") as handle:
        sql = handle.read()
    with cursor() as cur:
        cur.execute(sql)


def refresh_analysis(cur):
    """Classify every school against the nearest flood zone, entirely inside PostGIS.

    * ST_Intersects  -> the school point lies inside a mapped zone
    * ST_Distance on geography -> metres to the nearest zone (WGS 84 spheroid)
    """
    cur.execute("DELETE FROM analysis_results")
    cur.execute(
        """
        INSERT INTO analysis_results
            (school_id, zone_id, distance_m, exposure_flag, analysis_date)
        SELECT s.school_id,
               z.zone_id,
               ROUND(z.distance_m::numeric, 1)::double precision,
               CASE
                   WHEN ST_Intersects(s.geom, z.geom)   THEN 'inside mapped zone'
                   WHEN z.distance_m <= %(near)s        THEN 'within selected distance'
                   ELSE 'outside selected distance'
               END,
               to_char(CURRENT_DATE, 'YYYY-MM-DD')
        FROM schools s
        LEFT JOIN LATERAL (
            SELECT f.zone_id,
                   f.geom,
                   ST_Distance(s.geom::geography, f.geom::geography) AS distance_m
            FROM flood_zones f
            ORDER BY distance_m, f.zone_id
            LIMIT 1
        ) z ON true
        """,
        {"near": NEAR_DISTANCE_METERS},
    )