
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional

# Create FastAPI application
app = FastAPI(
    title="MistMap Backend API",
    description="AI-powered fog, visibility and air-quality risk analysis",
    version="1.0.0"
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

    # Physics-based feature calculations
    from ai.risk_engine.physics_features import extract_physics_features

    readings = data.model_dump(exclude_none=True)

    features = extract_physics_features(readings)

    return {
        "status": "success",
        "project": "MistMap",
        "features": features,
        "predictions": {
            "fog_probability": None,
            "fog_risk": "MODEL_NOT_TRAINED",
            "visibility_risk": "PENDING",
            "air_quality_risk": "PENDING"
        },
        "message": "Weather features calculated. Prediction models are under development."
    }
