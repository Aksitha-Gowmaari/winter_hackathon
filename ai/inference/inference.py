
"""
MistMap - Model inference module.

Uses a fixed feature order for all risk models.
Returns MODEL_NOT_TRAINED when a model is unavailable.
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

# Fixed feature order.
# All model training code must use this same order.
MODEL_FEATURE_COLUMNS = {
    "fog": (
        "temperature_c",
        "humidity_pct",
        "wind_speed_mps",
        "pressure_hpa",
        "pm25_ug_m3",
        "near_zero_wind",
    ),
    "visibility": (
        "temperature_c",
        "humidity_pct",
        "wind_speed_mps",
        "pressure_hpa",
        "pm25_ug_m3",
        "near_zero_wind",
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

    def _validate_features(
        self,
        features: Dict[str, Any],
    ) -> None:
        """Validate the supplied feature dictionary."""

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
        """Build model input using the fixed feature order."""

        columns = MODEL_FEATURE_COLUMNS[risk_type]

        missing_columns = [
            column for column in columns
            if column not in features or features[column] is None
        ]

        if missing_columns:
            raise ValueError(
                "Missing required model features: "
                + ", ".join(missing_columns)
            )

        # Check feature names stored by trained models.
        model_columns = getattr(model, "feature_names_in_", None)

        if model_columns is not None:
            if tuple(model_columns) != columns:
                raise ValueError(
                    "Model feature names or order do not match "
                    "MODEL_FEATURE_COLUMNS."
                )

        try:
            values = [float(features[column]) for column in columns]
        except (ValueError, TypeError) as exc:
            raise ValueError(
                "Model features must contain valid numeric values."
            ) from exc

        feature_array = np.asarray([values], dtype=float)

        if not np.isfinite(feature_array).all():
            raise ValueError(
                "Model features must contain finite numbers."
            )

        # Preserve feature names for scikit-learn.
        return pd.DataFrame(feature_array, columns=columns)

    def predict(
        self,
        risk_type: str,
        features: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Generate a prediction using a loaded model."""

        if risk_type not in MODEL_FILES:
            raise ValueError(f"Unsupported risk type: {risk_type}")

        self._validate_features(features)

        # Check model availability.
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

        # Prepare input using the fixed feature order.
        feature_values = self._prepare_model_input(
            risk_type,
            features,
            model,
        )

        try:
            if hasattr(model, "predict_proba"):
                probabilities = model.predict_proba(feature_values)[0]

                classes = getattr(model, "classes_", None)

                if classes is not None:
                    positive_indices = [
                        index for index, label in enumerate(classes)
                        if label == 1
                    ]

                    if not positive_indices:
                        raise ValueError(
                            "Model does not contain the positive class 1."
                        )

                    positive_index = positive_indices[0]
                else:
                    if len(probabilities) < 2:
                        raise ValueError(
                            "Model did not return two class probabilities."
                        )
                    positive_index = 1

                probability = float(probabilities[positive_index])

                if (
                    not np.isfinite(probability)
                    or not 0 <= probability <= 1
                ):
                    raise ValueError(
                        "Model returned an invalid probability."
                    )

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

            prediction = model.predict(feature_values)[0]

            return {
                "status": "success",
                "risk_type": risk_type,
                "prediction": float(prediction),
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
