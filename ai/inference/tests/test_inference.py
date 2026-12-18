
import pytest

from ai.inference.inference import RiskInferenceEngine


def test_missing_fog_model_returns_not_trained():
    engine = RiskInferenceEngine()

    result = engine.predict(
        "fog",
        {"temperature_c": 8.0, "humidity_pct": 96.0}
    )

    assert result["status"] == "MODEL_NOT_TRAINED"
    assert result["probability"] is None
    assert result["risk_level"] is None


def test_missing_visibility_model_returns_not_trained():
    engine = RiskInferenceEngine()

    result = engine.predict(
        "visibility",
        {"temperature_c": 8.0, "humidity_pct": 96.0}
    )

    assert result["status"] == "MODEL_NOT_TRAINED"


def test_missing_air_quality_model_returns_not_trained():
    engine = RiskInferenceEngine()

    result = engine.predict(
        "air_quality",
        {"pm25_ug_m3": 85.0}
    )

    assert result["status"] == "MODEL_NOT_TRAINED"


def test_invalid_risk_type_is_rejected():
    engine = RiskInferenceEngine()

    with pytest.raises(ValueError):
        engine.predict(
            "unknown",
            {"temperature_c": 8.0}
        )


def test_empty_features_are_rejected():
    engine = RiskInferenceEngine()

    with pytest.raises(ValueError):
        engine.predict("fog", {})


def test_non_finite_features_are_rejected():
    engine = RiskInferenceEngine()

    with pytest.raises(ValueError):
        engine.predict(
            "fog",
            {"temperature_c": float("nan")}
        )
