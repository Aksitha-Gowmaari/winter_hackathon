
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional
from ai.risk_engine.sensor_weather_fusion import fuse_sensor_weather

from ai.risk_engine.physics_features import extract_physics_features
from ai.inference.inference import risk_engine


# Create FastAPI application
app = FastAPI(
    title="MistMap Backend API",
    description="AI-powered fog, visibility and air-quality risk analysis",
    version="1.1.0"
)


# Allow frontend connections during development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict this before production deployment
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Weather input format
class WeatherInput(BaseModel):
    temperature_c: float
    relative_humidity_pct: float = Field(ge=0, le=100)
    wind_speed_mps: float = Field(ge=0)
    pressure_hpa: float = Field(gt=0)
    pm25_ug_m3: float = Field(ge=0)

    previous_temperature_c: Optional[float] = None
    hours_since_previous: Optional[float] = Field(default=None, gt=0)
    pressure_3h_ago_hpa: Optional[float] = Field(default=None, gt=0)


# Home endpoint
@app.get("/")
def home():
    return {
        "project": "MistMap",
        "message": "MistMap Backend API is running!",
        "status": "online"
    }


# Health check endpoint
@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "backend": "running",
        "project": "MistMap"
    }


# Weather prediction endpoint
@app.post("/api/predict")
def predict_weather(data: WeatherInput):

    # Step 1: Calculate physics-informed weather features
    readings = data.model_dump(exclude_none=True)

    features = extract_physics_features(readings)

    # Step 2: Generate predictions using the inference engine
    fog_result = risk_engine.predict("fog", features)

    visibility_result = risk_engine.predict(
        "visibility",
        features
    )

    air_quality_result = risk_engine.predict(
        "air_quality",
        features
    )

    # Step 3: Return features and risk predictions
    return {
        "status": "success",
        "project": "MistMap",
        "features": features,
        "predictions": {
            "fog_probability": fog_result.get("probability"),
            "fog_risk": fog_result.get("risk_level")
            if fog_result["status"] == "success"
            else fog_result["status"],

            "visibility_risk": visibility_result.get("risk_level")
            if visibility_result["status"] == "success"
            else visibility_result["status"],

            "air_quality_risk": air_quality_result.get("risk_level")
            if air_quality_result["status"] == "success"
            else air_quality_result["status"],
            "air_quality_estimate_us_aqi": air_quality_result.get("prediction"),

            "fog_model_status": fog_result["status"],
            "visibility_model_status": visibility_result["status"],
            "air_quality_model_status": air_quality_result["status"]
        },
        "message": "Weather features calculated and inference engine executed."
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

    # Train detector using supplied baseline readings.
    detector = SensorAnomalyDetector()
    detector.fit(data.baseline_readings)

    # Check new IoT sensor readings.
    results = detector.predict(data.readings)

    return {
        "status": "success",
        "project": "MistMap",
        "sensor_readings_checked": len(results),
        "results": results,
        "message": "IoT sensor anomaly detection completed."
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
        "message": "Sensor and weather forecast fusion completed."
    }
