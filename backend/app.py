import json
import os

from flask import Flask, jsonify, request
from flask_cors import CORS

from db import NEAR_DISTANCE_METERS, SCENARIO, fetch_all
from my_api import bp as my_api, read_level

app = Flask(__name__)

# CORS origin(s): set CORS_ORIGINS to the deployed frontend address(es), comma separated
_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
CORS(app, resources={r"/api/*": {"origins": _origins}})
app.register_blueprint(my_api)  # /api/nearest, /api/within, /api/schools.geojson

# One row per school. Same field names as before, so the map page needs no big changes.
# exposure_flag = Member 3's risk_class (inside / within 500 m / within 1 km / over 1 km).
# Only primary schools have a flood distance, so other levels show "not calculated".
# locality = the administrative area (adm3) the school point falls in, if any.
SCHOOL_SELECT = """
    SELECT s.id AS school_id,
           COALESCE(s.name, 'Unnamed school') AS school_name,
           s.level AS school_type,
           loc.name AS locality,
           ST_Y(ST_Transform(s.geom, 4326)) AS latitude,
           ST_X(ST_Transform(s.geom, 4326)) AS longitude,
           s.source,
           'Source: ' || s.source AS description,
           ROUND(r.dist_m::numeric, 1)::float8 AS distance_m,
           r.risk_class AS exposure_flag
    FROM school s
    LEFT JOIN LATERAL (
        SELECT t.name FROM traditional_authority t
        WHERE ST_Intersects(t.geom, s.geom) ORDER BY t.id LIMIT 1
    ) loc ON true
    LEFT JOIN school_flood_risk r ON r.school_id = s.id AND r.scenario = %(scenario)s
    WHERE (%(level)s = 'all' OR s.level = %(level)s)
"""


@app.route("/")
@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": "Mangochi school accessibility API"})


@app.route("/api/schools")
def schools():
    rows = fetch_all(
        SCHOOL_SELECT + " ORDER BY school_name",
        {"scenario": SCENARIO, "level": read_level()},
    )
    return jsonify(rows)


@app.route("/api/search")
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify([])
    rows = fetch_all(
        SCHOOL_SELECT
        + """
        AND (COALESCE(s.name, '') ILIKE %(pattern)s
             OR COALESCE(loc.name, '') ILIKE %(pattern)s
             OR s.level ILIKE %(pattern)s)
        ORDER BY school_name
        """,
        {"scenario": SCENARIO, "level": read_level(), "pattern": f"%{query}%"},
    )
    return jsonify(rows)


@app.route("/api/flood-zones")
def flood_zones():
    # Simplified a little (30 m, about the raster cell size) so the map loads faster.
    rows = fetch_all(
        """
        SELECT id AS zone_id, scenario, source,
               ST_AsGeoJSON(
                   ST_Transform(ST_SimplifyPreserveTopology(geom, 30), 4326), 5
               ) AS geometry
        FROM flood_zone
        ORDER BY id
        """
    )
    features = []
    for row in rows:
        if not row["geometry"]:
            continue
        features.append({
            "type": "Feature",
            "properties": {
                "zone_id": row["zone_id"],
                "zone_name": "Modelled river flood area",
                "risk_class": row["scenario"],
                "source": row["source"],
            },
            "geometry": json.loads(row["geometry"]),
        })
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/coverage")
def coverage():
    # Accessibility layer: share of each administrative area within 3 km of a primary school
    rows = fetch_all(
        """
        SELECT id, name, pct_area_within_3km::float8 AS pct_area_within_3km,
               ST_AsGeoJSON(
                   ST_Transform(ST_SimplifyPreserveTopology(geom, 50), 4326), 5
               ) AS geometry
        FROM ta_area_coverage
        ORDER BY id
        """
    )
    features = [
        {
            "type": "Feature",
            "properties": {"id": r["id"], "name": r["name"],
                           "pct_area_within_3km": r["pct_area_within_3km"]},
            "geometry": json.loads(r["geometry"]),
        }
        for r in rows
        if r["geometry"]
    ]
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/district")
def district():
    # District outline (Mangochi) as GeoJSON, lightly simplified (100 m).
    rows = fetch_all(
        """
        SELECT name,
               ST_AsGeoJSON(
                   ST_Transform(ST_SimplifyPreserveTopology(geom, 100), 4326), 5
               ) AS geometry
        FROM district
        ORDER BY id
        """
    )
    features = [
        {"type": "Feature", "properties": {"name": r["name"]}, "geometry": json.loads(r["geometry"])}
        for r in rows
        if r["geometry"]
    ]
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/analysis")
def analysis():
    params = {"scenario": SCENARIO}
    results = fetch_all(
        """
        SELECT COALESCE(r.name, 'Unnamed school') AS school_name,
               loc.name AS locality,
               'primary' AS school_type,
               ROUND(r.dist_m::numeric, 1)::float8 AS distance_m,
               r.risk_class AS exposure_flag,
               to_char(CURRENT_DATE, 'YYYY-MM-DD') AS analysis_date
        FROM school_flood_risk r
        LEFT JOIN LATERAL (
            SELECT t.name FROM traditional_authority t
            WHERE ST_Intersects(t.geom, r.geom) ORDER BY t.id LIMIT 1
        ) loc ON true
        WHERE r.scenario = %(scenario)s
        ORDER BY r.dist_m, r.name
        """,
        params,
    )
    counts = fetch_all(
        """
        SELECT risk_class AS exposure_flag, COUNT(*)::int AS count
        FROM school_flood_risk
        WHERE scenario = %(scenario)s
        GROUP BY risk_class
        ORDER BY MIN(dist_m)
        """,
        params,
    )
    coverage = fetch_all(
        "SELECT name, pct_area_within_3km::float8 AS pct_area_within_3km "
        "FROM ta_area_coverage ORDER BY pct_area_within_3km DESC, name"
    )
    return jsonify({
        "rule": "Straight-line distance from each primary school to the nearest "
                "modelled 100-year river flood area.",
        "near_distance_m": NEAR_DISTANCE_METERS,
        "results": results,
        "counts": counts,
        "coverage": coverage,
    })


# Village routing is not part of Member 3's database. The map page handles this gracefully.
@app.route("/api/villages")
def villages():
    return jsonify({"villages": [], "available": False})


@app.route("/api/villages/<int:village_id>/route")
def village_route(village_id):
    return jsonify({"error": "Village routes are not available."}), 404


# The analysis is a live database view now, so there is nothing to recompute.
@app.route("/api/refresh-analysis", methods=["GET", "POST"])
def refresh():
    return jsonify({"status": "ok", "message": "Analysis is calculated live from the database"})


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)