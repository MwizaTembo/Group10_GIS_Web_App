"""Member 1's API endpoints, running on Member 3's database (PostGIS, EPSG:32736).

    GET /api/schools.geojson                      schools as a GeoJSON FeatureCollection
    GET /api/nearest?lat=..&lon=..                nearest school: school, distance_km, latitude, longitude
    GET /api/within?lat=..&lon=..&radius=5000     schools within `radius` METRES, as GeoJSON

nearest and within only accept points inside Mangochi District (otherwise HTTP 400).

All three take an optional ?level= (primary | secondary | unknown | all).
The default is primary, because the project is about primary school access.

The stored geometry is in metres (EPSG:32736), so distances are measured directly in
that system and only converted to lat/lon (4326) for the output.
"""
import json

from flask import Blueprint, jsonify, request

from db import fetch_all, fetch_one

bp = Blueprint("my_api", __name__)

LEVELS = {"primary", "secondary", "unknown", "all"}


def read_level():
    level = request.args.get("level", "primary").strip().lower()
    return level if level in LEVELS else "primary"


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


OUTSIDE_MESSAGE = "That point is outside Mangochi District. Click inside the outlined area."


def outside_district(lat, lon):
    """True if the point lies outside the district polygon (skipped if no district is stored)."""
    row = fetch_one(
        """
        SELECT EXISTS (SELECT 1 FROM district) AS has_district,
               EXISTS (
                   SELECT 1 FROM district d
                   WHERE ST_Intersects(
                       d.geom,
                       ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 32736)
                   )
               ) AS is_inside
        """,
        {"lat": lat, "lon": lon},
    )
    return bool(row["has_district"]) and not row["is_inside"]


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
        SELECT s.id AS school_id,
               COALESCE(s.name, 'Unnamed school') AS school,
               s.level,
               ST_AsGeoJSON(ST_Transform(s.geom, 4326), 6) AS geometry
        FROM school s
        WHERE (%(level)s = 'all' OR s.level = %(level)s)
        ORDER BY s.name
        """,
        {"level": read_level()},
    )
    return jsonify({"type": "FeatureCollection", "features": [feature(r) for r in rows]})


@bp.route("/api/nearest")
def nearest():
    try:
        lat, lon = read_point()
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if outside_district(lat, lon):
        return jsonify({"error": OUTSIDE_MESSAGE}), 400

    rows = fetch_all(
        """
        WITH here AS (
            SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 32736) AS g
        )
        SELECT COALESCE(s.name, 'Unnamed school') AS school,
               ROUND((ST_Distance(s.geom, here.g) / 1000)::numeric, 3)::float8 AS distance_km,
               ST_Y(ST_Transform(s.geom, 4326)) AS latitude,
               ST_X(ST_Transform(s.geom, 4326)) AS longitude
        FROM school s, here
        WHERE (%(level)s = 'all' OR s.level = %(level)s)
        ORDER BY ST_Distance(s.geom, here.g)
        LIMIT 1
        """,
        {"lat": lat, "lon": lon, "level": read_level()},
    )
    if not rows:
        return jsonify({"error": "No schools found."}), 404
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
    if outside_district(lat, lon):
        return jsonify({"error": OUTSIDE_MESSAGE}), 400

    rows = fetch_all(
        """
        WITH here AS (
            SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 32736) AS g
        )
        SELECT s.id AS school_id,
               COALESCE(s.name, 'Unnamed school') AS school,
               ROUND((ST_Distance(s.geom, here.g) / 1000)::numeric, 3)::float8 AS distance_km,
               ST_AsGeoJSON(ST_Transform(s.geom, 4326), 6) AS geometry
        FROM school s, here
        WHERE ST_DWithin(s.geom, here.g, %(radius)s)
          AND (%(level)s = 'all' OR s.level = %(level)s)
        ORDER BY ST_Distance(s.geom, here.g)
        """,
        {"lat": lat, "lon": lon, "radius": radius, "level": read_level()},
    )
    return jsonify({"type": "FeatureCollection", "features": [feature(r) for r in rows]})