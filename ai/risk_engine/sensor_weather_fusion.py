
"""
MistMap - Sensor and weather forecast fusion.

Combines IoT sensor observations and weather forecast
values using a configurable weighted average.
"""

import math
from typing import Any, Dict, Optional

from ai.risk_engine.physics_features import extract_physics_features


FEATURES = (
    "temperature_c",
    "relative_humidity_pct",
    "wind_speed_mps",
    "pressure_hpa",
    "pm25_ug_m3",
)


def fuse_sensor_weather(
    sensor_readings: Optional[Dict[str, Any]],
    forecast_readings: Optional[Dict[str, Any]],
    sensor_weight: float = 0.7,
) -> Dict[str, Any]:
    """Fuse sensor and forecast readings and calculate physics features."""

    if sensor_readings is None and forecast_readings is None:
        raise ValueError("Provide sensor readings or forecast readings.")

    if sensor_readings is not None and not isinstance(sensor_readings, dict):
        raise TypeError("Sensor readings must be a dictionary.")

    if forecast_readings is not None and not isinstance(forecast_readings, dict):
        raise TypeError("Forecast readings must be a dictionary.")

    if not math.isfinite(sensor_weight) or not 0 <= sensor_weight <= 1:
        raise ValueError("sensor_weight must be between 0 and 1.")

    fused = {}

    for feature in FEATURES:
        sensor_value = (
            sensor_readings.get(feature)
            if sensor_readings is not None else None
        )
        forecast_value = (
            forecast_readings.get(feature)
            if forecast_readings is not None else None
        )

        if sensor_value is not None:
            sensor_value = float(sensor_value)
            if not math.isfinite(sensor_value):
                raise ValueError(f"Invalid sensor value: {feature}")

        if forecast_value is not None:
            forecast_value = float(forecast_value)
            if not math.isfinite(forecast_value):
                raise ValueError(f"Invalid forecast value: {feature}")

        if sensor_value is not None and forecast_value is not None:
            fused[feature] = (
                sensor_weight * sensor_value
                + (1 - sensor_weight) * forecast_value
            )
        elif sensor_value is not None:
            fused[feature] = sensor_value
        elif forecast_value is not None:
            fused[feature] = forecast_value
        else:
            raise ValueError(f"Missing both sources for {feature}.")

    # Validate fused readings and calculate physics features.
    features = extract_physics_features(fused)

    return {
        "fused_readings": fused,
        "features": features,
        "fusion": {
            "method": "weighted_average",
            "sensor_weight": sensor_weight,
            "forecast_weight": 1 - sensor_weight,
        },
    }
