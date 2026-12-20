
"""
MistMap - IoT Sensor Simulator

Generates simulated weather sensor readings and
sends them to the MistMap anomaly detection API.
"""

import argparse
import json
import random
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError


def generate_reading():
    """Generate one realistic winter weather sensor reading."""

    return [
        round(random.gauss(8.0, 0.5), 2),       # Temperature °C
        round(random.gauss(90.0, 2.0), 2),      # Humidity %
        round(max(0, random.gauss(1.1, 0.2)), 2),  # Wind m/s
        round(random.gauss(1012.0, 1.5), 2),    # Pressure hPa
        round(max(0, random.gauss(38.0, 5.0)), 2),  # PM2.5
    ]


def generate_baseline(count=30):
    """Generate historical readings for anomaly detector training."""
    return [generate_reading() for _ in range(count)]


def send_readings(api_url, baseline, readings):
    """Send sensor data to the MistMap backend."""

    payload = {
        "baseline_readings": baseline,
        "readings": readings,
    }

    request = Request(
        api_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))

        print("\nMISTMAP IOT SENSOR RESULTS")
        print("-" * 40)

        for index, item in enumerate(result["results"], start=1):
            print(f"Sensor reading {index}:")
            print(f"Status: {item['status']}")
            print(f"Anomaly score: {item['anomaly_score']}")
            print(f"Detection: {item['detection_method']}")
            print()

        return result

    except HTTPError as error:
        print("API returned HTTP error:", error.code)
        print(error.read().decode("utf-8"))
    except URLError as error:
        print("Could not connect to MistMap backend:", error.reason)

    return None


def main():
    parser = argparse.ArgumentParser(
        description="MistMap IoT sensor simulator"
    )

    parser.add_argument(
        "--anomaly",
        action="store_true",
        help="Include one abnormal sensor reading",
    )

    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000/api/sensors/anomaly",
        help="MistMap sensor API URL",
    )

    args = parser.parse_args()

    baseline = generate_baseline()

    readings = [
        generate_reading(),
        generate_reading(),
    ]

    if args.anomaly:
        readings.append([150.0, 10.0, 80.0, 500.0, 900.0])

    print("Generated baseline readings:", len(baseline))
    print("New sensor readings:", len(readings))

    send_readings(args.url, baseline, readings)


if __name__ == "__main__":
    main()
