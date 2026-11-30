import argparse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import networkx as nx
import pandas as pd
from pyproj import Transformer
from shapely import unary_union
from shapely.geometry import LineString
from shapely.strtree import STRtree

from db import analyze_database, cursor, describe_target, insert_many, refresh_analysis


METRIC_CRS = "EPSG:32736"
SOURCE_LABEL = "OpenStreetMap via Geofabrik Malawi extract"


def archive_layer(archive, member):
    archive_path = Path(archive).resolve().as_posix()
    return f"/vsizip/{archive_path}/{member}"


def read_mangochi_boundary(boundaries_zip):
    admin = gpd.read_file(
        archive_layer(boundaries_zip, "mwi_admin2.shp"),
        columns=["adm2_name"],
        engine="pyogrio",
    )
    matches = admin[
        admin["adm2_name"].fillna("").str.strip().str.casefold() == "mangochi"
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one Mangochi admin2 boundary; found {len(matches)}")
    boundary = matches.geometry.iloc[0]
    return gpd.GeoSeries([boundary], crs=admin.crs).to_crs("EPSG:4326").iloc[0]


def load_villages(osm_zip, boundary):
    places = gpd.read_file(
        archive_layer(osm_zip, "gis_osm_places_free_1.shp"),
        columns=["osm_id", "fclass", "name"],
        bbox=boundary.bounds,
        engine="pyogrio",
    )
    places = places[
        places["fclass"].isin(["village", "hamlet"])
        & places.geometry.intersects(boundary)
    ].copy()
    places["name"] = places["name"].fillna("").astype(str).str.strip()
    places = places[places["name"] != ""].copy()
    places = places.to_crs(METRIC_CRS)
    places = places.sort_values(["name", "osm_id"], key=lambda col: col.astype(str).str.casefold())

    villages = []
    transformer = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
    for village_id, (_, row) in enumerate(places.iterrows(), start=1):
        lon, lat = transformer.transform(row["geometry"].x, row["geometry"].y)
        villages.append({
            "id": village_id,
            "osm_id": str(row["osm_id"]),
            "name": row["name"],
            "type": row["fclass"],
            "latitude": lat,
            "longitude": lon,
            "point": row["geometry"],
        })
    return villages


def load_schools(osm_zip, boundary):
    records = []
    for layer in ("gis_osm_pois_free_1.shp", "gis_osm_pois_a_free_1.shp"):
        schools = gpd.read_file(
            archive_layer(osm_zip, layer),
            columns=["osm_id", "fclass", "name"],
            bbox=boundary.bounds,
            engine="pyogrio",
        )
        schools = schools[
            schools["fclass"].eq("school")
            & schools.geometry.intersects(boundary)
        ].copy()
        if layer.endswith("_a_free_1.shp"):
            schools.geometry = schools.geometry.intersection(boundary).representative_point()
        for _, row in schools.iterrows():
            name = "" if pd.isna(row["name"]) else str(row["name"]).strip()
            osm_id = str(row["osm_id"])
            records.append({
                "name": name or f"Unnamed mapped school ({osm_id})",
                "osm_id": osm_id,
                "point": row["geometry"],
            })

    if not records:
        raise ValueError("No OpenStreetMap school features were found in Mangochi")

    schools = gpd.GeoDataFrame(records, geometry="point", crs="EPSG:4326").to_crs(METRIC_CRS)
    schools = schools.sort_values(
        ["name", "osm_id"],
        key=lambda col: col.astype(str).str.casefold(),
    )

    unique = []
    named_by_key = defaultdict(list)
    for _, row in schools.iterrows():
        name = row["name"].strip()
        key = name.casefold()
        point = row["point"]
        if any(point.distance(existing) <= 35 for existing in named_by_key[key]):
            continue
        school_id = len(unique) + 1
        unique.append({
            "id": school_id,
            "osm_id": row["osm_id"],
            "name": name,
            "point": point,
            "latitude": None,
            "longitude": None,
        })
        named_by_key[key].append(point)

    transformer = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
    for school in unique:
        school["longitude"], school["latitude"] = transformer.transform(
            school["point"].x, school["point"].y
        )
    return unique


def line_parts(geometry):
    if geometry is None or geometry.is_empty:
        return
    if geometry.geom_type == "LineString":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from line_parts(part)


def coordinate_key(x, y):
    return ("road", int(round(x * 1000)), int(round(y * 1000)))


def create_network(roads_zip, boundary, villages, schools):
    roads_path = archive_layer(roads_zip, "roads_lines.shp")
    roads = gpd.read_file(
        roads_path,
        bbox=boundary.bounds,
        columns=[],
        engine="pyogrio",
    )
    if roads.crs is None:
        raise ValueError("The roads layer has no CRS metadata")
    clipped = [
        geometry.intersection(boundary)
        for geometry in roads.geometry
        if geometry is not None and not geometry.is_empty
    ]
    metric_lines = gpd.GeoSeries(clipped, crs=roads.crs).to_crs(METRIC_CRS)
    source_lines = [
        part
        for geometry in metric_lines
        for part in line_parts(geometry)
        if geometry.length > 0
    ]
    if not source_lines:
        raise ValueError("No road lines intersect the Mangochi district boundary")

    print(f"Noding {len(source_lines):,} clipped road geometries...")
    noded = unary_union(source_lines)
    edge_records = []
    for line in line_parts(noded):
        coordinates = list(line.coords)
        for first, second in zip(coordinates, coordinates[1:]):
            first_xy = (float(first[0]), float(first[1]))
            second_xy = (float(second[0]), float(second[1]))
            first_key = coordinate_key(*first_xy)
            second_key = coordinate_key(*second_xy)
            if first_key == second_key:
                continue
            edge_records.append((
                first_key,
                first_xy,
                second_key,
                second_xy,
                LineString([first_xy, second_xy]),
            ))
    if not edge_records:
        raise ValueError("The clipped road network did not produce routable segments")

    edge_geometries = [record[4] for record in edge_records]
    tree = STRtree(edge_geometries)
    anchors = []
    for group, records in (("school", schools), ("village", villages)):
        for record in records:
            point = record["point"]
            edge_index = int(tree.nearest(point))
            edge = edge_geometries[edge_index]
            measure = edge.project(point)
            snapped = edge.interpolate(measure)
            snap_xy = (float(snapped.x), float(snapped.y))
            anchor_id = (group, record["id"])
            anchors.append({
                "id": anchor_id,
                "group": group,
                "record": record,
                "point_xy": (float(point.x), float(point.y)),
                "edge_index": edge_index,
                "measure": measure,
                "snap_key": coordinate_key(*snap_xy),
                "snap_xy": snap_xy,
                "access_m": float(point.distance(snapped)),
            })

    anchors_by_edge = defaultdict(list)
    for anchor in anchors:
        anchors_by_edge[anchor["edge_index"]].append(anchor)

    graph = nx.Graph()
    node_coordinates = {}
    for edge_index, (first_key, first_xy, second_key, second_xy, edge) in enumerate(edge_records):
        node_coordinates.setdefault(first_key, first_xy)
        node_coordinates.setdefault(second_key, second_xy)
        positions = [
            (0.0, first_key, first_xy),
            (edge.length, second_key, second_xy),
        ]
        for anchor in anchors_by_edge[edge_index]:
            positions.append((
                anchor["measure"],
                anchor["snap_key"],
                anchor["snap_xy"],
            ))
            node_coordinates.setdefault(anchor["snap_key"], anchor["snap_xy"])
        positions.sort(key=lambda position: position[0])

        chain = []
        for position in positions:
            if chain and position[1] == chain[-1][1]:
                continue
            chain.append(position)
        for previous, following in zip(chain, chain[1:]):
            if previous[1] != following[1]:
                graph.add_edge(
                    previous[1],
                    following[1],
                    length_m=max(0.0, following[0] - previous[0]),
                )

    for anchor in anchors:
        graph.add_node(anchor["id"])
        node_coordinates[anchor["id"]] = anchor["point_xy"]
        graph.add_edge(
            anchor["id"],
            anchor["snap_key"],
            length_m=anchor["access_m"],
        )

    sources = [anchor["id"] for anchor in anchors if anchor["group"] == "school"]
    school_by_anchor = {
        anchor["id"]: anchor["record"]
        for anchor in anchors
        if anchor["group"] == "school"
    }
    print(f"Routing {len(villages):,} villages across {graph.number_of_edges():,} road edges...")
    distances, paths = nx.multi_source_dijkstra(graph, sources, weight="length_m")
    village_anchors = {
        anchor["record"]["id"]: anchor
        for anchor in anchors
        if anchor["group"] == "village"
    }
    transformer = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
    routes = []
    for village in villages:
        anchor = village_anchors[village["id"]]
        path = paths.get(anchor["id"])
        if path is None:
            school = min(
                schools,
                key=lambda candidate: village["point"].distance(candidate["point"]),
            )
            routes.append({
                "village": village,
                "school": school,
                "distance_m": float(village["point"].distance(school["point"])),
                "route": None,
                "status": "No connected mapped-road route; nearest school shown by straight-line distance",
            })
            continue
        school = school_by_anchor[path[0]]
        coordinates = []
        for node in reversed(path):
            x, y = node_coordinates[node]
            longitude, latitude = transformer.transform(x, y)
            coordinate = [longitude, latitude]
            if not coordinates or coordinate != coordinates[-1]:
                coordinates.append(coordinate)
        routes.append({
            "village": village,
            "school": school,
            "distance_m": float(distances[anchor["id"]]),
            "route": {"type": "LineString", "coordinates": coordinates},
            "status": "routed",
        })
    road_lines_4326 = list(
        gpd.GeoSeries(source_lines, crs=METRIC_CRS).to_crs("EPSG:4326")
    )
    return (
        routes,
        len(edge_records),
        graph.number_of_nodes(),
        graph.number_of_edges(),
        roads.crs.to_string(),
        road_lines_4326,
    )


def prepare(roads_zip, boundaries_zip, osm_zip):
    for label, path in (
        ("roads archive", roads_zip),
        ("boundaries archive", boundaries_zip),
        ("OpenStreetMap archive", osm_zip),
    ):
        if not Path(path).is_file():
            raise FileNotFoundError(f"{label} not found: {path}")

    boundary = read_mangochi_boundary(boundaries_zip)
    villages = load_villages(osm_zip, boundary)
    schools = load_schools(osm_zip, boundary)
    if not villages:
        raise ValueError("No named OSM villages or hamlets were found in Mangochi")
    routes, clipped_edges, nodes, edges, source_crs, road_lines = create_network(
        roads_zip, boundary, villages, schools
    )

    school_rows = [
        (
            school["id"],
            school["name"],
            "School",
            None,
            SOURCE_LABEL,
            f"OpenStreetMap school feature; OSM ID {school['osm_id']}. Coverage may be incomplete.",
            school["longitude"],
            school["latitude"],
        )
        for school in schools
    ]
    village_rows = [
        (
            village["id"],
            village["osm_id"],
            village["name"],
            village["type"],
            village["longitude"],
            village["latitude"],
        )
        for village in villages
    ]
    route_rows = []
    for result in routes:
        village = result["village"]
        school = result["school"]
        route_wkb = None
        if result["route"]:
            coordinates = [tuple(c) for c in result["route"]["coordinates"]]
            if len(coordinates) == 1:  # village and school share a location
                coordinates = coordinates * 2
            route_wkb = LineString(coordinates).wkb
        route_rows.append((
            village["id"],
            school["id"] if school else None,
            school["name"] if school else None,
            round(result["distance_m"], 1) if result["distance_m"] is not None else None,
            result["status"],
            route_wkb,
        ))

    metadata = {
        "prepared_at": datetime.now(timezone.utc).isoformat(),
        "road_source": str(Path(roads_zip).resolve()),
        "boundary_source": str(Path(boundaries_zip).resolve()),
        "settlement_and_school_source": str(Path(osm_zip).resolve()),
        "road_crs_used": f"{source_crs} (read from roads_lines.prj); lengths calculated in {METRIC_CRS}",
        "storage_crs": "EPSG:4326 in PostGIS; metre distances in the API use geography casts",
        "villages": str(len(villages)),
        "schools": str(len(schools)),
        "routed_villages": str(sum(result["route"] is not None for result in routes)),
        "unrouted_villages": str(sum(result["route"] is None for result in routes)),
        "noded_road_segments": str(clipped_edges),
        "graph_nodes": str(nodes),
        "graph_edges": str(edges),
        "route_method": "Shortest network distance by road length, including straight-line access connectors; straight-line nearest-school fallback where no connected road route exists",
    }

    boundary_wkb = boundary.wkb
    with cursor() as cur:
        # Children first, because of the foreign keys
        for table in (
            "analysis_results", "village_routes", "villages", "schools",
            "routing_metadata", "roads", "district_boundary",
        ):
            cur.execute(f"DELETE FROM {table}")

        cur.execute(
            """
            INSERT INTO district_boundary (name, geom)
            VALUES ('Mangochi', ST_Multi(ST_Force2D(ST_GeomFromWKB(%s, 4326))))
            """,
            (boundary_wkb,),
        )
        insert_many(
            cur,
            "INSERT INTO roads (geom) VALUES",
            "(ST_Force2D(ST_GeomFromWKB(%s, 4326)))",
            [(line.wkb,) for line in road_lines],
        )
        insert_many(
            cur,
            "INSERT INTO schools "
            "(school_id, school_name, school_type, locality, source, description, geom) VALUES",
            "(%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
            school_rows,
        )
        # Explicit ids were inserted, so move the identity sequence past them
        cur.execute(
            """
            SELECT setval(pg_get_serial_sequence('schools', 'school_id'),
                          (SELECT COALESCE(MAX(school_id), 1) FROM schools))
            """
        )
        insert_many(
            cur,
            "INSERT INTO villages "
            "(village_id, osm_id, village_name, village_type, geom) VALUES",
            "(%s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
            village_rows,
        )
        insert_many(
            cur,
            "INSERT INTO village_routes "
            "(village_id, nearest_school_id, nearest_school_name, distance_m, "
            "route_status, route_geom) VALUES",
            "(%s, %s, %s, %s, %s, ST_GeomFromWKB(%s, 4326))",
            route_rows,
            chunk=200,
        )
        insert_many(
            cur,
            "INSERT INTO routing_metadata (key, value) VALUES",
            "(%s, %s)",
            list(metadata.items()),
        )
        refresh_analysis(cur)
    analyze_database()

    print(
        f"Prepared {len(villages)} villages, {len(schools)} mapped schools, "
        f"{metadata['routed_villages']} road routes and "
        f"{metadata['unrouted_villages']} straight-line fallbacks; database: {describe_target()}"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Prepare Mangochi village-to-nearest-school road routes."
    )
    parser.add_argument("--roads-zip", required=True, help="ZIP containing roads_lines.shp")
    parser.add_argument("--admin-zip", required=True, help="ZIP containing mwi_admin2.shp")
    parser.add_argument("--osm-zip", required=True, help="Geofabrik Malawi shapefile ZIP")
    args = parser.parse_args()
    prepare(args.roads_zip, args.admin_zip, args.osm_zip)


if __name__ == "__main__":
    main()
