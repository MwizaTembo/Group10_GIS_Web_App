import json
import os

from flask import Flask, jsonify, request
from flask_cors import CORS

from db import NEAR_DISTANCE_METERS, cursor, fetch_all, fetch_one, refresh_analysis
from my_api import bp as my_api

app = Flask(__name__)

#CORS origin
_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
CORS(app, resources={r"/api/*": {"origins": _origins}})
app.register_blueprint(my_api)  # Member 1's endpoints: /api/nearest, /api/within, /api/schools.geojson

#Postgis points
SCHOOL_SELECT = """
    SELECT s.school_id, s.school_name, s.school_type, s.locality,
           ST_Y(s.geom) AS latitude, ST_X(s.geom) AS longitude,
           s.source, s.description,
           a.distance_m, a.exposure_flag
    FROM schools s
    LEFT JOIN analysis_results a ON a.school_id = s.school_id
"""


@app.route("/")
@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": "Mangochi school accessibility API"})


@app.route("/api/schools")
def schools():
    rows = fetch_all(SCHOOL_SELECT + " ORDER BY s.school_name")
    return jsonify(rows)


@app.route("/api/search")
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify([])
    pattern = f"%{query}%"
    rows = fetch_all(
        SCHOOL_SELECT
        + """
        WHERE s.school_name ILIKE %s OR s.locality ILIKE %s OR s.school_type ILIKE %s
        ORDER BY s.school_name
        """,
        (pattern, pattern, pattern),
    )
    return jsonify(rows)


@app.route("/api/flood-zones")
def flood_zones():
    rows = fetch_all(
        """
        SELECT zone_id, zone_name, risk_class, source_date, source,
               ST_AsGeoJSON(geom) AS geometry
        FROM flood_zones
        ORDER BY zone_name
        """
    )
    features = []
    for row in rows:
        features.append({
            "type": "Feature",
            "properties": {
                "zone_id": row["zone_id"],
                "zone_name": row["zone_name"],
                "risk_class": row["risk_class"],
                "source_date": row["source_date"],
                "source": row["source"],
            },
            "geometry": json.loads(row["geometry"]),
        })
    return jsonify({"type": "FeatureCollection", "features": features})


@app.route("/api/analysis")
def analysis():
    results = fetch_all(
        """
        SELECT s.school_name, s.locality, s.school_type,
               a.distance_m, a.exposure_flag, a.analysis_date
        FROM analysis_results a
        JOIN schools s ON s.school_id = a.school_id
        ORDER BY s.school_name
        """
    )
    counts = fetch_all(
        """
        SELECT exposure_flag, COUNT(*)::int AS count
        FROM analysis_results
        GROUP BY exposure_flag
        """
    )
    return jsonify({
        "rule": f"Inside polygon or within {NEAR_DISTANCE_METERS / 1000:.1f} km of a mapped zone",
        "near_distance_m": NEAR_DISTANCE_METERS,
        "results": results,
        "counts": counts,
    })


@app.route("/api/villages")
def villages():
    query = request.args.get("q", "").strip()
    rows = fetch_all(
        """
        SELECT village_id, village_name, village_type
        FROM villages
        WHERE village_name ILIKE %s
        ORDER BY lower(village_name), village_id
        """,
        (f"%{query}%",),
    )
    metadata = fetch_one("SELECT value FROM routing_metadata WHERE key = 'prepared_at'")
    return jsonify({"villages": rows, "available": metadata is not None})


@app.route("/api/villages/<int:village_id>/route")
def village_route(village_id):
    row = fetch_one(
        """
        SELECT v.village_id, v.village_name, v.village_type,
               ST_Y(v.geom) AS latitude, ST_X(v.geom) AS longitude,
               r.nearest_school_id, r.nearest_school_name, r.distance_m,
               ST_AsGeoJSON(r.route_geom) AS route_json, r.route_status
        FROM village_routes r
        JOIN villages v ON v.village_id = r.village_id
        WHERE r.village_id = %s
        """,
        (village_id,),
    )
    if row is None:
        return jsonify({"error": "Village route not found"}), 404

    route_json = row.pop("route_json")
    row["route"] = json.loads(route_json) if route_json else None
    return jsonify(row)


@app.route("/api/refresh-analysis", methods=["GET", "POST"])
def refresh():
    with cursor() as cur:
        refresh_analysis(cur)
    return jsonify({"status": "ok", "message": "Analysis refreshed"})


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
