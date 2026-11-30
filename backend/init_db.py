"""Create the PostGIS tables and (if empty) load the demonstration data.

Run once after creating the database and enabling PostGIS:

    python init_db.py

It is safe to run again: tables use IF NOT EXISTS and demo rows are only inserted
into tables that are empty. Real schools/villages/roads are loaded afterwards by
prepare_routing_data.py, which replaces the demo schools.
"""
from pathlib import Path

from db import cursor, describe_target, refresh_analysis, run_schema

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"

DEMO_SCHOOLS = [
    ("Mangochi Secondary School", "Secondary", "Mangochi Town", -14.4783, 35.2643,
     "Demonstration dataset", "Public secondary school in Mangochi Town."),
    ("Maldeco Primary School", "Primary", "Maldeco", -14.3730, 35.0980,
     "Demonstration dataset", "Primary school serving the Maldeco community."),
    ("Monkey Bay Primary School", "Primary", "Monkey Bay", -14.0820, 34.9198,
     "Demonstration dataset", "Primary school near Monkey Bay."),
    ("Katuli Primary School", "Primary", "Katuli", -14.3340, 35.2500,
     "Demonstration dataset", "Primary school in Katuli."),
    ("Namwera Secondary School", "Secondary", "Namwera", -14.4550, 35.5100,
     "Demonstration dataset", "Secondary school near Namwera."),
    ("Makanjira Primary School", "Primary", "Makanjira", -13.7200, 35.5100,
     "Demonstration dataset", "Primary school in the Makanjira area."),
]

ILLUSTRATIVE = "Illustrative/approximation - replace with credible flood-hazard data"

# WKT polygons in lon/lat order (EPSG:4326)
DEMO_FLOOD_ZONES = [
    ("Lake Malawi Southern Shore", "Approximate high exposure", "2026-11-29", ILLUSTRATIVE,
     "POLYGON((34.880 -14.600, 35.060 -14.600, 35.060 -14.420, 34.880 -14.420, 34.880 -14.600))"),
    ("Mangochi Floodplain Approximation", "Approximate medium exposure", "2026-11-29", ILLUSTRATIVE,
     "POLYGON((35.220 -14.520, 35.320 -14.520, 35.320 -14.420, 35.220 -14.420, 35.220 -14.520))"),
    ("Upper Shire River Area", "Approximate flood-prone area", "2026-11-29", ILLUSTRATIVE,
     "POLYGON((35.180 -14.280, 35.300 -14.280, 35.300 -14.180, 35.180 -14.180, 35.180 -14.280))"),
]


def main():
    run_schema(SCHEMA_FILE)
    with cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM schools")
        if cur.fetchone()["n"] == 0:
            for name, kind, locality, lat, lon, source, description in DEMO_SCHOOLS:
                cur.execute(
                    """
                    INSERT INTO schools
                        (school_name, school_type, locality, source, description, geom)
                    VALUES (%s, %s, %s, %s, %s,
                            ST_SetSRID(ST_MakePoint(%s, %s), 4326))
                    """,
                    (name, kind, locality, source, description, lon, lat),
                )

        cur.execute("SELECT COUNT(*) AS n FROM flood_zones")
        if cur.fetchone()["n"] == 0:
            for name, risk, date, source, wkt in DEMO_FLOOD_ZONES:
                cur.execute(
                    """
                    INSERT INTO flood_zones
                        (zone_name, risk_class, source_date, source, geom)
                    VALUES (%s, %s, %s, %s, ST_GeomFromText(%s, 4326))
                    """,
                    (name, risk, date, source, wkt),
                )

        refresh_analysis(cur)
    print(f"Database ready: {describe_target()}")


if __name__ == "__main__":
    main()
