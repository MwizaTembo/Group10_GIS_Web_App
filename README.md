# Mangochi School Accessibility and Flood-Risk Map

A web map of primary schools in Mangochi District, Malawi. It shows which parts of the district are within 3 km of a primary school, and which of those schools sit inside or near modelled river flood areas.

## The problem

Families, school planners and local authorities need to know two things: how easily children can reach a primary school, and whether that school is exposed to flooding. This app puts both on one map so gaps in access and flood-exposed schools are easy to see.

## Features

- Primary schools shown as dots coloured by flood class (inside, within 500 m, within 1 km, over 1 km of a flood area)
- Shading of each Traditional Authority by the share of its land area within 3 km of a primary school
- Modelled 100-year river flood areas and the district outline
- Search schools by name
- Click anywhere inside Mangochi to draw a line to the nearest primary school
- "Clear search and line" button

## How it works

| Question | Method |
|---|---|
| How much of each area is near a school? | 3 km buffer around primary schools, intersected with Traditional Authority polygons, then area share |
| Which schools are exposed to flooding? | Distance from each school to the flood polygons, grouped into four classes |
| Which school is nearest to a clicked point? | Nearest-neighbour distance query in PostGIS |
| Which schools are within a radius? | Distance-within query in PostGIS |
| Is a clicked point in Mangochi? | Point-in-polygon test against the district boundary |

All data is stored in EPSG:32736 (UTM zone 36S, metres) so distances are in metres. The API converts to EPSG:4326 for the Leaflet map.

## Tech stack

- Database: PostgreSQL with PostGIS
- Backend: Python, Flask, psycopg
- Frontend: HTML, JavaScript, Leaflet

## Project structure

```
GIS_Assignment/
  backend/
    app.py             Flask API for the map page
    my_api.py          /api/nearest, /api/within, /api/schools.geojson
    db.py              database connection and helpers
    requirements.txt   Python packages
    .env.example       template for local settings
  frontend/
    index.html  app.js  config.js  style.css
```

Files such as `schema.sql`, `init_db.py` and `prepare_routing_data.py` belong to an earlier demo setup. Do not run them on the real database.

## Run it locally

### Requirements

- Python 3
- PostgreSQL with PostGIS (this project was built on PostgreSQL 19)
- The database backup `mangochi.bin` (or the SQL scripts that build the database)

### 1. Create the database

Create an empty database named `mangochi_gis` and restore the backup into it. Change the port if your server does not use 5433.

```
createdb -p 5433 -U postgres mangochi_gis
pg_restore -p 5433 -U postgres -d mangochi_gis --no-owner --no-privileges mangochi.bin
```

Check that it loaded. In `psql`:

```sql
SELECT count(*) FROM school;                                   -- 329
SELECT risk_class, count(*) FROM school_flood_risk GROUP BY 1; -- 1 / 2 / 3 / 30
```

### 2. Start the backend

From the `backend` folder:

```
python -m venv venv
venv\Scripts\activate          (Windows)
source venv/bin/activate       (macOS/Linux)
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your values:

```
DB_HOST=localhost
DB_PORT=5433
DB_NAME=mangochi_gis
DB_USER=postgres
DB_PASSWORD=your_password_here
CORS_ORIGINS=http://127.0.0.1:8090
```

Never commit `.env`. Then run:

```
python app.py
```

Open http://127.0.0.1:5000/api/health to confirm the API is running.

### 3. Start the frontend

In a second terminal, from the `frontend` folder:

```
python -m http.server 8090 --bind 127.0.0.1
```

Make sure `frontend/config.js` points to the local API:

```js
window.API_BASE = 'http://127.0.0.1:5000';
```

Open http://127.0.0.1:8090 in your browser. Press Ctrl+F5 after changing files.

Note: the map background tiles and some libraries load from the internet, so you need a connection for the base map.

### Troubleshooting

- "Refused to connect" on port 8090: the frontend terminal is not running.
- Map loads but no data: the backend is not running, or `config.js` has the wrong API address.
- Database connection errors: check `DB_PORT` and `DB_PASSWORD` in `.env`.

## API endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Check the API is running |
| `GET /api/schools`, `/api/search?q=` | Primary schools with flood class and distance (`?level=all` for all 329) |
| `GET /api/flood-zones` | Flood polygons as GeoJSON |
| `GET /api/district` | Mangochi outline |
| `GET /api/coverage` | Share of each area within 3 km of a primary school |
| `GET /api/analysis` | Counts per flood class and coverage summary |
| `GET /api/nearest?lat=&lon=` | Nearest primary school (points inside Mangochi only) |
| `GET /api/within?lat=&lon=&radius=` | Schools within a radius in metres (points inside Mangochi only) |
| `GET /api/schools.geojson` | Schools as GeoJSON |

## Limitations

- Only 36 of 329 schools are labelled primary in the data. The other 257 have unknown level and are left out of the analysis.
- Distances are straight-line, not along roads or paths.
- Flood areas come from a modelled 100-year river flood, not an official hazard map, and do not include other flood types.
- About 9.4% of the district has no administrative area record, so blank areas mean no data, not 0%.
- Coverage figures measure land area, not the number of people.
- School locations come from OpenStreetMap, which may be incomplete.

## Data sources

| Data | Source | Date downloaded | Licence |
|---|---|---|---|
| Schools | OpenStreetMap | to be filled in | ODbL |
| Flood areas | to be filled in | to be filled in | to be filled in |
| Administrative boundaries | to be filled in | to be filled in | to be filled in |

School data comes from OpenStreetMap contributors.

## Deployment

This project was not deployed online. It is designed to run locally as described above.

## Team

- Member 1: backend, API and integration
- Member 2: frontend
- Member 3: database and spatial analysis
