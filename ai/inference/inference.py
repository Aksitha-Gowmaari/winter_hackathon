
"""
MistMap - Model inference module.

Validates input features and loads trained models when available.
Returns MODEL_NOT_TRAINED when a model is unavailable.
"""

from pathlib import Path
from typing import Any, Dict

import joblib
import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "ai" / "models"

MODEL_FILES = {
    "fog": MODEL_DIR / "fog_model.joblib",
    "visibility": MODEL_DIR / "visibility_model.joblib",
    "air_quality": MODEL_DIR / "aqi_model.joblib",
}


class RiskInferenceEngine:
    """Loads trained models and generates risk predictions."""

    def __init__(self) -> None:
        self.models: Dict[str, Any] = {}

    def load_model(self, risk_type: str) -> bool:
        """Load a trained model if its file exists."""

        if risk_type not in MODEL_FILES:
            raise ValueError(f"Unsupported risk type: {risk_type}")

        model_path = MODEL_FILES[risk_type]

        if not model_path.exists():
            return False

        self.models[risk_type] = joblib.load(model_path)
        return True

    def predict(
        self,
        risk_type: str,
        features: Dict[str, float],
    ) -> Dict[str, Any]:

        if risk_type not in MODEL_FILES:
            raise ValueError(f"Unsupported risk type: {risk_type}")

        # Validate features BEFORE checking model availability.
        if not isinstance(features, dict) or not features:
            raise ValueError("Features must be a non-empty dictionary.")

        try:
            feature_values = np.array(
                [list(features.values())],
                dtype=float
            )
        except (ValueError, TypeError) as exc:
            raise ValueError(
                "Features must contain valid numeric values."
            ) from exc

        if not np.isfinite(feature_values).all():
            raise ValueError("Features must contain finite numbers.")

        # Check model availability after validating input.
        if risk_type not in self.models:
            if not self.load_model(risk_type):
                return {
                    "status": "MODEL_NOT_TRAINED",
                    "risk_type": risk_type,
                    "probability": None,
                    "risk_level": None,
                    "message": "A trained model is not available yet."
                }

        model = self.models[risk_type]

        try:
            if hasattr(model, "predict_proba"):
                probability = float(
                    model.predict_proba(feature_values)[0][1]
                )

                if not np.isfinite(probability) or not 0 <= probability <= 1:
                    raise ValueError("Model returned an invalid probability.")

                risk_level = (
                    "HIGH" if probability >= 0.7
                    else "MODERATE" if probability >= 0.4
                    else "LOW"
                )

                return {
                    "status": "success",
                    "risk_type": risk_type,
                    "probability": probability,
                    "risk_level": risk_level
                }

            prediction = model.predict(feature_values)[0]

            return {
                "status": "success",
                "risk_type": risk_type,
                "prediction": float(prediction),
                "risk_level": "MODEL_OUTPUT"
            }

        except (ValueError, TypeError):
            raise
        except Exception as exc:
            raise RuntimeError(
                f"Prediction failed for {risk_type}: {exc}"
            ) from exc


risk_engine = RiskInferenceEngine()
