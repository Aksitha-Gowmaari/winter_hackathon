
"""
MistMap - Open-Meteo air-quality data downloader.

Downloads hourly CAMS-based air-quality data into a separate CSV.
"""

import argparse
import csv
import json
import logging
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

HOURLY_VARIABLES = [
    "pm2_5",
    "pm10",
    "carbon_monoxide",
    "nitrogen_dioxide",
    "sulphur_dioxide",
    "ozone",
    "aerosol_optical_depth",
    "us_aqi",
]

OUTPUT_DIR = Path(__file__).resolve().parent / "raw"


def fetch_air_quality(latitude, longitude, start_date, end_date):
    """Fetch hourly air-quality data for one location."""

    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)

    if not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90.")

    if not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180.")

    if end < start:
        raise ValueError("End date cannot be before start date.")

    if end > date.today():
        raise ValueError("Future dates cannot be requested as historical data.")

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": ",".join(HOURLY_VARIABLES),
        "start_date": start_date,
        "end_date": end_date,
        "timezone": "GMT",
        "domains": "cams_global",
    }

    request_url = API_URL + "?" + urlencode(params)
    request = Request(
        request_url,
        headers={"User-Agent": "MistMap-AI/1.0"},
    )

    logging.info("Requesting Open-Meteo air-quality data...")
    logging.info("Coordinates: %s, %s", latitude, longitude)
    logging.info("Date range: %s to %s", start_date, end_date)

    try:
        with urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))

    except HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Air-quality API returned HTTP {exc.code}: {details}"
        ) from exc

    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Network error: {exc}") from exc

    if payload.get("error"):
        raise RuntimeError(payload.get("reason", "API request failed."))

    hourly = payload.get("hourly")

    if not isinstance(hourly, dict) or "time" not in hourly:
        raise RuntimeError("API response does not contain hourly data.")

    times = hourly["time"]

    if not times:
        raise RuntimeError("API returned no hourly records.")

    for variable in HOURLY_VARIABLES:
        if variable not in hourly:
            raise RuntimeError(f"Missing API variable: {variable}")

        if len(hourly[variable]) != len(times):
            raise RuntimeError(
                f"Invalid data length for variable: {variable}"
            )

    records = []

    for index, timestamp in enumerate(times):
        record = {
            "time_utc": timestamp,
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
            "pm25_ug_m3": hourly["pm2_5"][index],
            "pm10_ug_m3": hourly["pm10"][index],
            "carbon_monoxide_ug_m3": hourly["carbon_monoxide"][index],
            "nitrogen_dioxide_ug_m3": hourly["nitrogen_dioxide"][index],
            "sulphur_dioxide_ug_m3": hourly["sulphur_dioxide"][index],
            "ozone_ug_m3": hourly["ozone"][index],
            "aerosol_optical_depth": hourly["aerosol_optical_depth"][index],
            "us_aqi": hourly["us_aqi"][index],
            "source": "open_meteo_air_quality",
            "source_model": "cams_global",
        }

        records.append(record)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_file = OUTPUT_DIR / (
        f"air_quality_{latitude}_{longitude}_"
        f"{start_date}_{end_date}.csv"
    )

    fieldnames = list(records[0].keys())

    with output_file.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    logging.info("Downloaded %s hourly records.", len(records))
    logging.info("Saved CSV: %s", output_file)

    return output_file


def main():
    parser = argparse.ArgumentParser(
        description="Download MistMap historical air-quality data."
    )

    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        fetch_air_quality(
            args.latitude,
            args.longitude,
            args.start_date,
            args.end_date,
        )
    except (ValueError, RuntimeError) as exc:
        logging.error("%s", exc)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
