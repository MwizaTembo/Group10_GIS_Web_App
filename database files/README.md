# Mangochi primary school access and flood proximity: database

## Question
Which areas of Mangochi are within 3 km of a school identified as primary, and which of those
schools are in or near modelled river flood areas?

## Requirements
PostgreSQL 19 (used for this project) with PostGIS, and QGIS to prepare the data.

## Data sources

Boundaries: https://data.humdata.org/dataset/cod-ab-mwi 
Education facilities: OpenStreetMap export. © OpenStreetMap contributors
Modelled 100-year river flood: https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/ | | |

## Methods
- 3 km buffers around primary school records, overlaid with administrative level 3 areas (`ta_area_coverage`)
- Distance from each primary school record to the nearest modelled flood area (`school_flood_risk`)

## Results
36 records identified as primary by name, in Mangochi and up to 5 km outside it.

| Distance from modelled flood area | Records |
|---|---|
| Inside | 1 |
| Outside, within 500 m | 2 |
| Over 500 m, up to 1 km | 3 |
| Over 1 km | 30 |

3 km land coverage, excluding Mangochi Town (100%), Lake Malombe and Lake Malawi National Park,
ranged from 0% to 29.6% across the other administrative level 3 records.

## Limitations
- Of 329 records, 36 were identified as primary, 36 as secondary and 257 had unknown level.
  Unknown records are excluded, so coverage does not show all primary school access.
- One likely duplicate (Mpale, 24 m apart) was removed. Other duplicates may remain.
- About 599 km² (9.4%) of the district is not covered by any administrative level 3 record
  and is excluded from area coverage. This is "no data", not 0% coverage.
- The 3 km, 500 m and 1 km thresholds are assumptions.
- Distances are straight-line, not walking routes. Coverage measures land area, not people.
- The flood layer is modelled river flood hazard, not an observed or official hazard map.
  It should not be taken to cover lake-level or flash flooding. Areas without it are not proven safe.
- The March 2019 flood file was not used: within Mangochi it was mostly one shape matching Lake Malombe,
  and it covered only the southern part of the district.
- Population data was not used.
