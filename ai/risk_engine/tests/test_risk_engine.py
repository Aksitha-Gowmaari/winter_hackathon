
import pytest

from ai.risk_engine.physics_features import (
    calculate_dew_point,
    extract_physics_features,
)

from ai.risk_engine.sensor_anomaly import SensorAnomalyDetector


def sample_readings():
    return {
        "temperature_c": 8.0,
        "relative_humidity_pct": 96.0,
        "wind_speed_mps": 0.5,
        "pressure_hpa": 1012.0,
        "pm25_ug_m3": 85.0,
        "previous_temperature_c": 10.0,
        "hours_since_previous": 2.0,
        "pressure_3h_ago_hpa": 1014.0,
    }


# PHYSICS FEATURE TESTS

def test_dew_point_calculation():
    dew_point = calculate_dew_point(8.0, 96.0)
    assert dew_point == pytest.approx(7.4, abs=0.1)


def test_physics_feature_extraction():
    features = extract_physics_features(sample_readings())

    assert features["temperature_c"] == 8.0
    assert features["humidity_pct"] == 96.0
    assert features["near_zero_wind"] == 1.0
    assert features["cooling_rate_c_per_hour"] == 1.0
    assert features["pressure_change_3h_hpa"] == -2.0


def test_missing_required_reading():
    readings = sample_readings()
    del readings["temperature_c"]

    with pytest.raises(ValueError):
        extract_physics_features(readings)


def test_invalid_humidity():
    readings = sample_readings()
    readings["relative_humidity_pct"] = 120

    with pytest.raises(ValueError):
        extract_physics_features(readings)


def test_negative_wind_speed():
    readings = sample_readings()
    readings["wind_speed_mps"] = -5

    with pytest.raises(ValueError):
        extract_physics_features(readings)


def test_negative_pm25():
    readings = sample_readings()
    readings["pm25_ug_m3"] = -10

    with pytest.raises(ValueError):
        extract_physics_features(readings)


def test_dew_point_cannot_exceed_temperature():
    readings = sample_readings()
    readings["dew_point_c"] = 12.0

    with pytest.raises(ValueError):
        extract_physics_features(readings)


def test_previous_temperature_requires_elapsed_time():
    readings = sample_readings()
    del readings["hours_since_previous"]

    with pytest.raises(ValueError):
        extract_physics_features(readings)


# SENSOR ANOMALY DETECTION TESTS

def normal_sensor_data():
    return [
        [8.0, 90, 1.2, 1012, 35],
        [8.2, 91, 1.0, 1011, 38],
        [7.8, 89, 1.3, 1013, 32],
        [8.1, 92, 0.9, 1012, 40],
        [7.9, 90, 1.1, 1011, 36],
        [8.3, 93, 0.8, 1010, 42],
        [7.7, 88, 1.4, 1014, 30],
        [8.0, 91, 1.0, 1012, 37],
        [8.2, 90, 1.2, 1013, 34],
        [7.9, 92, 0.9, 1011, 39],
        [8.1, 89, 1.1, 1012, 33],
        [8.0, 90, 1.3, 1010, 41],
    ]


def test_anomaly_detector_training():
    detector = SensorAnomalyDetector()
    detector.fit(normal_sensor_data())

    assert detector.is_trained is True


def test_anomaly_detector_prediction():
    detector = SensorAnomalyDetector()
    detector.fit(normal_sensor_data())

    results = detector.predict([
        [8.0, 90, 1.0, 1012, 36],
        [150.0, 10, 80.0, 500, 900],
    ])

    assert len(results) == 2
    assert results[0]["status"] == "NORMAL"
    assert results[1]["status"] == "ANOMALY"


def test_prediction_before_training():
    detector = SensorAnomalyDetector()

    with pytest.raises(RuntimeError):
        detector.predict([[8.0, 90, 1.0, 1012, 36]])
