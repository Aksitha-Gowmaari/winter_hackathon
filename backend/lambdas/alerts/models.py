"""Local domain models and validation helpers for WinterGuard Alerts.

These dataclasses serve as lightweight local contracts decoupled from any final
team API or database schema.

Metric bounds requiring team confirmation before production rollout:
- visibility: validated as finite >= 0.0 (upper bound unconfirmed)
- aqi: validated as finite >= 0.0 (upper bound unconfirmed; severe events can exceed 500)
- temperature: validated as finite (negative values preserved; physical bounds unconfirmed)
- risk_score: validated as finite >= 0.0 (0-1 vs 0-100 scale unconfirmed)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping

from .geo import (
    CellBoundary,
    validate_alert_radius_km,
    validate_latitude,
    validate_longitude,
)


class RiskLevel(str, Enum):
    """Supported winter-risk severity levels."""

    LOW = "Low"
    MODERATE = "Moderate"
    HIGH = "High"
    SEVERE = "Severe"


RISK_LEVEL_ORDER: dict[RiskLevel, int] = {
    RiskLevel.LOW: 1,
    RiskLevel.MODERATE: 2,
    RiskLevel.HIGH: 3,
    RiskLevel.SEVERE: 4,
}


def risk_meets_threshold(risk_level: RiskLevel, threshold: RiskLevel) -> bool:
    """Return True if risk_level is at least as severe as threshold."""
    return RISK_LEVEL_ORDER[risk_level] >= RISK_LEVEL_ORDER[threshold]


class Language(str, Enum):
    """Supported alert message languages."""

    ENGLISH = "en"
    HINDI = "hi"
    TAMIL = "ta"
    TELUGU = "te"


class NotificationChannel(str, Enum):
    """Supported outbound notification channels."""

    SMS = "sms"
    EMAIL = "email"
    VOICE = "voice"


class DeliveryStatus(str, Enum):
    """Explicit lifecycle states for per-channel alert deliveries."""

    CLAIMED = "claimed"
    SENT = "sent"
    FAILED = "failed"
    AMBIGUOUS = "ambiguous"


def ensure_utc(dt: datetime) -> datetime:
    """Return a timezone-aware UTC datetime."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_utc_timestamp(value: Any) -> datetime:
    """Parse an ISO-8601 string or datetime into a UTC-aware datetime."""
    if isinstance(value, datetime):
        return ensure_utc(value)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("predicted_at must be a non-empty ISO-8601 string.")
    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    return ensure_utc(parsed)


