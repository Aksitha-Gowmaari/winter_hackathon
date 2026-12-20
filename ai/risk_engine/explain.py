"""
MistMap - Risk Explainability Module.

Generates human-readable explanations for weather risk scores.
"""


def generate_explanation(risk_level, risk_score, contributing_factors):
    """
    Generate an explanation for a composite risk score.

    Args:
        risk_level: LOW, MODERATE, or HIGH.
        risk_score: Risk score between 0 and 100.
        contributing_factors: Dictionary of factor names and values.

    Returns:
        Dictionary containing a summary and contributing factors.
    """

    if not 0 <= risk_score <= 100:
        raise ValueError("Risk score must be between 0 and 100.")

    if not isinstance(contributing_factors, dict):
        raise TypeError("Contributing factors must be a dictionary.")

    explanations = {
        "high_humidity": "High humidity increases the chance of air saturation.",
        "small_dew_point_gap": "Air temperature is close to the dew point.",
        "low_wind": "Low wind speeds can allow moisture and cold air to persist.",
        "rapid_cooling": "Rapid cooling can increase the potential for condensation.",
        "pressure_change": "A noticeable pressure change may indicate changing weather conditions.",
        "sensor_anomaly": "Unusual sensor readings were detected and should be checked."
    }

    details = []

    for factor, value in contributing_factors.items():
        if value:
            details.append({
                "factor": factor,
                "value": value,
                "explanation": explanations.get(
                    factor,
                    f"{factor.replace('_', ' ').capitalize()} contributes to the risk assessment."
                )
            })

    summary = (
        f"{risk_level} risk detected with a composite score of "
        f"{risk_score:.1f}/100."
    )

    return {
        "risk_level": risk_level,
        "risk_score": round(float(risk_score), 2),
        "summary": summary,
        "contributing_factors": details
    }