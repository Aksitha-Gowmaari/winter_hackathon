"""Configuration for the WinterGuard Alerts & Notifications module.

Defaults to local mock mode so development and testing never require AWS
credentials or external services.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
MOCK_DATA_DIR = BACKEND_DIR / "mock_data"

_VALID_RISK_LEVELS = {"Low", "Moderate", "High", "Severe"}
_VALID_LANGUAGES = {"en", "hi", "ta", "te"}
_VALID_CHANNELS = {"sms", "email", "voice"}


def _parse_bool_env(name: str, default: str) -> bool:
    raw = os.getenv(name, default).strip().lower()
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    raise ValueError(f"{name} must be a valid boolean (true/false/1/0/yes/no).")


def _parse_int_env(name: str, default: str) -> int:
    raw = os.getenv(name, default).strip()
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc


def _validate_positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _validate_non_negative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")
    return value


@dataclass(frozen=True)
class AlertConfig:
    """Runtime settings for local alert processing and future AWS adapters.

    Chosen defaults requiring team confirmation before production rollout:
    - max_prediction_age_minutes = 360 (6 hours, matching forecast horizon in mock data)
    - max_future_skew_minutes = 5 (5-minute clock-skew allowance)
    - claim_timeout_seconds = 300 (5-minute stale-claim lease)
    """

    environment: str = "local"
    use_mock_services: bool = True
    actionable_risk_levels: tuple[str, ...] = ("High", "Severe")
    dedup_window_hours: int = 3
    max_prediction_age_minutes: int = 360
    max_future_skew_minutes: int = 5
    claim_timeout_seconds: int = 300
    lease_renewal_interval_seconds: float | None = None
    enabled_channels: tuple[str, ...] = ("sms", "email", "voice")
    supported_languages: tuple[str, ...] = ("en", "hi", "ta", "te")
    default_language: str = "en"
    mock_users_path: Path = MOCK_DATA_DIR / "users.json"
    mock_predictions_path: Path = MOCK_DATA_DIR / "predictions.json"

    # Future AWS configuration placeholders (unused in local mock mode).
    aws_region: str | None = field(default=None)
    sns_topic_arn: str | None = field(default=None)
    ses_sender_email: str | None = field(default=None)
    sqs_queue_url: str | None = field(default=None)
    sqs_dlq_url: str | None = field(default=None)
    cloudwatch_namespace: str | None = field(default=None)

    def __post_init__(self) -> None:
        if not isinstance(self.environment, str) or not self.environment.strip():
            raise ValueError("environment must be a non-empty string.")
        object.__setattr__(self, "environment", self.environment.strip())

        if not isinstance(self.use_mock_services, bool):
            raise ValueError("use_mock_services must be a boolean.")

        _validate_positive_int(self.dedup_window_hours, "dedup_window_hours")
        _validate_positive_int(
            self.max_prediction_age_minutes, "max_prediction_age_minutes"
        )
        _validate_non_negative_int(
            self.max_future_skew_minutes, "max_future_skew_minutes"
        )
        _validate_positive_int(self.claim_timeout_seconds, "claim_timeout_seconds")

        if self.lease_renewal_interval_seconds is not None:
            if (
                isinstance(self.lease_renewal_interval_seconds, bool)
                or not isinstance(self.lease_renewal_interval_seconds, (int, float))
                or not math.isfinite(float(self.lease_renewal_interval_seconds))
                or float(self.lease_renewal_interval_seconds) <= 0.0
            ):
                raise ValueError(
                    "lease_renewal_interval_seconds must be a positive finite number."
                )
            if float(self.lease_renewal_interval_seconds) >= float(
                self.claim_timeout_seconds
            ):
                raise ValueError(
                    "lease_renewal_interval_seconds must be less than claim_timeout_seconds."
                )

        if not isinstance(self.actionable_risk_levels, tuple) or not self.actionable_risk_levels:
            raise ValueError("actionable_risk_levels must be a non-empty tuple.")
        normalized_risks: list[str] = []
        for level in self.actionable_risk_levels:
            if not isinstance(level, str):
                raise ValueError("Each actionable risk level must be a string.")
            matched = next(
                (v for v in _VALID_RISK_LEVELS if v.lower() == level.strip().lower()),
                None,
            )
            if matched is None:
                raise ValueError(f"Unsupported actionable risk level: {level!r}")
            normalized_risks.append(matched)
        object.__setattr__(
            self, "actionable_risk_levels", tuple(dict.fromkeys(normalized_risks))
        )

        if not isinstance(self.supported_languages, tuple) or not self.supported_languages:
            raise ValueError("supported_languages must be a non-empty tuple.")
        normalized_langs: list[str] = []
        for lang in self.supported_languages:
            if not isinstance(lang, str) or lang.strip().lower() not in _VALID_LANGUAGES:
                raise ValueError(f"Unsupported language in configuration: {lang!r}")
            normalized_langs.append(lang.strip().lower())
        dedup_langs = tuple(dict.fromkeys(normalized_langs))
        object.__setattr__(self, "supported_languages", dedup_langs)

        if (
            not isinstance(self.default_language, str)
            or self.default_language.strip().lower() not in dedup_langs
        ):
            raise ValueError("default_language must be one of supported_languages.")
        object.__setattr__(self, "default_language", self.default_language.strip().lower())

        if not isinstance(self.enabled_channels, tuple) or not self.enabled_channels:
            raise ValueError("enabled_channels must be a non-empty tuple.")
        normalized_channels: list[str] = []
        for ch in self.enabled_channels:
            if not isinstance(ch, str) or ch.strip().lower() not in _VALID_CHANNELS:
                raise ValueError(f"Unsupported channel in configuration: {ch!r}")
            normalized_channels.append(ch.strip().lower())
        object.__setattr__(
            self, "enabled_channels", tuple(dict.fromkeys(normalized_channels))
        )

    @classmethod
    def from_env(cls) -> AlertConfig:
        """Build and validate configuration from environment variables."""
        use_mocks = _parse_bool_env("WINTERGUARD_USE_MOCKS", "true")
        dedup_hours = _parse_int_env("WINTERGUARD_DEDUP_HOURS", "3")
        max_age = _parse_int_env("WINTERGUARD_MAX_PREDICTION_AGE_MINUTES", "360")
        future_skew = _parse_int_env("WINTERGUARD_MAX_FUTURE_SKEW_MINUTES", "5")
        claim_ttl = _parse_int_env("WINTERGUARD_CLAIM_TIMEOUT_SECONDS", "300")

        raw_risks = os.getenv("WINTERGUARD_ACTIONABLE_RISK_LEVELS")
        risks = (
            tuple(part.strip() for part in raw_risks.split(",") if part.strip())
            if raw_risks is not None
            else ("High", "Severe")
        )

        raw_langs = os.getenv("WINTERGUARD_SUPPORTED_LANGUAGES")
        langs = (
            tuple(part.strip() for part in raw_langs.split(",") if part.strip())
            if raw_langs is not None
            else ("en", "hi", "ta", "te")
        )

        raw_channels = os.getenv("WINTERGUARD_ENABLED_CHANNELS")
        channels = (
            tuple(part.strip() for part in raw_channels.split(",") if part.strip())
            if raw_channels is not None
            else ("sms", "email", "voice")
        )

        return cls(
            environment=os.getenv("WINTERGUARD_ENV", "local"),
            use_mock_services=use_mocks,
            actionable_risk_levels=risks,
            dedup_window_hours=dedup_hours,
            max_prediction_age_minutes=max_age,
            max_future_skew_minutes=future_skew,
            claim_timeout_seconds=claim_ttl,
            enabled_channels=channels,
            supported_languages=langs,
            default_language=os.getenv("WINTERGUARD_DEFAULT_LANGUAGE", "en"),
            aws_region=os.getenv("AWS_REGION"),
            sns_topic_arn=os.getenv("WINTERGUARD_SNS_TOPIC_ARN"),
            ses_sender_email=os.getenv("WINTERGUARD_SES_SENDER"),
            sqs_queue_url=os.getenv("WINTERGUARD_SQS_QUEUE_URL"),
            sqs_dlq_url=os.getenv("WINTERGUARD_SQS_DLQ_URL"),
            cloudwatch_namespace=os.getenv("WINTERGUARD_CW_NAMESPACE"),
        )