def _optional_number(
    value: Any,
    field_name: str,
    *,
    min_value: float | None = None,
) -> float | None:
    """Validate an optional finite numeric metric while rejecting booleans."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be numeric when provided.")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be a finite number.")
    if min_value is not None and num < min_value:
        raise ValueError(f"{field_name} must be >= {min_value}.")
    return num


def _parse_risk_level(value: Any) -> RiskLevel:
    if isinstance(value, RiskLevel):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValueError("risk_level must be a non-empty string.")
    normalized = value.strip().lower()
    for level in RiskLevel:
        if level.value.lower() == normalized:
            return level
    raise ValueError("Unsupported risk_level.")


def _parse_language(value: Any, default: Language = Language.ENGLISH) -> Language:
    if isinstance(value, Language):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        for lang in Language:
            if lang.value == normalized:
                return lang
    return default


def _parse_channels(
    raw_channels: Any,
    default: tuple[NotificationChannel, ...] = (NotificationChannel.SMS,),
) -> tuple[NotificationChannel, ...]:
    """Parse list or preference-dict channel settings into unique channels."""
    if raw_channels is None:
        return default

    selected: list[NotificationChannel] = []
    if isinstance(raw_channels, Mapping):
        for key, enabled in raw_channels.items():
            if enabled:
                try:
                    selected.append(NotificationChannel(str(key).strip().lower()))
                except ValueError:
                    continue
    elif isinstance(raw_channels, (list, tuple)):
        for item in raw_channels:
            if isinstance(item, NotificationChannel):
                selected.append(item)
            elif isinstance(item, str):
                try:
                    selected.append(NotificationChannel(item.strip().lower()))
                except ValueError:
                    continue
    return tuple(dict.fromkeys(selected))


@dataclass(frozen=True)
class SavedLocation:
    """User-saved geographic location with alert radius and risk preferences."""

    location_id: str
    name: str
    latitude: float
    longitude: float
    alert_radius_km: float = 5.0
    risk_threshold: RiskLevel = RiskLevel.HIGH
    channels: tuple[NotificationChannel, ...] = (NotificationChannel.SMS,)
    preferred_language: Language = Language.ENGLISH

    def __post_init__(self) -> None:
        if not isinstance(self.location_id, str) or not self.location_id.strip():
            raise ValueError("location_id must be a non-empty string.")
        object.__setattr__(self, "location_id", self.location_id.strip())
        name = (
            self.name.strip()
            if isinstance(self.name, str) and self.name.strip()
            else self.location_id
        )
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "latitude", validate_latitude(self.latitude))
        object.__setattr__(self, "longitude", validate_longitude(self.longitude))
        object.__setattr__(
            self, "alert_radius_km", validate_alert_radius_km(self.alert_radius_km)
        )
        object.__setattr__(self, "risk_threshold", _parse_risk_level(self.risk_threshold))

    @classmethod
    def from_record(
        cls,
        record: SavedLocation | Mapping[str, Any],
        default_channels: tuple[NotificationChannel, ...] = (NotificationChannel.SMS,),
        default_language: Language = Language.ENGLISH,
    ) -> SavedLocation:
        """Validate and construct a SavedLocation from a mapping or instance."""
        if isinstance(record, SavedLocation):
            return record
        if not isinstance(record, Mapping):
            raise ValueError("Saved location must be a mapping with coordinates.")

        location_id = record.get("location_id") or record.get("id")
        if not isinstance(location_id, str) or not location_id.strip():
            raise ValueError("location_id is required on each saved location.")

        lat_raw = record.get("latitude") if "latitude" in record else record.get("lat")
        lon_raw = record.get("longitude") if "longitude" in record else record.get("lon")
        if lon_raw is None:
            lon_raw = record.get("lng")

        radius_raw = record["alert_radius_km"] if "alert_radius_km" in record else 5.0
        threshold_raw = record.get("risk_threshold")
        risk_threshold = (
            _parse_risk_level(threshold_raw)
            if threshold_raw is not None
            else RiskLevel.HIGH
        )

        raw_channels = record.get("channels")
        if raw_channels is None:
            raw_channels = record.get("preferred_channels")
        if raw_channels is None:
            raw_channels = record.get("notification_preferences")

        raw_lang = record.get("preferred_language")
        if raw_lang is None:
            raw_lang = record.get("language")

        name_raw = record.get("name")
        name = (
            name_raw.strip()
            if isinstance(name_raw, str) and name_raw.strip()
            else location_id.strip()
        )

        return cls(
            location_id=location_id.strip(),
            name=name,
            latitude=validate_latitude(lat_raw),
            longitude=validate_longitude(lon_raw),
            alert_radius_km=validate_alert_radius_km(radius_raw),
            risk_threshold=risk_threshold,
            channels=_parse_channels(raw_channels, default=default_channels),
            preferred_language=_parse_language(raw_lang, default=default_language),
        )


def _extract_prediction_coordinates(
    record: Mapping[str, Any],
) -> tuple[float | None, float | None]:
    """Extract optional centre latitude and longitude from common field names."""
    centre = record.get("centre") or record.get("center")
    if isinstance(centre, Mapping):
        lat_raw = centre.get("latitude") if "latitude" in centre else centre.get("lat")
        lon_raw = centre.get("longitude") if "longitude" in centre else centre.get("lon")
        if lon_raw is None:
            lon_raw = centre.get("lng")
    else:
        lat_raw = None
        lon_raw = None

    if lat_raw is None:
        for key in (
            "latitude",
            "centre_latitude",
            "center_latitude",
            "centre_lat",
            "center_lat",
            "lat",
        ):
            if key in record:
                lat_raw = record[key]
                break

    if lon_raw is None:
        for key in (
            "longitude",
            "centre_longitude",
            "center_longitude",
            "centre_lon",
            "center_lon",
            "center_lng",
            "lon",
            "lng",
        ):
            if key in record:
                lon_raw = record[key]
                break

    if lat_raw is None and lon_raw is None:
        return None, None
    if lat_raw is None or lon_raw is None:
        raise ValueError(
            "Both centre latitude and longitude are required when coordinates are provided."
        )
    return validate_latitude(lat_raw), validate_longitude(lon_raw)


@dataclass(frozen=True)
class RiskPrediction:
    """Represents a winter-risk prediction for a geographic cell."""

    cell_id: str
    risk_level: RiskLevel
    predicted_at: datetime
    latitude: float | None = None
    longitude: float | None = None
    cell_boundaries: CellBoundary | None = None
    risk_score: float | None = None
    location: str | None = None
    visibility: float | None = None
    aqi: float | None = None
    temperature: float | None = None
    summary: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.cell_id, str) or not self.cell_id.strip():
            raise ValueError("cell_id must be a non-empty string.")
        object.__setattr__(self, "cell_id", self.cell_id.strip())
        object.__setattr__(self, "risk_level", _parse_risk_level(self.risk_level))
        object.__setattr__(self, "predicted_at", ensure_utc(self.predicted_at))

        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Both latitude and longitude must be provided together.")
        if self.latitude is not None and self.longitude is not None:
            object.__setattr__(self, "latitude", validate_latitude(self.latitude))
            object.__setattr__(self, "longitude", validate_longitude(self.longitude))

        if self.cell_boundaries is not None:
            object.__setattr__(
                self, "cell_boundaries", CellBoundary.from_raw(self.cell_boundaries)
            )

        if self.latitude is None and self.cell_boundaries is None:
            raise ValueError(
                "Prediction must include usable geographic coordinates or cell boundaries."
            )

        object.__setattr__(
            self, "risk_score", _optional_number(self.risk_score, "risk_score", min_value=0.0)
        )
        object.__setattr__(
            self, "visibility", _optional_number(self.visibility, "visibility", min_value=0.0)
        )
        object.__setattr__(
            self, "aqi", _optional_number(self.aqi, "aqi", min_value=0.0)
        )
        object.__setattr__(
            self, "temperature", _optional_number(self.temperature, "temperature")
        )

    @classmethod
    def from_record(cls, record: RiskPrediction | Mapping[str, Any]) -> RiskPrediction:
        """Validate and construct a RiskPrediction from a mapping or instance."""
        if isinstance(record, RiskPrediction):
            return record
        if not isinstance(record, Mapping):
            raise ValueError("Prediction record must be a mapping.")

        cell_id = record.get("cell_id")
        if not isinstance(cell_id, str) or not cell_id.strip():
            raise ValueError("cell_id is required and must be a non-empty string.")

        risk_level = _parse_risk_level(record.get("risk_level"))
        predicted_at = parse_utc_timestamp(record.get("predicted_at"))
        latitude, longitude = _extract_prediction_coordinates(record)

        raw_boundaries = None
        for key in ("cell_boundaries", "boundaries", "bounds", "bbox", "polygon"):
            if key in record and record[key] is not None:
                raw_boundaries = record[key]
                break
        cell_boundaries = (
            CellBoundary.from_raw(raw_boundaries) if raw_boundaries is not None else None
        )

        location_raw = record.get("location")
        location = (
            location_raw.strip()
            if isinstance(location_raw, str) and location_raw.strip()
            else None
        )
        summary_raw = record.get("summary")
        summary = summary_raw.strip() if isinstance(summary_raw, str) else ""

        return cls(
            cell_id=cell_id.strip(),
            risk_level=risk_level,
            predicted_at=predicted_at,
            latitude=latitude,
            longitude=longitude,
            cell_boundaries=cell_boundaries,
            risk_score=_optional_number(record.get("risk_score"), "risk_score", min_value=0.0),
            location=location,
            visibility=_optional_number(record.get("visibility"), "visibility", min_value=0.0),
            aqi=_optional_number(record.get("aqi"), "aqi", min_value=0.0),
            temperature=_optional_number(record.get("temperature"), "temperature"),
            summary=summary,
        )


@dataclass(frozen=True)
class UserProfile:
    """User contact details and saved geographic locations for alerts."""

    user_id: str
    name: str
    saved_locations: tuple[SavedLocation, ...]
    preferred_language: Language = Language.ENGLISH
    phone: str | None = None
    email: str | None = None
    channels: tuple[NotificationChannel, ...] = (NotificationChannel.SMS,)

    @classmethod
    def from_record(cls, record: UserProfile | Mapping[str, Any]) -> UserProfile:
        """Validate and construct a UserProfile from a mapping or instance."""
        if isinstance(record, UserProfile):
            return record
        if not isinstance(record, Mapping):
            raise ValueError("User record must be a mapping.")

        user_id = record.get("user_id")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id is required and must be a non-empty string.")

        name_raw = record.get("name")
        name = (
            name_raw.strip()
            if isinstance(name_raw, str) and name_raw.strip()
            else "Resident"
        )

        raw_channels = record.get("channels")
        if raw_channels is None:
            raw_channels = record.get("notification_preferences")
        default_channels = _parse_channels(raw_channels)
        default_language = _parse_language(record.get("preferred_language"))

        raw_locations = record.get("savedLocations")
        if raw_locations is None:
            raw_locations = record.get("saved_locations")

        if raw_locations is None:
            parsed_locations: tuple[SavedLocation, ...] = ()
        elif isinstance(raw_locations, (list, tuple)):
            parsed_locations = tuple(
                SavedLocation.from_record(
                    item,
                    default_channels=default_channels,
                    default_language=default_language,
                )
                for item in raw_locations
            )
        else:
            raise ValueError("savedLocations must be a list of location objects.")

        phone = record.get("phone")
        email = record.get("email")

        return cls(
            user_id=user_id.strip(),
            name=name,
            saved_locations=parsed_locations,
            preferred_language=default_language,
            phone=phone.strip() if isinstance(phone, str) and phone.strip() else None,
            email=email.strip() if isinstance(email, str) and email.strip() else None,
            channels=default_channels,
        )


@dataclass(frozen=True)
class AlertMessage:
    """Personalised alert payload prepared for delivery."""

    alert_id: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    language: Language
    subject: str
    body: str
    created_at: datetime
    idempotency_key: str = ""


@dataclass(frozen=True)
class ClaimLease:
    """Fenced ownership lease returned by AlertHistoryStore.try_claim_delivery."""

    claim_token: str
    fencing_version: int
    idempotency_key: str
    claimed_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class ReconciliationEvidence:
    """Delivery-bound evidence for reconciling an ambiguous alert delivery.

    Note: This local dataclass models the evidence payload only and does NOT
    authenticate operators or verify provider signatures on its own; verification
    is enforced by `ProviderReceiptVerifier` / `OperatorDecisionAuthorizer`.
    """

    source: str  # "provider_receipt" or "operator_override"
    reference_id: str
    actor: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    channel: NotificationChannel
    intended_status: str
    provider: str = ""
    idempotency_key: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if self.source not in ("provider_receipt", "operator_override"):
            raise ValueError(
                "ReconciliationEvidence.source must be 'provider_receipt' or 'operator_override'."
            )
        if not isinstance(self.reference_id, str) or not self.reference_id.strip():
            raise ValueError("ReconciliationEvidence.reference_id is required.")
        if not isinstance(self.actor, str) or not self.actor.strip():
            raise ValueError("ReconciliationEvidence.actor is required.")
        if not isinstance(self.user_id, str) or not self.user_id.strip():
            raise ValueError("ReconciliationEvidence.user_id is required.")
        if not isinstance(self.cell_id, str) or not self.cell_id.strip():
            raise ValueError("ReconciliationEvidence.cell_id is required.")
        if self.intended_status not in (
            DeliveryStatus.SENT.value,
            DeliveryStatus.FAILED.value,
        ):
            raise ValueError("ReconciliationEvidence.intended_status must be 'sent' or 'failed'.")
        if self.source == "provider_receipt" and (
            not isinstance(self.provider, str) or not self.provider.strip()
        ):
            raise ValueError(
                "ReconciliationEvidence.provider is required for provider_receipt."
            )
        if self.source == "operator_override" and (
            not isinstance(self.note, str) or not self.note.strip()
        ):
            raise ValueError(
                "ReconciliationEvidence.note is required for operator_override decisions."
            )
        object.__setattr__(self, "reference_id", self.reference_id.strip())
        object.__setattr__(self, "actor", self.actor.strip())
        object.__setattr__(self, "user_id", self.user_id.strip())
        object.__setattr__(self, "cell_id", self.cell_id.strip())
        object.__setattr__(self, "provider", self.provider.strip() if isinstance(self.provider, str) else "")
        object.__setattr__(self, "idempotency_key", self.idempotency_key.strip() if isinstance(self.idempotency_key, str) else "")
        object.__setattr__(self, "note", self.note.strip() if isinstance(self.note, str) else "")


@dataclass(frozen=True)
class ReconciliationResult:
    """Outcome of a reconciliation attempt (truthy iff reconciliation succeeded)."""

    reconciled: bool
    status: str
    error_category: str = ""
    correlation_id: str = ""
    detail: str = ""

    def __bool__(self) -> bool:
        return self.reconciled


@dataclass(frozen=True)
class OutboxEntry:
    """Reconciliation record created when provider outcome or persistence is ambiguous."""

    entry_id: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    channel: NotificationChannel
    idempotency_key: str
    claim_token: str
    fencing_version: int
    reason_category: str
    created_at: datetime
    resolved: bool = False
    resolved_status: str = ""
    resolved_reference: str = ""
    resolved_actor: str = ""


@dataclass(frozen=True)
class AlertRecord:
    """Persisted per-channel alert-history record used for duplicate prevention."""

    alert_id: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    sent_at: datetime
    channel: NotificationChannel | None = None
    status: str = DeliveryStatus.SENT.value
    channels: tuple[NotificationChannel, ...] = ()
    claim_token: str = ""
    fencing_version: int = 0
    idempotency_key: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "sent_at", ensure_utc(self.sent_at))
        if (
            self.channel is not None
            and not self.channels
            and self.status == DeliveryStatus.SENT.value
        ):
            object.__setattr__(self, "channels", (self.channel,))


@dataclass(frozen=True)
class NotificationResult:
    """Outcome returned by a notification channel dispatcher."""

    channel: NotificationChannel
    user_id: str
    recipient_masked: str
    status: str
    provider: str
    detail: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    error_category: str = ""
    correlation_id: str = ""

    @property
    def success(self) -> bool:
        """Return True when the notification was accepted/delivered."""
        return self.status == DeliveryStatus.SENT.value

    @property
    def is_ambiguous(self) -> bool:
        """Return True when provider outcome is unknown/ambiguous."""
        return self.status == DeliveryStatus.AMBIGUOUS.value


@dataclass(frozen=True)
class AlertProcessingSummary:
    """Summary returned by AlertEngine.process_predictions()."""

    total_predictions: int
    invalid_predictions: int
    ignored_predictions: int
    actionable_predictions: int
    alerts_sent: int
    alerts_failed: int
    duplicates_skipped: int
    notifications_sent: int
    notifications_failed: int
    partial_failures: int = 0
    stale_predictions: int = 0
    future_predictions: int = 0
    superseded_predictions: int = 0
    ambiguous_deliveries: int = 0
    recovery_required_deliveries: int = 0
    results: tuple[NotificationResult, ...] = ()
