
"""
MistMap - FastAPI Backend
Combines physics-based features, composite risk assessment,
trained AI model inference, IoT anomaly detection,
and sensor-weather forecast fusion.
"""

from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from ai.risk_engine.sensor_weather_fusion import fuse_sensor_weather
from ai.risk_engine.physics_features import extract_physics_features
from ai.risk_engine.risk_engine import CompositeRiskEngine
from ai.inference.inference import risk_engine


# --------------------------------------------------
# FastAPI application
# --------------------------------------------------

app = FastAPI(
    title="MistMap Backend API",
    description="AI-powered fog, visibility and air-quality risk analysis",
    version="1.4.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------
# Input data model
# --------------------------------------------------

class WeatherInput(BaseModel):
    temperature_c: float
    relative_humidity_pct: float = Field(ge=0, le=100)
    wind_speed_mps: float = Field(ge=0)
    pressure_hpa: float = Field(gt=0)
    pm25_ug_m3: float = Field(ge=0)

    previous_temperature_c: Optional[float] = None
    hours_since_previous: Optional[float] = Field(default=None, gt=0)
    pressure_3h_ago_hpa: Optional[float] = Field(default=None, gt=0)


# --------------------------------------------------
# Composite risk engine setup
# --------------------------------------------------

composite_risk_engine = CompositeRiskEngine()

# Demonstration baseline readings for anomaly detection.
# These are simulated readings, not actual historical sensor data.
normal_readings = [
    [28.0, 75, 2.5, 1010, 20],
    [29.0, 72, 2.8, 1009, 22],
    [27.5, 78, 2.2, 1011, 18],
    [28.5, 74, 3.0, 1010, 21],
    [29.2, 70, 2.7, 1008, 19],
    [27.8, 77, 2.4, 1012, 23],
    [28.3, 76, 2.6, 1010, 20],
    [29.1, 73, 2.9, 1009, 22],
    [27.9, 79, 2.1, 1011, 17],
    [28.7, 71, 2.8, 1010, 21],
    [28.1, 75, 2.5, 1012, 19],
    [29.0, 72, 2.7, 1009, 20],
]

composite_risk_engine.train_anomaly_detector(normal_readings)


# --------------------------------------------------
# Root endpoint
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "status": "running",
        "project": "MistMap",
        "message": "MistMap Backend API is running.",
    }


# --------------------------------------------------
# Health check
# --------------------------------------------------

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "backend": "running",
        "project": "MistMap",
    }


# --------------------------------------------------
# Main prediction endpoint
# --------------------------------------------------

@app.post("/api/predict")
def predict_weather(data: WeatherInput):

    readings = data.model_dump(exclude_none=True)

    # Extract physics-based weather features.
    features = extract_physics_features(readings)

    # Calculate transparent physics-based composite risk.
    composite_result = composite_risk_engine.assess(readings)

    # Run trained AI model inference.
    fog_result = risk_engine.predict("fog", features)
    visibility_result = risk_engine.predict("visibility", features)
    air_quality_result = risk_engine.predict("air_quality", features)

    # AQI is a regression estimate, not a categorical risk level.
    air_quality_prediction = air_quality_result.get("prediction")

    return {
        "status": "success",
        "project": "MistMap",

        "features": features,

        "predictions": {
            # Physics-based composite risk.
            "composite_risk_score": composite_result.get("risk_score"),
            "composite_risk_level": composite_result.get("risk_level"),
            "composite_risk_method": composite_result.get("method"),
            "composite_explanation": composite_result.get("explanation"),

            # Fog model output.
            "fog_probability": fog_result.get("probability"),
            "fog_risk": (
                fog_result.get("risk_level")
                if fog_result.get("status") == "success"
                else fog_result.get("status")
            ),

            # Visibility model output.
            "visibility_risk": (
                visibility_result.get("risk_level")
                if visibility_result.get("status") == "success"
                else visibility_result.get("status")
            ),

            # AQI model output.
            "air_quality_risk": (
                air_quality_result.get("risk_level")
                if air_quality_result.get("status") == "success"
                else air_quality_result.get("status")
            ),
            "air_quality_estimate_us_aqi": air_quality_prediction,
            "air_quality_estimate": air_quality_prediction,

            # Model loading/training statuses.
            "fog_model_status": fog_result.get("status"),
            "visibility_model_status": visibility_result.get("status"),
            "air_quality_model_status": air_quality_result.get("status"),
        },

        "sensor_anomaly": composite_result.get("sensor_anomaly"),

        "message": (
            "Physics features and composite heuristic risk calculated. "
            "Trained-model outputs are reported separately. "
            "The AQI estimate represents the supplied readings, "
            "not a future forecast. The anomaly baseline uses "
            "simulated demonstration readings."
        ),
    }


# --------------------------------------------------
# IoT SENSOR ANOMALY DETECTION API
# --------------------------------------------------

class SensorAnomalyInput(BaseModel):
    # At least 10 historical normal readings are required.
    baseline_readings: list[list[float]] = Field(min_length=10)

    # One or more new sensor readings to check.
    readings: list[list[float]] = Field(min_length=1)


@app.post("/api/sensors/anomaly")
def detect_sensor_anomalies(data: SensorAnomalyInput):

    from ai.risk_engine.sensor_anomaly import SensorAnomalyDetector

    detector = SensorAnomalyDetector()
    detector.fit(data.baseline_readings)

    results = detector.predict(data.readings)

    return {
        "status": "success",
        "project": "MistMap",
        "sensor_readings_checked": len(results),
        "results": results,
        "message": "IoT sensor anomaly detection completed.",
    }


# --------------------------------------------------
# SENSOR + WEATHER FORECAST FUSION API
# --------------------------------------------------

class SensorWeatherFusionInput(BaseModel):
    sensor_readings: Optional[dict] = None
    forecast_readings: Optional[dict] = None
    sensor_weight: float = Field(default=0.7, ge=0, le=1)


@app.post("/api/sensors/fusion")
def sensor_weather_fusion(data: SensorWeatherFusionInput):

    result = fuse_sensor_weather(
        sensor_readings=data.sensor_readings,
        forecast_readings=data.forecast_readings,
        sensor_weight=data.sensor_weight,
    )

    return {
        "status": "success",
        "project": "MistMap",
        **result,
        "message": "Sensor and weather forecast fusion completed.",
    }
