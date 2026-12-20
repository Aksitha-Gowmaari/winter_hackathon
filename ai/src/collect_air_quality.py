
import os
import sys
import time
import getpass
from datetime import datetime, timezone

import requests
import pandas as pd

# ==========================================
# FOGSHIELD AI - AIR QUALITY DATA COLLECTOR
# ==========================================

BASE_URL = "https://api.openaq.org/v3"

# Chennai city coordinates
CHENNAI_LAT = 13.0827
CHENNAI_LON = 80.2707

# Search radius in metres
SEARCH_RADIUS = 50000

OUTPUT_DIR = "data"
OUTPUT_FILE = os.path.join(
    OUTPUT_DIR, "chennai_air_quality.csv"
)

os.makedirs(OUTPUT_DIR, exist_ok=True)

PARAMETERS = {
    "pm25": "pm25",
    "pm10": "pm10",
    "no2": "no2",
    "so2": "so2",
    "o3": "o3",
    "co": "co"
}


def get_api_key():
    key = os.getenv("OPENAQ_API_KEY")

    if not key:
        key = getpass.getpass("Enter your OpenAQ API key: ")

    if not key.strip():
        raise ValueError("OpenAQ API key is required.")

    return key.strip()


def api_get(endpoint, api_key, params=None):
    url = f"{BASE_URL}{endpoint}"

    headers = {
        "X-API-Key": api_key,
        "Accept": "application/json"
    }

    for attempt in range(3):
        try:
            response = requests.get(
                url,
                headers=headers,
                params=params,
                timeout=30
            )

            if response.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue

            response.raise_for_status()
            return response.json()

        except requests.RequestException as error:
            if attempt == 2:
                print(f"API request failed: {error}")
                return None

            time.sleep(2)

    return None
def get_nearby_locations(api_key):
    print("\nFinding air quality stations near Chennai...")

    data = api_get(
        "/locations",
        api_key,
        params={
            "coordinates": "13.0827,80.2707",
            "radius": 25000,
            "limit": 1000,
            "page": 1
        }
    )

    if not data:
        return []

    locations = data.get("results", [])

    print(f"Stations found: {len(locations)}")

    return locations



def get_sensor_information(location, api_key):
    sensors = location.get("sensors", [])

    # Fetch sensor information separately if not included
    if not sensors:
        location_id = location.get("id")

        if location_id is None:
            return []

        data = api_get(
            f"/locations/{location_id}/sensors",
            api_key
        )

        if data:
            sensors = data.get("results", [])

    return sensors


def get_latest_measurements(location, sensors, api_key):
    location_id = location.get("id")

    if location_id is None:
        return []

    data = api_get(
        f"/locations/{location_id}/latest",
        api_key,
        params={"limit": 1000, "page": 1}
    )

    if not data:
        return []

    sensor_lookup = {}

    for sensor in sensors:
        sensor_id = sensor.get("id")

        parameter = sensor.get("parameter", {})

        if sensor_id is None:
            continue

        sensor_lookup[sensor_id] = {
            "parameter": parameter.get("name", "unknown"),
            "unit": parameter.get("units", "")
        }

    station_name = location.get("name", "Unknown")

    coordinates = location.get("coordinates") or {}

    latitude = coordinates.get("latitude")
    longitude = coordinates.get("longitude")

    records = []

    for measurement in data.get("results", []):

        sensor_id = measurement.get("sensorsId")

        sensor_info = sensor_lookup.get(
            sensor_id, {}
        )

        parameter = sensor_info.get(
            "parameter", "unknown"
        )

        if parameter.lower() not in PARAMETERS:
            continue

        datetime_info = measurement.get("datetime") or {}

        records.append({
            "station": station_name,
            "location_id": location_id,
            "sensor_id": sensor_id,
            "latitude": latitude,
            "longitude": longitude,
            "parameter": parameter.lower(),
            "value": measurement.get("value"),
            "unit": sensor_info.get("unit", ""),
            "datetime": datetime_info.get("utc"),
            "collected_at": datetime.now(
                timezone.utc
            ).isoformat()
        })

    return records


def main():
    print("=" * 55)
    print("FOGSHIELD AI - AIR QUALITY COLLECTOR")
    print("=" * 55)

    try:
        api_key = get_api_key()

        locations = get_nearby_locations(api_key)

        if not locations:
            print("No monitoring stations found.")
            return

        all_records = []

        for index, location in enumerate(locations, start=1):

            station_name = location.get(
                "name", "Unknown"
            )

            print(
                f"[{index}/{len(locations)}] "
                f"Collecting: {station_name}"
            )

            sensors = get_sensor_information(
                location, api_key
            )

            records = get_latest_measurements(
                location, sensors, api_key
            )

            all_records.extend(records)

            time.sleep(0.2)

        if not all_records:
            print("\nNo supported pollutant measurements found.")
            return

        df = pd.DataFrame(all_records)

        df = df.drop_duplicates(
            subset=["sensor_id", "datetime"],
            keep="last"
        )

        df = df.sort_values(
            by=["station", "datetime"]
        )

        df.to_csv(
            OUTPUT_FILE,
            index=False
        )

        print("\n" + "=" * 55)
        print("AIR QUALITY DATA COLLECTION COMPLETED")
        print("=" * 55)

        print(f"Total stations checked: {len(locations)}")
        print(f"Total readings saved: {len(df)}")
        print(f"Unique sensors: {df['sensor_id'].nunique()}")
        print(f"Parameters collected: {df['parameter'].nunique()}")

        print("\nPollutant distribution:")
        print(df["parameter"].value_counts().to_string())

        print(f"\nSaved file: {OUTPUT_FILE}")

        print("\nData preview:")
        print(df.head(10).to_string(index=False))

    except KeyboardInterrupt:
        print("\nCollection stopped by user.")

    except Exception as error:
        print(f"\nERROR: {error}")
        sys.exit(1)


if __name__ == "__main__":
    main()
