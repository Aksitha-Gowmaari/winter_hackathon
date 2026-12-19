
"""
MistMap - Combine historical weather and air-quality datasets.

Joins records using hourly UTC timestamps while preserving
the original coordinates of both model grids.
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd


DATA_DIR = Path(__file__).resolve().parent

WEATHER_FILE = (
    DATA_DIR / "raw" /
    "weather_28.6139_77.2090_2024-01-01_2024-01-03.csv"
)

AIR_QUALITY_FILE = (
    DATA_DIR / "raw" /
    "air_quality_28.6139_77.209_2024-01-01_2024-01-03.csv"
)

OUTPUT_DIR = DATA_DIR / "processed"

OUTPUT_FILE = OUTPUT_DIR / "weather_air_quality_delhi.csv"


def calculate_distance_km(lat1, lon1, lat2, lon2):
    """Calculate distance between two coordinate sets."""

    lat1 = np.radians(lat1)
    lon1 = np.radians(lon1)
    lat2 = np.radians(lat2)
    lon2 = np.radians(lon2)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        np.sin(dlat / 2) ** 2
        + np.cos(lat1) * np.cos(lat2)
        * np.sin(dlon / 2) ** 2
    )

    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def merge_datasets():
    logging.info("Loading weather and air-quality datasets...")

    if not WEATHER_FILE.exists():
        raise FileNotFoundError(f"Weather file not found: {WEATHER_FILE}")

    if not AIR_QUALITY_FILE.exists():
        raise FileNotFoundError(
            f"Air-quality file not found: {AIR_QUALITY_FILE}"
        )

    weather = pd.read_csv(WEATHER_FILE)
    air_quality = pd.read_csv(AIR_QUALITY_FILE)

    if weather["time_utc"].duplicated().any():
        raise ValueError("Weather dataset contains duplicate timestamps.")

    if air_quality["time_utc"].duplicated().any():
        raise ValueError(
            "Air-quality dataset contains duplicate timestamps."
        )

    weather = weather.rename(
        columns={
            "latitude": "weather_latitude",
            "longitude": "weather_longitude",
        }
    )

    air_quality = air_quality.rename(
        columns={
            "latitude": "air_quality_latitude",
            "longitude": "air_quality_longitude",
        }
    )

    logging.info("Merging datasets using UTC timestamps...")

    merged = pd.merge(
        weather,
        air_quality,
        on="time_utc",
        how="inner",
        validate="one_to_one",
    )

    if merged.empty:
        raise ValueError("No matching timestamps found.")

    if len(merged) != len(weather) or len(merged) != len(air_quality):
        raise ValueError(
            "Not all records matched. Check timestamp coverage."
        )

    merged["grid_distance_km"] = calculate_distance_km(
        merged["weather_latitude"],
        merged["weather_longitude"],
        merged["air_quality_latitude"],
        merged["air_quality_longitude"],
    ).round(3)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    merged.to_csv(OUTPUT_FILE, index=False)

    logging.info("Successfully merged %s records.", len(merged))
    logging.info("Output saved to: %s", OUTPUT_FILE)
    logging.info(
        "Average grid separation: %.3f km",
        merged["grid_distance_km"].mean(),
    )

    return merged


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        result = merge_datasets()

        print("\nCombined dataset shape:", result.shape)
        print("\nColumns:")
        print(result.columns.tolist())

        print("\nFirst 5 records:")
        print(result.head().to_string())

        print("\nMissing values:")
        print(result.isnull().sum())

    except (FileNotFoundError, ValueError, KeyError) as exc:
        logging.error("%s", exc)
        raise SystemExit(1)
