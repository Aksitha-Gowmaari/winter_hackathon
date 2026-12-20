
"""
MistMap - Model inference module.

Supports:
- Fog / low-visibility classification
- Visibility regression
- Air-quality prediction
"""

from pathlib import Path
from typing import Any, Dict

import joblib
import numpy as np
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "ai" / "models"

MODEL_FILES = {
    "fog": MODEL_DIR / "fog_model.joblib",
    "visibility": MODEL_DIR / "visibility_model.joblib",
    "air_quality": MODEL_DIR / "aqi_model.joblib",
}

MODEL_FEATURE_COLUMNS = {
    "fog": (
        "temperature_c",
        "dew_point_c",
        "humidity_pct",
        "wind_speed_mps",
    ),
    "visibility": (
        "temperature_c",
        "dew_point_c",
        "humidity_pct",
        "wind_speed_mps",
    ),
    "air_quality": (
        "temperature_c",
        "humidity_pct",
        "wind_speed_mps",
        "pressure_hpa",
        "pm25_ug_m3",
        "near_zero_wind",
    ),
}


class RiskInferenceEngine:
    """Loads trained models and generates predictions."""

    def __init__(self) -> None:
        self.models: Dict[str, Any] = {}

    def load_model(self, risk_type: str) -> bool:
        if risk_type not in MODEL_FILES:
            raise ValueError(f"Unsupported risk type: {risk_type}")

        model_path = MODEL_FILES[risk_type]

        if not model_path.exists():
            return False

        loaded = joblib.load(model_path)

        # Support models saved directly or inside a bundle.
        if isinstance(loaded, dict) and "model" in loaded:
            self.models[risk_type] = loaded["model"]
        else:
            self.models[risk_type] = loaded

        return True

    def _validate_features(self, features: Dict[str, Any]) -> None:
        if not isinstance(features, dict) or not features:
            raise ValueError("Features must be a non-empty dictionary.")

        for name, value in features.items():
            if value is None:
                continue

            try:
                number = float(value)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"Feature '{name}' must contain a numeric value."
                ) from exc

            if not np.isfinite(number):
                raise ValueError(
                    f"Feature '{name}' must contain a finite number."
                )

    def _prepare_model_input(
        self,
        risk_type: str,
        features: Dict[str, Any],
        model: Any,
    ) -> pd.DataFrame:

        columns = MODEL_FEATURE_COLUMNS[risk_type]

        missing = [
            column for column in columns
            if column not in features or features[column] is None
        ]

        if missing:
            raise ValueError(
                "Missing required model features: " + ", ".join(missing)
            )

        model_columns = getattr(model, "feature_names_in_", None)

        if model_columns is not None:
            if tuple(model_columns) != columns:
                raise ValueError(
                    "Model feature names or order do not match "
                    "MODEL_FEATURE_COLUMNS."
                )

        values = [float(features[column]) for column in columns]

        array = np.asarray([values], dtype=float)

        if not np.isfinite(array).all():
            raise ValueError("Model features must contain finite numbers.")

        return pd.DataFrame(array, columns=columns)

    def predict(
        self,
        risk_type: str,
        features: Dict[str, Any],
    ) -> Dict[str, Any]:

        if risk_type not in MODEL_FILES:
            raise ValueError(f"Unsupported risk type: {risk_type}")

        self._validate_features(features)

        if risk_type not in self.models:
            if not self.load_model(risk_type):
                return {
                    "status": "MODEL_NOT_TRAINED",
                    "risk_type": risk_type,
                    "probability": None,
                    "risk_level": None,
                    "message": "A trained model is not available yet.",
                }

        model = self.models[risk_type]

        feature_values = self._prepare_model_input(
            risk_type,
            features,
            model,
        )

        try:
            # Classification models
            if hasattr(model, "predict_proba"):
                probabilities = model.predict_proba(feature_values)[0]
                classes = getattr(model, "classes_", None)

                if classes is None or 1 not in classes:
                    raise ValueError(
                        "Model does not contain positive class 1."
                    )

                positive_index = list(classes).index(1)
                probability = float(probabilities[positive_index])

                if not np.isfinite(probability) or not 0 <= probability <= 1:
                    raise ValueError("Model returned invalid probability.")

                risk_level = (
                    "HIGH" if probability >= 0.7
                    else "MODERATE" if probability >= 0.4
                    else "LOW"
                )

                return {
                    "status": "success",
                    "risk_type": risk_type,
                    "probability": probability,
                    "risk_level": risk_level,
                }

            # Regression models
            prediction = float(model.predict(feature_values)[0])

            if not np.isfinite(prediction):
                raise ValueError("Model returned an invalid prediction.")

            if risk_type == "visibility":
                return {
                    "status": "success",
                    "risk_type": risk_type,
                    "predicted_visibility_m": prediction,
                    "model_note": (
                        "Experimental Delhi 2024 baseline; "
                        "not validated for other locations."
                    ),
                }

            return {
                "status": "success",
                "risk_type": risk_type,
                "prediction": prediction,
                "risk_level": "MODEL_OUTPUT",
            }

        except (ValueError, TypeError):
            raise
        except Exception as exc:
            raise RuntimeError(
                f"Prediction failed for {risk_type}: {exc}"
            ) from exc


# Shared inference engine instance.
risk_engine = RiskInferenceEngine()
