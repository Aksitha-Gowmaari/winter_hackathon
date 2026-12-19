
"""
MistMap - India-wide geographical grid generator.

Creates a regular latitude/longitude grid and retains cells whose
centres fall inside the supplied India boundary.

This produces geographical grid cells only. It does not predict fog risk.
"""

import argparse
import json
import logging
from pathlib import Path

from shapely.geometry import Point, box, shape
from shapely.ops import unary_union


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_BOUNDARY = (
    PROJECT_ROOT / "ai" / "data" / "boundaries" / "india_boundary.geojson"
)

DEFAULT_OUTPUT = (
    PROJECT_ROOT / "ai" / "data" / "processed" / "india_grid.geojson"
)

LOGGER = logging.getLogger("mistmap.grid")


def load_boundary(path: Path):
    """Load and validate the India boundary GeoJSON."""

    if not path.exists():
        raise FileNotFoundError(f"Boundary file not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if data.get("type") == "FeatureCollection":
        geometries = [
            shape(feature["geometry"])
            for feature in data.get("features", [])
            if feature.get("geometry")
        ]
    elif data.get("type") == "Feature":
        geometries = [shape(data["geometry"])]
    else:
        geometries = [shape(data)]

    if not geometries:
        raise ValueError("No boundary geometries found.")

    boundary = unary_union(geometries)

    if boundary.is_empty:
        raise ValueError("Boundary geometry is empty.")

    if not boundary.is_valid:
        raise ValueError("Boundary geometry is invalid.")

    if boundary.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError(
            f"Unsupported boundary geometry: {boundary.geom_type}"
        )

    return boundary


def generate_grid(boundary, spacing: float):
    """Generate grid squares whose centres fall inside the boundary."""

    if not 0 < spacing <= 1:
        raise ValueError("Grid spacing must be greater than 0 and at most 1.")

    min_lon, min_lat, max_lon, max_lat = boundary.bounds

    features = []
    cell_number = 1

    lat = min_lat

    while lat < max_lat:
        lon = min_lon

        while lon < max_lon:
            centre_lon = lon + spacing / 2
            centre_lat = lat + spacing / 2

            centre = Point(centre_lon, centre_lat)

            if boundary.covers(centre):
                polygon = box(
                    lon,
                    lat,
                    lon + spacing,
                    lat + spacing,
                )

                feature = {
                    "type": "Feature",
                    "properties": {
                        "cellId": f"IN-{cell_number:06d}",
                        "centerLat": round(centre_lat, 6),
                        "centerLon": round(centre_lon, 6),
                        "gridSpacingDegrees": spacing,
                        "dataStatus": "GEOGRAPHICAL_GRID_ONLY",
                        "riskScore": None,
                        "riskCategory": None,
                        "isDemo": False,
                    },
                    "geometry": polygon.__geo_interface__,
                }

                features.append(feature)
                cell_number += 1

            lon += spacing

        lat += spacing

    return features


def main():
    parser = argparse.ArgumentParser(
        description="Generate a geographical grid across India."
    )

    parser.add_argument(
        "--boundary",
        type=Path,
        default=DEFAULT_BOUNDARY,
        help="Path to India boundary GeoJSON.",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output GeoJSON path.",
    )

    parser.add_argument(
        "--spacing",
        type=float,
        default=0.25,
        help="Grid spacing in degrees. Default: 0.25.",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    LOGGER.info("Loading India boundary: %s", args.boundary)

    boundary = load_boundary(args.boundary)

    LOGGER.info("Boundary loaded successfully.")

    features = generate_grid(boundary, args.spacing)

    if not features:
        raise RuntimeError("No grid cells were generated.")

    output_data = {
        "type": "FeatureCollection",
        "name": "MistMap India Geographical Grid",
        "metadata": {
            "country": "India",
            "grid_spacing_degrees": args.spacing,
            "cell_count": len(features),
            "boundary_file": args.boundary.name,
            "purpose": "Geographical grid; not fog-risk predictions.",
        },
        "features": features,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)

    with args.output.open("w", encoding="utf-8") as file:
        json.dump(output_data, file, indent=2)

    LOGGER.info("Grid generation completed.")
    LOGGER.info("Generated cells: %s", len(features))
    LOGGER.info("Output: %s", args.output)


if __name__ == "__main__":
    main()
