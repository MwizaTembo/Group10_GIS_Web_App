"""Member 1's API endpoints (the agreed API contract), running on the PostGIS tables.

These sit beside the frontend's endpoints in the same Flask app:

    GET /api/schools.geojson                       all schools as a GeoJSON FeatureCollection
    GET /api/nearest?lat=..&lon=..                 nearest school: school, distance_km, latitude, longitude
    GET /api/within?lat=..&lon=..&radius=5000      schools within `radius` METRES, as GeoJSON

Note: the plain /api/schools URL belongs to the map page (it returns a simple list,
not GeoJSON), so the GeoJSON version of "all schools" lives at /api/schools.geojson.
"""
import json

from flask import Blueprint, jsonify, request

from db import fetch_all

bp = Blueprint("my_api", __name__)


def read_point():
    """Return (lat, lon) from the query string, or raise ValueError with a clear message."""
    raw_lat = request.args.get("lat")
    raw_lon = request.args.get("lon")
    if raw_lat is None or raw_lon is None:
        raise ValueError("Both 'lat' and 'lon' query parameters are required.")
    try:
        lat, lon = float(raw_lat), float(raw_lon)
    except ValueError:
        raise ValueError("'lat' and 'lon' must be numbers.")
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("'lat' must be between -90 and 90, and 'lon' between -180 and 180.")
    return lat, lon


def feature(row):
    return {
        "type": "Feature",
        "geometry": json.loads(row.pop("geometry")),
        "properties": row,
    }


@bp.route("/api/schools.geojson")
def schools_geojson():
    rows = fetch_all(
        """
        SELECT school_id, school_name AS school, school_type, locality,
               ST_AsGeoJSON(geom) AS geometry
        FROM schools
        ORDER BY school_name
        """
    )
    return jsonify({"type": "FeatureCollection", "features": [feature(r) for r in rows]})


@bp.route("/api/nearest")
def nearest():
    try:
        lat, lon = read_point()
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    rows = fetch_all(
        """
        WITH here AS (SELECT ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography AS g)
        SELECT s.school_name AS school,
               ROUND((ST_Distance(s.geom::geography, here.g) / 1000)::numeric, 3)::float8
                   AS distance_km,
               ST_Y(s.geom) AS latitude,
               ST_X(s.geom) AS longitude
        FROM schools s, here
        ORDER BY ST_Distance(s.geom::geography, here.g)
        LIMIT 1
        """,
        {"lat": lat, "lon": lon},
    )
    if not rows:
        return jsonify({"error": "No schools in the database."}), 404
    return jsonify(rows[0])


@bp.route("/api/within")
def within():
    try:
        lat, lon = read_point()
        radius = float(request.args.get("radius", 5000))
    except ValueError as error:
        message = str(error)
        if "could not convert" in message:
            message = "'radius' must be a number (metres)."
        return jsonify({"error": message}), 400
    if radius <= 0:
        return jsonify({"error": "'radius' must be greater than 0 (metres)."}), 400

    rows = fetch_all(
        """
        WITH here AS (SELECT ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography AS g)
        SELECT s.school_id, s.school_name AS school,
               ROUND((ST_Distance(s.geom::geography, here.g) / 1000)::numeric, 3)::float8
                   AS distance_km,
               ST_AsGeoJSON(s.geom) AS geometry
        FROM schools s, here
        WHERE ST_DWithin(s.geom::geography, here.g, %(radius)s)
        ORDER BY ST_Distance(s.geom::geography, here.g)
        """,
        {"lat": lat, "lon": lon, "radius": radius},
    )
    return jsonify({"type": "FeatureCollection", "features": [feature(r) for r in rows]})
