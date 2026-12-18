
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
