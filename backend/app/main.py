from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional
from ai.risk_engine.sensor_weather_fusion import fuse_sensor_weather
from ai.risk_engine.physics_features import extract_physics_features
from ai.inference.inference import risk_engine
from backend.app.dashboard_routes import router as dashboard_router

app=FastAPI(title="MistMap Backend API",description="Fog, visibility and air-quality risk analysis",version="1.2.0")
app.add_middleware(CORSMiddleware,allow_origins=["*"],allow_credentials=False,allow_methods=["*"],allow_headers=["*"])
app.include_router(dashboard_router)

class WeatherInput(BaseModel):
    temperature_c:float
    relative_humidity_pct:float=Field(ge=0,le=100)
    wind_speed_mps:float=Field(ge=0)
    pressure_hpa:float=Field(gt=0)
    pm25_ug_m3:float=Field(ge=0)
    previous_temperature_c:Optional[float]=None
    hours_since_previous:Optional[float]=Field(default=None,gt=0)
    pressure_3h_ago_hpa:Optional[float]=Field(default=None,gt=0)

@app.get("/")
def home():
    return {"project":"MistMap","message":"MistMap Backend API is running!","status":"online"}

@app.get("/health")
def health_check():
    return {"status":"healthy","backend":"running","project":"MistMap"}

@app.get("/api/model-status")
def model_status():
    return {"project":"MistMap","models":{name:{"loaded":name in risk_engine.models,"status":"READY" if name in risk_engine.models else "MODEL_NOT_TRAINED"} for name in ("fog","visibility","air_quality")},"note":"A model is READY only when its trained artifact is available."}

@app.post("/api/predict")
def predict_weather(data:WeatherInput):
    features=extract_physics_features(data.model_dump(exclude_none=True))
    results={kind:risk_engine.predict(kind,features) for kind in ("fog","visibility","air_quality")}
    return {"status":"success","project":"MistMap","features":features,"predictions":{"fog_probability":results["fog"].get("probability"),"fog_risk":results["fog"].get("risk_level") or results["fog"]["status"],"visibility_risk":results["visibility"].get("risk_level") or results["visibility"]["status"],"visibility_prediction_m":results["visibility"].get("prediction"),"air_quality_risk":results["air_quality"].get("risk_level") or results["air_quality"]["status"],"air_quality_estimate_us_aqi":results["air_quality"].get("prediction"),"fog_model_status":results["fog"]["status"],"visibility_model_status":results["visibility"]["status"],"air_quality_model_status":results["air_quality"]["status"]},"message":"Physics features calculated; model statuses are reported independently."}

class SensorAnomalyInput(BaseModel):
    baseline_readings:list[list[float]]=Field(min_length=10)
    readings:list[list[float]]=Field(min_length=1)

@app.post("/api/sensors/anomaly")
def detect_sensor_anomalies(data:SensorAnomalyInput):
    from ai.risk_engine.sensor_anomaly import SensorAnomalyDetector
    detector=SensorAnomalyDetector().fit(data.baseline_readings)
    results=detector.predict(data.readings)
    return {"status":"success","project":"MistMap","sensor_readings_checked":len(results),"results":results}

class SensorWeatherFusionInput(BaseModel):
    sensor_readings:Optional[dict]=None
    forecast_readings:Optional[dict]=None
    sensor_weight:float=Field(default=.7,ge=0,le=1)

@app.post("/api/sensors/fusion")
def sensor_weather_fusion(data:SensorWeatherFusionInput):
    result=fuse_sensor_weather(data.sensor_readings,data.forecast_readings,data.sensor_weight)
    return {"status":"success","project":"MistMap",**result}
