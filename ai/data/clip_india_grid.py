import json
from pathlib import Path

from shapely.geometry import shape, mapping

ROOT = Path(__file__).resolve().parents[1]

BOUNDARY_FILE = ROOT / "data" / "boundaries" / "india_boundary_pispace.geojson"
GRID_FILE = ROOT / "data" / "processed" / "india_grid.geojson"
OUTPUT_FILE = ROOT / "data" / "processed" / "india_grid_clipped.geojson"

def main():
    with BOUNDARY_FILE.open(encoding="utf-8") as f:
        boundary_data = json.load(f)

    with GRID_FILE.open(encoding="utf-8") as f:
        grid_data = json.load(f)

    boundary_feature = boundary_data["features"][0]
    properties = boundary_feature.get("properties", {})

    if properties.get("iso_a3") != "IND":
        raise ValueError("Boundary is not identified as India (IND).")

    boundary = shape(boundary_feature["geometry"])

    if not boundary.is_valid:
        raise ValueError("India boundary geometry is invalid.")

    clipped_features = []
    skipped = 0

    for feature in grid_data["features"]:
        cell_geometry = shape(feature["geometry"])
        clipped_geometry = cell_geometry.intersection(boundary)

        if clipped_geometry.is_empty:
            skipped += 1
            continue

        if clipped_geometry.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError(
                f"Unexpected geometry for cell "
                f"{feature['properties'].get('cellId')}: "
                f"{clipped_geometry.geom_type}"
            )

        if not clipped_geometry.is_valid:
            raise ValueError(
                f"Invalid clipped geometry for cell "
                f"{feature['properties'].get('cellId')}"
            )

        clipped_features.append({
            "type": "Feature",
            "properties": feature["properties"],
            "geometry": mapping(clipped_geometry),
        })

    result = {
        "type": "FeatureCollection",
        "name": "MistMap India Grid - Boundary Clipped",
        "features": clipped_features,
    }

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))

    ids = [f["properties"]["cellId"] for f in clipped_features]

    print("Boundary clipping completed.")
    print("Original grid cells:", len(grid_data["features"]))
    print("Retained cells:", len(clipped_features))
    print("Skipped empty cells:", skipped)
    print("Unique cell IDs:", len(set(ids)))
    print("Output file:", OUTPUT_FILE)
    print("Output size (MB):", round(OUTPUT_FILE.stat().st_size / (1024 * 1024), 2))

if __name__ == "__main__":
    main()
