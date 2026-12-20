"""
MistMap - Physics-based composite winter fog/cold risk engine.

This is a transparent heuristic score, not a trained fog prediction model.
"""

from typing import Any, Dict

from ai.risk_engine.physics_features import extract_physics_features
from ai.risk_engine.sensor_anomaly import SensorAnomalyDetector
from ai.risk_engine.explain import generate_explanation


class CompositeRiskEngine:
    """Calculates explainable weather-related fog/cold risk scores."""

    def __init__(self):
        self.anomaly_detector = SensorAnomalyDetector()

    @staticmethod
    def _risk_level(score: float) -> str:
        if score >= 70:
            return "HIGH"
        if score >= 40:
            return "MODERATE"
        return "LOW"

    def train_anomaly_detector(self, historical_readings):
        """Train anomaly detection using historical sensor readings."""
        self.anomaly_detector.fit(historical_readings)
        return {"status": "success", "message": "Anomaly detector trained."}

    def assess(self, readings: Dict[str, Any]) -> Dict[str, Any]:
        """
        Assess fog/cold risk from one set of weather readings.

        Required readings:
        temperature_c, relative_humidity_pct, wind_speed_mps,
        pressure_hpa, pm25_ug_m3

        The anomaly detector must be trained before calling assess().
        """

        features = extract_physics_features(readings)

        sensor_values = [[
            features["temperature_c"],
            features["humidity_pct"],
            features["wind_speed_mps"],
            features["pressure_hpa"],
            features["pm25_ug_m3"],
        ]]

        anomaly_result = self.anomaly_detector.predict(sensor_values)[0]
        factors = {}
        score = 0.0

        humidity = features["humidity_pct"]
        dew_gap = features["temperature_dewpoint_gap_c"]
        wind = features["wind_speed_mps"]
        cooling = features["cooling_rate_c_per_hour"]

        # High relative humidity.
        if humidity >= 90:
            score += 25
            factors["high_humidity"] = humidity

        elif humidity >= 80:
            score += 15
            factors["high_humidity"] = humidity

        # Air close to saturation.
        if dew_gap is not None:
            if dew_gap <= 1:
                score += 25
                factors["small_dew_point_gap"] = dew_gap
            elif dew_gap <= 3:
                score += 15
                factors["small_dew_point_gap"] = dew_gap

        # Calm wind.
        if wind <= 1:
            score += 20
            factors["low_wind"] = wind
        elif wind <= 2:
            score += 10
            factors["low_wind"] = wind

        # Rapid cooling.
        if cooling is not None:
            if cooling >= 1:
                score += 20
                factors["rapid_cooling"] = cooling
            elif cooling >= 0.5:
                score += 10
                factors["rapid_cooling"] = cooling

        # Sensor anomaly.
        if anomaly_result["status"] == "ANOMALY":
            score += 10
            factors["sensor_anomaly"] = anomaly_result["anomaly_score"]

        score = min(score, 100)
        level = self._risk_level(score)

        explanation = generate_explanation(
            level,
            score,
            factors
        )

        return {
            "status": "success",
            "risk_type": "composite_winter_risk",
            "method": "PHYSICS_BASED_HEURISTIC",
            "risk_score": round(score, 2),
            "risk_level": level,
            "features": features,
            "sensor_anomaly": anomaly_result,
            "explanation": explanation
        }