
import requests
import pandas as pd
from pathlib import Path

# FogShield AI - Historical Weather Collector

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

LATITUDE = 13.0827
LONGITUDE = 80.2707

START_DATE = "2020-01-01"
END_DATE = "2025-12-31"

URL = "https://archive-api.open-meteo.com/v1/archive"

params = {
    "latitude": LATITUDE,
    "longitude": LONGITUDE,
    "start_date": START_DATE,
    "end_date": END_DATE,
    "daily": [
        "temperature_2m_mean",
        "temperature_2m_min",
        "temperature_2m_max",
        "relative_humidity_2m_mean",
        "dew_point_2m_mean",
        "wind_speed_10m_mean",
        "surface_pressure_mean",
        "precipitation_sum"
    ],
    "wind_speed_unit": "ms",
    "timezone": "Asia/Kolkata"
}

print("Downloading historical Chennai weather data...")

response = requests.get(URL, params=params, timeout=120)
response.raise_for_status()

data = response.json()

df = pd.DataFrame(data["daily"])
df.rename(columns={"time": "date"}, inplace=True)

output_file = DATA_DIR / "chennai_weather.csv"
df.to_csv(output_file, index=False)

print("\nWeather data downloaded successfully!")
print("Rows:", len(df))
print("Columns:", list(df.columns))
print("Saved to:", output_file)
print(df.head())
