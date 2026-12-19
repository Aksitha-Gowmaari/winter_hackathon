
"""
FogShield AI / MistMap
Historical weather ingestion using Open-Meteo Archive API.

Downloads hourly ERA5 historical weather for one coordinate
and saves normalized data as CSV.

No third-party Python package is required.
"""

import argparse
import csv
import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://archive-api.open-meteo.com/v1/archive"

HOURLY_VARIABLES = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "pressure_msl",
    "wind_speed_10m",
    "cloud_cover",
    "precipitation",
    "weather_code",
]

OUTPUT_COLUMNS = [
    "time_utc",
    "latitude",
    "longitude",
    "temperature_c",
    "relative_humidity_pct",
    "dew_point_c",
    "pressure_hpa",
    "wind_speed_mps",
    "cloud_cover_pct",
    "precipitation_mm",
    "weather_code",
    "source",
    "source_model",
]


logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)

logger = logging.getLogger(__name__)


def validate_inputs(latitude, longitude, start_date, end_date):
    """Validate coordinates and requested date range."""

    if not -90 <= latitude <= 90:
        raise ValueError("Latitude must be between -90 and 90.")

    if not -180 <= longitude <= 180:
        raise ValueError("Longitude must be between -180 and 180.")

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as exc:
        raise ValueError(
            "Dates must use YYYY-MM-DD format."
        ) from exc

    if start > end:
        raise ValueError("Start date cannot be after end date.")

    if end > date.today():
        raise ValueError("Historical end date cannot be in the future.")


def fetch_api_data(latitude, longitude, start_date, end_date):
    """Fetch historical hourly weather from Open-Meteo."""

    parameters = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": ",".join(HOURLY_VARIABLES),
        "models": "era5",
        "temperature_unit": "celsius",
        "wind_speed_unit": "ms",
        "timezone": "UTC",
    }

    url = API_URL + "?" + urlencode(parameters)

    request = Request(
        url,
        headers={"User-Agent": "FogShield-AI/1.0"},
    )

    try:
        with urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))

    except HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Open-Meteo HTTP error {exc.code}: {details}"
        ) from exc

    except URLError as exc:
        raise RuntimeError(
            f"Could not connect to Open-Meteo: {exc.reason}"
        ) from exc

    except TimeoutError as exc:
        raise RuntimeError(
            "Open-Meteo request timed out."
        ) from exc

    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected API response format.")

    if payload.get("error"):
        raise RuntimeError(
            payload.get("reason", "Open-Meteo returned an error.")
        )

    if "hourly" not in payload:
        raise RuntimeError("API response does not contain hourly data.")

    return payload


def convert_to_rows(payload):
    """Convert API response into normalized CSV rows."""

    hourly = payload["hourly"]

    if "time" not in hourly:
        raise RuntimeError("Hourly response does not contain timestamps.")

    timestamps = hourly["time"]
    expected_count = len(timestamps)

    if expected_count == 0:
        raise RuntimeError("No historical weather records were returned.")

    for variable in HOURLY_VARIABLES:
        if variable not in hourly:
            raise RuntimeError(
                f"API response is missing variable: {variable}"
            )

        if len(hourly[variable]) != expected_count:
            raise RuntimeError(
                f"Inconsistent record count for {variable}."
            )

    latitude = payload.get("latitude")
    longitude = payload.get("longitude")

    if latitude is None or longitude is None:
        raise RuntimeError("API response is missing coordinates.")

    rows = []

    for index, timestamp in enumerate(timestamps):
        rows.append({
            "time_utc": timestamp,
            "latitude": latitude,
            "longitude": longitude,
            "temperature_c": hourly["temperature_2m"][index],
            "relative_humidity_pct": hourly["relative_humidity_2m"][index],
            "dew_point_c": hourly["dew_point_2m"][index],
            "pressure_hpa": hourly["pressure_msl"][index],
            "wind_speed_mps": hourly["wind_speed_10m"][index],
            "cloud_cover_pct": hourly["cloud_cover"][index],
            "precipitation_mm": hourly["precipitation"][index],
            "weather_code": hourly["weather_code"][index],
            "source": "open_meteo_historical",
            "source_model": "era5",
        })

    return rows


def save_csv(rows, output_path):
    """Save normalized weather records to CSV."""

    if not rows:
        raise ValueError("Cannot save an empty dataset.")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as csv_file:

        writer = csv.DictWriter(
            csv_file,
            fieldnames=OUTPUT_COLUMNS,
        )

        writer.writeheader()
        writer.writerows(rows)

    return output_path.resolve()


def fetch_historical_weather(
    latitude,
    longitude,
    start_date,
    end_date,
    output_path=None,
):
    """Complete historical weather ingestion workflow."""

    validate_inputs(
        latitude,
        longitude,
        start_date,
        end_date,
    )

    logger.info("Requesting historical weather data...")
    logger.info("Coordinates: %s, %s", latitude, longitude)
    logger.info("Date range: %s to %s", start_date, end_date)

    payload = fetch_api_data(
        latitude,
        longitude,
        start_date,
        end_date,
    )

    rows = convert_to_rows(payload)

    if output_path is None:
        filename = (
            f"weather_{latitude:.4f}_{longitude:.4f}_"
            f"{start_date}_{end_date}.csv"
        )

        output_path = (
            Path(__file__).resolve().parent
            / "raw"
            / filename
        )

    saved_path = save_csv(rows, output_path)

    logger.info("Successfully downloaded %s records.", len(rows))
    logger.info("Saved CSV: %s", saved_path)

    return saved_path


def main():
    parser = argparse.ArgumentParser(
        description="Download Open-Meteo ERA5 historical weather."
    )

    parser.add_argument(
        "--latitude",
        type=float,
        required=True,
        help="Location latitude.",
    )

    parser.add_argument(
        "--longitude",
        type=float,
        required=True,
        help="Location longitude.",
    )

    parser.add_argument(
        "--start-date",
        required=True,
        help="Start date in YYYY-MM-DD format.",
    )

    parser.add_argument(
        "--end-date",
        required=True,
        help="End date in YYYY-MM-DD format.",
    )

    parser.add_argument(
        "--output",
        default=None,
        help="Optional output CSV path.",
    )

    args = parser.parse_args()

    try:
        fetch_historical_weather(
            latitude=args.latitude,
            longitude=args.longitude,
            start_date=args.start_date,
            end_date=args.end_date,
            output_path=args.output,
        )

    except (ValueError, RuntimeError) as exc:
        logger.error("%s", exc)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
