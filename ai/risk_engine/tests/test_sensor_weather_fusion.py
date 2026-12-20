
import pytest

from ai.risk_engine.sensor_weather_fusion import fuse_sensor_weather


SENSOR = {
    "temperature_c": 8.0,
    "relative_humidity_pct": 96.0,
    "wind_speed_mps": 0.5,
    "pressure_hpa": 1012.0,
    "pm25_ug_m3": 85.0,
}

FORECAST = {
    "temperature_c": 10.0,
    "relative_humidity_pct": 90.0,
    "wind_speed_mps": 2.0,
    "pressure_hpa": 1014.0,
    "pm25_ug_m3": 80.0,
}


def test_weighted_sensor_forecast_fusion():
    result = fuse_sensor_weather(SENSOR, FORECAST)

    assert result["fused_readings"]["temperature_c"] == pytest.approx(8.6)
    assert result["fusion"]["sensor_weight"] == 0.7
    assert result["fusion"]["forecast_weight"] == pytest.approx(0.3)


def test_sensor_only_fusion():
    result = fuse_sensor_weather(SENSOR, None)

    assert result["fused_readings"]["temperature_c"] == 8.0


def test_forecast_only_fusion():
    result = fuse_sensor_weather(None, FORECAST)

    assert result["fused_readings"]["temperature_c"] == 10.0


def test_missing_both_sources_is_rejected():
    with pytest.raises(ValueError):
        fuse_sensor_weather(None, None)


def test_invalid_weight_is_rejected():
    with pytest.raises(ValueError):
        fuse_sensor_weather(SENSOR, FORECAST, sensor_weight=1.5)


def test_missing_feature_from_both_sources_is_rejected():
    incomplete_sensor = SENSOR.copy()
    incomplete_forecast = FORECAST.copy()

    incomplete_sensor.pop("pm25_ug_m3")
    incomplete_forecast.pop("pm25_ug_m3")

    with pytest.raises(ValueError):
        fuse_sensor_weather(
            incomplete_sensor,
            incomplete_forecast
        )
