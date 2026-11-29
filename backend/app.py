from math import radians, sin, cos, asin, sqrt
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from database import run_query

#flash should alaso serve the front end file
app = Flask(__name__, static_folder="../frontend", static_url_path="")
CORS(app)

#temporary sample data from example schools
#will replace until real database is ready
#using GeoJSON as it uses [longitude, latitude] order

SAMPLE_SCHOOLS = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "Sample Primary school A"},
            "geometry": {"type": "Point", "coordinates": [35.26, -14.48]},

        },
        {
            "type": "Feature",
            "properties": {"name": "Sample Primary School B"},
            "geometry": {"type": "Point", "coordinates": [35.20, -14.40]}
        },
        {
            "type": "Feature",
            "properties": {"name": "Sample primary school C"},
            "geometry": {"type": "Point", "coordinates": [35.35, -14.55]},
        },
    ],
}

def haversine_km(lat1, lon1, lat2, lon2):
    """Distance in km between two lat/lon points on Earth"""
    earth_radius_km = 6371.0
    dlat = radians(lat2-lat1)
    dlon = radians(lon2-lon1)
    a = (
        sin(dlat/2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2) ** 2
    )
    return 2 * earth_radius_km * asin(sqrt(a))

@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/test")
def test():
    return jsonify({"message": "Backend is working..."})

@app.route("/api/dbtest")
def db_test():
    try:
        rows = run_query("SELECT PostGIS_Version();")
        return jsonify({"postgis_version": rows[0][0]})
    except Exception as error:
        return jsonify({"error": str(error)}), 500
    
@app.route("/api/schools")
def get_schools():
    return jsonify(SAMPLE_SCHOOLS)

if __name__ == "__main__":
    app.run(debug=True)