
"""
MistMap - Physics-informed weather feature engineering.

Converts raw weather and IoT sensor readings into features
that help the fog and winter-risk prediction models.
"""

import math
from typing import Any, Dict, Optional

def _number(
    data: Dict[str, Any],
    key: str,
    required: bool = True
) -> Optional[float]:
    """Read and validate a numeric sensor value."""

    value = data.get(key)

    if value is None:
        if required:
            raise ValueError(f"Missing required sensor value: {key}")
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a valid number.")

    if not math.isfinite(result):
        raise ValueError(f"{key} must be finite.")

    return result

def calculate_dew_point(
    temperature_c: float,
    humidity_pct: float
) -> float:
    """Calculate dew point using the Magnus approximation."""

    if not 0 < humidity_pct <= 100:
        raise ValueError("Humidity must be greater than 0 and at most 100.")

    a = 17.625
    b = 243.04

    gamma = (
        math.log(humidity_pct / 100.0)
        + (a * temperature_c) / (b + temperature_c)
    )

    return (b * gamma) / (a - gamma)

def extract_physics_features(
    readings: Dict[str, Any]
) -> Dict[str, Optional[float]]:
    """
    Extract physics-informed features from weather readings.

    Required inputs:
        temperature_c
        relative_humidity_pct
        wind_speed_mps
        pressure_hpa
        pm25_ug_m3

    Optional inputs:
        dew_point_c
        previous_temperature_c
        hours_since_previous
        pressure_3h_ago_hpa
    """

    if not isinstance(readings, dict):
        raise TypeError("Readings must be provided as a dictionary.")

    temperature = _number(readings, "temperature_c")
    humidity = _number(readings, "relative_humidity_pct")
    wind = _number(readings, "wind_speed_mps")
    pressure = _number(readings, "pressure_hpa")
    pm25 = _number(readings, "pm25_ug_m3")

    if not 0 <= humidity <= 100:
        raise ValueError("Humidity must be between 0 and 100.")

    if wind < 0:
        raise ValueError("Wind speed cannot be negative.")

    if pressure <= 0:
        raise ValueError("Pressure must be greater than zero.")

    if pm25 < 0:
        raise ValueError("PM2.5 cannot be negative.")

    dew_point = _number(
        readings, "dew_point_c", required=False
    )

    if dew_point is None:
        if humidity == 0:
            dew_point = None
        else:
            dew_point = calculate_dew_point(
                temperature, humidity
            )

    if dew_point is not None and dew_point > temperature + 0.1:
        raise ValueError("Dew point cannot exceed air temperature.")

    # Temperature-dew-point gap:
    # A smaller gap indicates air closer to saturation.
    dew_point_gap = (
        temperature - dew_point
        if dew_point is not None else None
    )

    # Calm wind indicator.
    near_zero_wind = 1.0 if wind <= 1.0 else 0.0

    # Cooling rate: positive means temperature is decreasing.
    previous_temperature = _number(
        readings, "previous_temperature_c", required=False
    )

    elapsed_hours = _number(
        readings, "hours_since_previous", required=False
    )

    if (previous_temperature is None) != (elapsed_hours is None):
        raise ValueError(
            "Provide both previous_temperature_c and "
            "hours_since_previous, or neither."
        )

    cooling_rate = None

    if previous_temperature is not None:
        if elapsed_hours <= 0:
            raise ValueError("Elapsed hours must be greater than zero.")

        cooling_rate = (
            previous_temperature - temperature
        ) / elapsed_hours

    # Pressure change over the previous three hours.
    pressure_3h_ago = _number(
        readings, "pressure_3h_ago_hpa", required=False
    )

    pressure_change_3h = (
        pressure - pressure_3h_ago
        if pressure_3h_ago is not None else None
    )

    return {
        "temperature_c": temperature,
        "dew_point_c": dew_point,
        "temperature_dewpoint_gap_c": dew_point_gap,
        "humidity_pct": humidity,
        "wind_speed_mps": wind,
        "near_zero_wind": near_zero_wind,
        "cooling_rate_c_per_hour": cooling_rate,
        "pressure_hpa": pressure,
        "pressure_change_3h_hpa": pressure_change_3h,
        "pm25_ug_m3": pm25,
    }

if __name__ == "__main__":
    # Sample sensor readings for testing.
    sample_readings = {
        "temperature_c": 8.0,
        "relative_humidity_pct": 96.0,
        "wind_speed_mps": 0.5,
        "pressure_hpa": 1012.0,
        "pm25_ug_m3": 85.0,
        "previous_temperature_c": 10.0,
        "hours_since_previous": 2.0,
        "pressure_3h_ago_hpa": 1014.0,
    }

    features = extract_physics_features(sample_readings)

    print("\nMISTMAP PHYSICS FEATURES")
    print("-" * 40)

    for name, value in features.items():
        print(f"{name}: {value}")

    print("\nFeature extraction completed successfully!")
