"""Message template and translation interfaces for WinterGuard alerts.

Core message formatting stays independent of AWS Translate so local mock
templates work without cloud credentials.
"""

from __future__ import annotations

from typing import Protocol

from .models import Language, RiskLevel, RiskPrediction, UserProfile

_RISK_LABELS: dict[Language, dict[RiskLevel, str]] = {
    Language.ENGLISH: {
        RiskLevel.LOW: "Low",
        RiskLevel.MODERATE: "Moderate",
        RiskLevel.HIGH: "High",
        RiskLevel.SEVERE: "Severe",
    },
    Language.HINDI: {
        RiskLevel.LOW: "कम (Low)",
        RiskLevel.MODERATE: "मध्यम (Moderate)",
        RiskLevel.HIGH: "उच्च (High)",
        RiskLevel.SEVERE: "गंभीर (Severe)",
    },
    Language.TAMIL: {
        RiskLevel.LOW: "குறைவு (Low)",
        RiskLevel.MODERATE: "மிதமான (Moderate)",
        RiskLevel.HIGH: "உயர் (High)",
        RiskLevel.SEVERE: "தீவிர (Severe)",
    },
    Language.TELUGU: {
        RiskLevel.LOW: "తక్కువ (Low)",
        RiskLevel.MODERATE: "మధ్యస్థం (Moderate)",
        RiskLevel.HIGH: "అధికం (High)",
        RiskLevel.SEVERE: "తీవ్రం (Severe)",
    },
}

ALERT_TEMPLATES: dict[Language, str] = {
    Language.ENGLISH: (
        "WinterGuard Alert for {name}: {risk_label} winter risk in {location}.{metrics_part} Stay safe."
    ),
    Language.HINDI: (
        "WinterGuard चेतावनी ({name}): {location} में {risk_label} शीतकालीन जोखिम।{metrics_part} सतर्क रहें।"
    ),
    Language.TAMIL: (
        "WinterGuard எச்சரிக்கை ({name}): {location} பகுதியில் {risk_label} குளிர்கால ஆபத்து.{metrics_part} பாதுகாப்பாக இருக்கவும்."
    ),
    Language.TELUGU: (
        "WinterGuard హెచ్చరిక ({name}): {location} ప్రాంతంలో {risk_label} శీతాకాల ప్రమాదం ఉంది.{metrics_part} జాగ్రత్తగా ఉండండి."
    ),
}

_SUBJECT_TEMPLATES: dict[Language, str] = {
    Language.ENGLISH: "WinterGuard {risk_label} Alert - {location}",
    Language.HINDI: "WinterGuard {risk_label} चेतावनी - {location}",
    Language.TAMIL: "WinterGuard {risk_label} எச்சரிக்கை - {location}",
    Language.TELUGU: "WinterGuard {risk_label} హెచ్చరిక - {location}",
}


def _format_number(value: float) -> str:
    return f"{int(value)}" if value.is_integer() else f"{value:.1f}"


def _build_metrics_part(language: Language, prediction: RiskPrediction) -> str:
    """Format available environmental metrics in the user's language."""
    parts: list[str] = []
    if prediction.temperature is not None:
        temp_str = f"{_format_number(prediction.temperature)}°C"
        if language == Language.HINDI:
            parts.append(f"तापमान: {temp_str}")
        elif language == Language.TAMIL:
            parts.append(f"வெப்பநிலை: {temp_str}")
        elif language == Language.TELUGU:
            parts.append(f"ఉష్ణోగ్రత: {temp_str}")
        else:
            parts.append(f"Temp: {temp_str}")

    if prediction.visibility is not None:
        vis_str = f"{_format_number(prediction.visibility)} km"
        if language == Language.HINDI:
            parts.append(f"दृश्यता: {vis_str}")
        elif language == Language.TAMIL:
            parts.append(f"பார்வைத்திறன்: {vis_str}")
        elif language == Language.TELUGU:
            parts.append(f"దృశ్యమానత: {vis_str}")
        else:
            parts.append(f"Visibility: {vis_str}")

    if prediction.aqi is not None:
        aqi_str = _format_number(prediction.aqi)
        parts.append(f"AQI: {aqi_str}")

    if not parts:
        return ""
    return " " + ", ".join(parts) + "."


class Translator(Protocol):
    """Contract for generating or translating alert messages."""

    def format_subject(self, user: UserProfile, prediction: RiskPrediction) -> str:
        """Return a concise localised subject line for the alert."""
        ...

    def format_alert(self, user: UserProfile, prediction: RiskPrediction) -> str:
        """Return a personalised, localised alert body for the given user."""
        ...


class MockTemplateTranslator:
    """Local template-based translator supporting English, Hindi, Tamil, and Telugu."""

    def format_subject(self, user: UserProfile, prediction: RiskPrediction) -> str:
        language = user.preferred_language
        if language not in _SUBJECT_TEMPLATES:
            language = Language.ENGLISH
        location = prediction.location or prediction.cell_id
        risk_label = _RISK_LABELS[language][prediction.risk_level]
        return _SUBJECT_TEMPLATES[language].format(
            risk_label=risk_label,
            location=location,
        )

    def format_alert(self, user: UserProfile, prediction: RiskPrediction) -> str:
        language = user.preferred_language
        if language not in ALERT_TEMPLATES:
            language = Language.ENGLISH
        location = prediction.location or prediction.cell_id
        risk_label = _RISK_LABELS[language][prediction.risk_level]
        metrics_part = _build_metrics_part(language, prediction)

        return ALERT_TEMPLATES[language].format(
            name=user.name,
            risk_label=risk_label,
            location=location,
            metrics_part=metrics_part,
        )


class AWSTranslateAdapter:
    """Placeholder adapter for future AWS Translate integration."""

    def format_subject(self, user: UserProfile, prediction: RiskPrediction) -> str:
        raise NotImplementedError("AWS Translate integration is deferred.")

    def format_alert(self, user: UserProfile, prediction: RiskPrediction) -> str:
        raise NotImplementedError("AWS Translate integration is deferred.")
