
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "backend": "running",
        "project": "MistMap"
    }


def test_home_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["project"] == "MistMap"
    assert response.json()["status"] == "online"


def test_prediction_endpoint():
    weather_data = {
        "temperature_c": 8.0,
        "relative_humidity_pct": 96.0,
        "wind_speed_mps": 0.5,
        "pressure_hpa": 1012.0,
        "pm25_ug_m3": 85.0,
        "previous_temperature_c": 10.0,
        "hours_since_previous": 2.0,
        "pressure_3h_ago_hpa": 1014.0
    }

    response = client.post("/api/predict", json=weather_data)

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "success"
    assert result["project"] == "MistMap"
    assert "features" in result
    assert "predictions" in result
    assert result["features"]["near_zero_wind"] == 1.0


def test_prediction_rejects_invalid_humidity():
    weather_data = {
        "temperature_c": 8.0,
        "relative_humidity_pct": 120.0,
        "wind_speed_mps": 0.5,
        "pressure_hpa": 1012.0,
        "pm25_ug_m3": 85.0
    }

    response = client.post("/api/predict", json=weather_data)

    assert response.status_code == 422


def test_prediction_rejects_negative_wind():
    weather_data = {
        "temperature_c": 8.0,
        "relative_humidity_pct": 80.0,
        "wind_speed_mps": -2.0,
        "pressure_hpa": 1012.0,
        "pm25_ug_m3": 85.0
    }

    response = client.post("/api/predict", json=weather_data)

    assert response.status_code == 422

def test_sensor_anomaly_endpoint():
    baseline = [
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

    payload = {
        "baseline_readings": baseline,
        "readings": [
            [8.0, 90, 1.0, 1012, 36],
            [150.0, 10, 80.0, 500, 900],
        ],
    }

    response = client.post("/api/sensors/anomaly", json=payload)

    assert response.status_code == 200

    result = response.json()

    assert result["status"] == "success"
    assert result["sensor_readings_checked"] == 2
    assert result["results"][0]["status"] == "NORMAL"
    assert result["results"][1]["status"] == "ANOMALY"


def test_sensor_anomaly_rejects_insufficient_baseline():
    payload = {
        "baseline_readings": [[8.0, 90, 1.0, 1012, 35]],
        "readings": [[8.0, 90, 1.0, 1012, 35]],
    }

    response = client.post("/api/sensors/anomaly", json=payload)

    assert response.status_code == 422
