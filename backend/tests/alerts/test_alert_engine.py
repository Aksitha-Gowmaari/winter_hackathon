"""Unit and integration tests for Phase 1 of the WinterGuard Alerts module."""

from __future__ import annotations

import logging
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from lambdas.alerts.alert_engine import (
    AlertEngine,
    InMemoryAlertHistoryStore,
    InMemoryDeliveryOutbox,
    InMemoryOperatorDecisionRegistry,
    InMemoryProviderReceiptRegistry,
    ProductionAdapterRegistry,
)
from lambdas.alerts.config import AlertConfig
from lambdas.alerts.geo import (
    CellBoundary,
    haversine_km,
    min_distance_to_boundary_km,
)
from lambdas.alerts.models import (
    DeliveryStatus,
    Language,
    NotificationChannel,
    NotificationResult,
    ReconciliationEvidence,
    RiskLevel,
    RiskPrediction,
    UserProfile,
)
from lambdas.alerts.notify import (
    AWSSESAdapter,
    AWSSNSAdapter,
    DeduplicatingProviderFake,
    MockEmailNotifier,
    MockSMSNotifier,
    MockVoiceNotifier,
)
from lambdas.alerts.translate import AWSTranslateAdapter, MockTemplateTranslator
from lambdas.alerts.voice import AWSPollyAdapter, MockVoiceSynthesizer, VoiceArtifact


_TEST_CELL_COORDS: dict[str, tuple[float, float]] = {
    "cell-1": (31.1048, 77.1734),
    "cell-only": (31.1048, 77.1734),
    "cell-2": (32.2432, 77.1892),
    "cell-9": (32.7266, 74.8570),
    "cell-999": (28.6139, 77.2090),
}


def _make_engine(
    *,
    sms: MockSMSNotifier | None = None,
    email: MockEmailNotifier | None = None,
    voice: MockVoiceNotifier | None = None,
    history_store: InMemoryAlertHistoryStore | None = None,
) -> tuple[
    AlertEngine,
    MockSMSNotifier,
    MockEmailNotifier,
    MockVoiceNotifier,
    InMemoryAlertHistoryStore,
]:
    sms_notifier = sms or MockSMSNotifier()
    email_notifier = email or MockEmailNotifier()
    voice_notifier = voice or MockVoiceNotifier()
    store = history_store or InMemoryAlertHistoryStore()
    engine = AlertEngine(
        config=AlertConfig.from_env(),
        notifiers=[sms_notifier, email_notifier, voice_notifier],
        history_store=store,
    )
    return engine, sms_notifier, email_notifier, voice_notifier, store


def _sample_user(
    user_id: str = "u-1",
    name: str = "Asha",
    saved_locations: list[str | dict] | None = None,
    preferred_language: str = "en",
    phone: str | None = "+919876543210",
    email: str | None = "asha@example.com",
    channels: list[str] | None = None,
) -> dict:
    raw_locs = saved_locations if saved_locations is not None else ["cell-1"]
    resolved_channels = channels if channels is not None else ["sms"]
    formatted_locs: list[dict] = []
    for idx, loc in enumerate(raw_locs):
        if isinstance(loc, dict):
            formatted_locs.append(loc)
        else:
            lat, lon = _TEST_CELL_COORDS.get(loc, (31.1048, 77.1734))
            formatted_locs.append(
                {
                    "location_id": f"{user_id}-loc-{idx + 1}",
                    "name": f"Saved {loc}",
                    "latitude": lat,
                    "longitude": lon,
                    "alert_radius_km": 5.0,
                    "risk_threshold": "High",
                    "channels": resolved_channels,
                    "preferred_language": preferred_language,
                }
            )
    return {
        "user_id": user_id,
        "name": name,
        "savedLocations": formatted_locs,
        "preferred_language": preferred_language,
        "phone": phone,
        "email": email,
        "channels": resolved_channels,
    }


def _sample_prediction(
    cell_id: str = "cell-1",
    risk_level: str = "High",
    location: str | None = "Shimla Ridge",
    visibility: float | None = 1.5,
    aqi: float | None = 180,
    temperature: float | None = -3.5,
    predicted_at: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    cell_boundaries: dict | list | None = None,
    risk_score: float | None = 0.85,
) -> dict:
    default_lat, default_lon = _TEST_CELL_COORDS.get(cell_id, (31.1048, 77.1734))
    resolved_predicted_at = (
        predicted_at
        if predicted_at is not None
        else datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    )
    record: dict = {
        "cell_id": cell_id,
        "location": location,
        "latitude": default_lat if latitude is None else latitude,
        "longitude": default_lon if longitude is None else longitude,
        "risk_score": risk_score,
        "risk_level": risk_level,
        "predicted_at": resolved_predicted_at,
        "visibility": visibility,
        "aqi": aqi,
        "temperature": temperature,
    }
    if cell_boundaries is not None:
        record["cell_boundaries"] = cell_boundaries
    return record


def test_high_risk_alert_is_processed_and_recorded() -> None:
    engine, sms, _, _, store = _make_engine()
    now = datetime(2026, 12, 17, 10, 5, tzinfo=timezone.utc)

    summary = engine.process_predictions(
        predictions=[
            _sample_prediction(
                risk_level="High",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(channels=["sms"])],
        now=now,
    )

    assert summary.actionable_predictions == 1
    assert summary.alerts_sent == 1
    assert summary.notifications_sent == 1
    assert summary.notifications_failed == 0
    assert len(sms.sent_notifications) == 1
    assert len(store.records) == 1
    assert store.records[0].risk_level == RiskLevel.HIGH


def test_severe_risk_alert_is_processed() -> None:
    engine, sms, _, _, store = _make_engine()
    now = datetime(2026, 12, 17, 10, 5, tzinfo=timezone.utc)

    summary = engine.process_predictions(
        predictions=[
            _sample_prediction(
                risk_level="Severe",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(channels=["sms"])],
        now=now,
    )

    assert summary.actionable_predictions == 1
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1
    assert store.records[0].risk_level == RiskLevel.SEVERE


def test_low_risk_prediction_is_ignored() -> None:
    engine, sms, email, voice, store = _make_engine()

    summary = engine.process_predictions(
        predictions=[_sample_prediction(risk_level="Low")],
        users=[_sample_user(channels=["sms", "email", "voice"])],
    )

    assert summary.actionable_predictions == 0
    assert summary.ignored_predictions == 1
    assert summary.alerts_sent == 0
    assert not sms.sent_notifications
    assert not email.sent_notifications
    assert not voice.sent_notifications
    assert not store.records


def test_moderate_risk_prediction_is_ignored() -> None:
    engine, sms, _, _, store = _make_engine()

    summary = engine.process_predictions(
        predictions=[_sample_prediction(risk_level="Moderate")],
        users=[_sample_user()],
    )

    assert summary.actionable_predictions == 0
    assert summary.ignored_predictions == 1
    assert summary.alerts_sent == 0
    assert not sms.sent_notifications
    assert not store.records


def test_user_matching_only_notifies_saved_locations() -> None:
    engine, sms, _, _, _ = _make_engine()
    users = [
        _sample_user(user_id="u-match", saved_locations=["cell-1", "cell-9"]),
        _sample_user(user_id="u-other", saved_locations=["cell-2"]),
    ]

    summary = engine.process_predictions(
        predictions=[_sample_prediction(cell_id="cell-1", risk_level="Severe")],
        users=users,
    )

    assert summary.alerts_sent == 1
    assert [n.user_id for n in sms.sent_notifications] == ["u-match"]


def test_no_matching_users_sends_no_alerts() -> None:
    engine, sms, _, _, store = _make_engine()

    summary = engine.process_predictions(
        predictions=[_sample_prediction(cell_id="cell-999", risk_level="High")],
        users=[_sample_user(saved_locations=["cell-1"])],
    )

    assert summary.actionable_predictions == 1
    assert summary.alerts_sent == 0
    assert summary.notifications_sent == 0
    assert not sms.sent_notifications
    assert not store.records


def test_duplicate_alert_prevention_within_three_hours() -> None:
    engine, sms, _, _, _ = _make_engine()
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(hours=2, minutes=59)

    first = engine.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-1",
                risk_level="High",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(user_id="u-1", saved_locations=["cell-1"])],
        now=t0,
    )
    second = engine.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-1",
                risk_level="High",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(user_id="u-1", saved_locations=["cell-1"])],
        now=t1,
    )
    # Different risk level for the same cell and user is still allowed.
    different_risk = engine.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-1",
                risk_level="Severe",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(user_id="u-1", saved_locations=["cell-1"])],
        now=t1,
    )

    assert first.alerts_sent == 1
    assert second.alerts_sent == 0
    assert second.duplicates_skipped == 1
    assert different_risk.alerts_sent == 1
    assert len(sms.sent_notifications) == 2


def test_alert_allowed_after_three_hours() -> None:
    engine, sms, _, _, _ = _make_engine()
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t_after = t0 + timedelta(hours=3)

    first = engine.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-1",
                risk_level="High",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(user_id="u-1", saved_locations=["cell-1"])],
        now=t0,
    )
    second = engine.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-1",
                risk_level="High",
                predicted_at="2026-12-17T10:00:00Z",
            )
        ],
        users=[_sample_user(user_id="u-1", saved_locations=["cell-1"])],
        now=t_after,
    )

    assert first.alerts_sent == 1
    assert second.alerts_sent == 1
    assert second.duplicates_skipped == 0
    assert len(sms.sent_notifications) == 2


def test_english_hindi_and_tamil_messages_include_available_metrics() -> None:
    engine, sms, _, _, _ = _make_engine()
    prediction = _sample_prediction(
        cell_id="cell-1",
        location="North Pass",
        risk_level="Severe",
        visibility=0.5,
        aqi=260,
        temperature=-4.0,
    )
    users = [
        _sample_user(user_id="u-en", name="Aarav", preferred_language="en"),
        _sample_user(user_id="u-hi", name="Meera", preferred_language="hi"),
        _sample_user(user_id="u-ta", name="Karthik", preferred_language="ta"),
    ]

    summary = engine.process_predictions(predictions=[prediction], users=users)

    assert summary.alerts_sent == 3
    by_lang = {n.language: n.body for n in sms.sent_notifications}

    assert "WinterGuard Alert for Aarav" in by_lang[Language.ENGLISH]
    assert "North Pass" in by_lang[Language.ENGLISH]
    assert "Severe" in by_lang[Language.ENGLISH]
    assert "-4°C" in by_lang[Language.ENGLISH]
    assert "0.5 km" in by_lang[Language.ENGLISH]
    assert "AQI: 260" in by_lang[Language.ENGLISH]

    assert "चेतावनी" in by_lang[Language.HINDI]
    assert "Meera" in by_lang[Language.HINDI]
    assert "North Pass" in by_lang[Language.HINDI]
    assert "गंभीर" in by_lang[Language.HINDI]

    assert "எச்சரிக்கை" in by_lang[Language.TAMIL]
    assert "Karthik" in by_lang[Language.TAMIL]
    assert "North Pass" in by_lang[Language.TAMIL]
    assert "தீவிர" in by_lang[Language.TAMIL]


def test_message_omits_unavailable_metrics_cleanly() -> None:
    engine, sms, _, _, _ = _make_engine()
    prediction = _sample_prediction(
        cell_id="cell-only",
        location=None,
        risk_level="High",
        visibility=None,
        aqi=None,
        temperature=None,
    )
    summary = engine.process_predictions(
        predictions=[prediction],
        users=[_sample_user(saved_locations=["cell-only"])],
    )

    assert summary.alerts_sent == 1
    body = sms.sent_notifications[0].body
    assert "cell-only" in body
    assert "AQI" not in body
    assert "Visibility" not in body
    assert "Temp:" not in body


def test_sms_email_and_voice_preferences_respected() -> None:
    engine, sms, email, voice, _ = _make_engine()
    users = [
        _sample_user(user_id="u-sms", channels=["sms"]),
        _sample_user(user_id="u-email", channels=["email"]),
        _sample_user(user_id="u-voice", channels=["voice"]),
        _sample_user(user_id="u-multi", channels=["sms", "email", "voice"]),
    ]

    summary = engine.process_predictions(
        predictions=[_sample_prediction(risk_level="High")],
        users=users,
    )

    assert summary.alerts_sent == 4
    assert summary.notifications_sent == 6
    assert [n.user_id for n in sms.sent_notifications] == ["u-sms", "u-multi"]
    assert [n.user_id for n in email.sent_notifications] == ["u-email", "u-multi"]
    assert [n.user_id for n in voice.sent_notifications] == ["u-voice", "u-multi"]
    assert "audio_reference" in voice.sent_notifications[0].metadata


def test_invalid_prediction_handling_skips_bad_records_safely() -> None:
    engine, sms, _, _, _ = _make_engine()
    predictions = [
        "not-a-dict",
        {"risk_level": "High", "predicted_at": "2026-12-17T10:00:00Z"},  # missing cell_id
        {"cell_id": "cell-1", "risk_level": "Extreme", "predicted_at": "2026-12-17T10:00:00Z"},
        {"cell_id": "cell-1", "risk_level": "High", "predicted_at": "invalid-date"},
        _sample_prediction(cell_id="cell-1", risk_level="High"),
    ]

    summary = engine.process_predictions(
        predictions=predictions,
        users=[_sample_user(saved_locations=["cell-1"])],
    )

    assert summary.total_predictions == 5
    assert summary.invalid_predictions == 4
    assert summary.actionable_predictions == 1
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_notification_failure_handling_and_retry_eligibility() -> None:
    failing_sms = MockSMSNotifier(should_fail=True)
    engine, _, email, _, store = _make_engine(sms=failing_sms)

    # User only has SMS enabled -> delivery fails, not saved to dedup history.
    failed_summary = engine.process_predictions(
        predictions=[_sample_prediction(cell_id="cell-1", risk_level="Severe")],
        users=[_sample_user(user_id="u-sms-only", channels=["sms"])],
    )
    assert failed_summary.alerts_sent == 0
    assert failed_summary.alerts_failed == 1
    assert failed_summary.notifications_failed == 1
    assert failed_summary.results[0].status == "failed"
    assert not store.records

    # User with SMS + Email -> SMS fails, Email succeeds, alert is saved once.
    partial_summary = engine.process_predictions(
        predictions=[_sample_prediction(cell_id="cell-1", risk_level="Severe")],
        users=[_sample_user(user_id="u-both", channels=["sms", "email"])],
    )
    assert partial_summary.alerts_sent == 1
    assert partial_summary.notifications_sent == 1
    assert partial_summary.notifications_failed == 1
    assert len(email.sent_notifications) == 1
    assert len(store.records) == 1
    assert store.records[0].channels == (NotificationChannel.EMAIL,)


def test_logs_never_expose_phone_numbers_or_email_addresses(caplog) -> None:
    engine, _, _, _, _ = _make_engine()
    secret_phone = "+919988776655"
    secret_email = "private.citizen@example.org"

    with caplog.at_level(logging.INFO):
        engine.process_predictions(
            predictions=[_sample_prediction(cell_id="cell-1", risk_level="Severe")],
            users=[
                _sample_user(
                    user_id="u-privacy",
                    phone=secret_phone,
                    email=secret_email,
                    channels=["sms", "email", "voice"],
                )
            ],
        )

    assert secret_phone not in caplog.text
    assert secret_email not in caplog.text


def test_process_from_mock_files_end_to_end() -> None:
    engine, sms, email, voice, _ = _make_engine()
    summary = engine.process_from_files(
        now=datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)
    )

    assert summary.total_predictions == 4
    assert summary.invalid_predictions == 0
    assert summary.ignored_predictions == 2
    assert summary.actionable_predictions == 2
    assert summary.alerts_sent == 4
    assert summary.notifications_failed == 0
    assert len(sms.sent_notifications) == 4
    assert len(email.sent_notifications) == 2
    assert len(voice.sent_notifications) == 1


def test_partial_failure_records_sms_sent_email_failed_and_retries_only_email() -> None:
    failing_email = MockEmailNotifier(should_fail=True)
    engine, sms, email, _, store = _make_engine(email=failing_email)
    user = _sample_user(user_id="u-partial", channels=["sms", "email"])
    prediction = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T10:00:00Z",
    )
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t_retry = t0 + timedelta(minutes=5)

    first = engine.process_predictions(predictions=[prediction], users=[user], now=t0)

    assert first.alerts_sent == 1
    assert first.partial_failures == 1
    assert first.notifications_sent == 1
    assert first.notifications_failed == 1
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 0

    sms_rec = store.get_latest_record("u-partial", "cell-1", RiskLevel.SEVERE, NotificationChannel.SMS)
    email_rec = store.get_latest_record("u-partial", "cell-1", RiskLevel.SEVERE, NotificationChannel.EMAIL)
    assert sms_rec is not None and sms_rec.status == "sent"
    assert email_rec is not None and email_rec.status == "failed"

    # Fix email service and retry after 5 minutes: SMS must be skipped, Email retried.
    failing_email.should_fail = False
    retry = engine.process_predictions(predictions=[prediction], users=[user], now=t_retry)

    assert retry.alerts_sent == 1
    assert retry.partial_failures == 0
    assert retry.notifications_sent == 1
    assert retry.notifications_failed == 0
    assert retry.duplicates_skipped == 1
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1

    email_rec_after = store.get_latest_record("u-partial", "cell-1", RiskLevel.SEVERE, NotificationChannel.EMAIL)
    assert email_rec_after is not None and email_rec_after.status == "sent"


def test_both_channels_succeed_then_subsequent_run_skips_both() -> None:
    engine, sms, email, _, store = _make_engine()
    user = _sample_user(user_id="u-all-ok", channels=["sms", "email"])
    prediction = _sample_prediction(
        cell_id="cell-1",
        risk_level="High",
        predicted_at="2026-12-17T10:00:00Z",
    )
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t_next = t0 + timedelta(minutes=30)

    first = engine.process_predictions(predictions=[prediction], users=[user], now=t0)
    second = engine.process_predictions(predictions=[prediction], users=[user], now=t_next)

    assert first.alerts_sent == 1
    assert first.notifications_sent == 2
    assert first.partial_failures == 0
    assert second.alerts_sent == 0
    assert second.notifications_sent == 0
    assert second.duplicates_skipped == 2
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1
    assert len(store.records) == 2

    # After 3 hours, both channels become eligible again.
    t_after = t0 + timedelta(hours=3)
    third = engine.process_predictions(predictions=[prediction], users=[user], now=t_after)
    assert third.alerts_sent == 1
    assert third.notifications_sent == 2
    assert third.duplicates_skipped == 0
    assert len(sms.sent_notifications) == 2
    assert len(email.sent_notifications) == 2


def test_both_channels_fail_and_remain_retryable() -> None:
    failing_sms = MockSMSNotifier(should_fail=True)
    failing_email = MockEmailNotifier(should_fail=True)
    engine, sms, email, _, store = _make_engine(sms=failing_sms, email=failing_email)
    user = _sample_user(user_id="u-all-fail", channels=["sms", "email"])
    prediction = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T10:00:00Z",
    )
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t_retry = t0 + timedelta(minutes=5)

    first = engine.process_predictions(predictions=[prediction], users=[user], now=t0)
    assert first.alerts_sent == 0
    assert first.alerts_failed == 1
    assert first.notifications_failed == 2
    assert not store.records
    assert len(store.delivery_records) == 2

    failing_sms.should_fail = False
    failing_email.should_fail = False
    retry = engine.process_predictions(predictions=[prediction], users=[user], now=t_retry)
    assert retry.alerts_sent == 1
    assert retry.notifications_sent == 2
    assert retry.duplicates_skipped == 0
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1


def test_voice_delivery_is_tracked_independently() -> None:
    failing_voice = MockVoiceNotifier(should_fail=True)
    engine, sms, email, voice, store = _make_engine(voice=failing_voice)
    user = _sample_user(user_id="u-voice-ind", channels=["sms", "email", "voice"])
    prediction = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T10:00:00Z",
    )
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
    t_retry = t0 + timedelta(minutes=10)

    first = engine.process_predictions(predictions=[prediction], users=[user], now=t0)
    assert first.alerts_sent == 1
    assert first.partial_failures == 1
    assert first.notifications_sent == 2
    assert first.notifications_failed == 1
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1
    assert len(voice.sent_notifications) == 0

    failing_voice.should_fail = False
    retry = engine.process_predictions(predictions=[prediction], users=[user], now=t_retry)
    assert retry.alerts_sent == 1
    assert retry.notifications_sent == 1
    assert retry.duplicates_skipped == 2
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1
    assert len(voice.sent_notifications) == 1

    # Subsequent execution within 3h skips all 3 channels including Voice.
    third = engine.process_predictions(
        predictions=[prediction], users=[user], now=t_retry + timedelta(minutes=5)
    )
    assert third.notifications_sent == 0
    assert third.duplicates_skipped == 3
    voice_rec = store.get_latest_record("u-voice-ind", "cell-1", RiskLevel.SEVERE, NotificationChannel.VOICE)
    assert voice_rec is not None and voice_rec.status == "sent"


def test_user_inside_prediction_cell_matches_even_when_centre_is_distant() -> None:
    engine, sms, _, _, _ = _make_engine()
    # Large cell whose boundary covers the user, even though cell centre is >15 km away.
    prediction = _sample_prediction(
        cell_id="cell-wide",
        risk_level="Severe",
        latitude=31.2500,
        longitude=77.3000,
        cell_boundaries={
            "min_lat": 31.0500,
            "max_lat": 31.3000,
            "min_lon": 77.1000,
            "max_lon": 77.3500,
        },
    )
    user = _sample_user(
        user_id="u-inside",
        saved_locations=[
            {
                "location_id": "loc-in",
                "name": "Home",
                "latitude": 31.1000,
                "longitude": 77.1500,
                "alert_radius_km": 2.0,
                "risk_threshold": "High",
            }
        ],
    )
    assert haversine_km(31.1000, 77.1500, 31.2500, 77.3000) > 20.0

    summary = engine.process_predictions(predictions=[prediction], users=[user])
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_user_outside_alert_radius_is_not_notified() -> None:
    engine, sms, _, _, _ = _make_engine()
    prediction = _sample_prediction(
        cell_id="cell-far",
        risk_level="Severe",
        latitude=31.1000,
        longitude=77.2500,
        cell_boundaries={
            "min_lat": 31.0800,
            "max_lat": 31.1200,
            "min_lon": 77.2200,
            "max_lon": 77.2800,
        },
    )
    # User is ~9.5 km west of the west edge (77.22 -> 77.12), outside 5 km radius.
    user = _sample_user(
        user_id="u-outside",
        saved_locations=[
            {
                "location_id": "loc-out",
                "name": "Far Valley",
                "latitude": 31.1000,
                "longitude": 77.1200,
                "alert_radius_km": 5.0,
                "risk_threshold": "High",
            }
        ],
    )

    summary = engine.process_predictions(predictions=[prediction], users=[user])
    assert summary.alerts_sent == 0
    assert not sms.sent_notifications


def test_cell_edge_intersects_radius_while_centre_is_outside() -> None:
    engine, sms, _, _, _ = _make_engine()
    # Cell centre at (31.1000, 77.2000) is ~7.6 km from user (31.1000, 77.1200),
    # while west boundary at lon=77.1500 is ~2.86 km from the user.
    prediction = _sample_prediction(
        cell_id="cell-edge",
        risk_level="High",
        latitude=31.1000,
        longitude=77.2000,
        cell_boundaries={
            "min_lat": 31.0500,
            "max_lat": 31.1500,
            "min_lon": 77.1500,
            "max_lon": 77.2500,
        },
    )
    user_lat, user_lon = 31.1000, 77.1200
    assert haversine_km(user_lat, user_lon, 31.1000, 77.2000) > 4.0

    user = _sample_user(
        user_id="u-edge",
        saved_locations=[
            {
                "location_id": "loc-edge",
                "name": "West Approach",
                "latitude": user_lat,
                "longitude": user_lon,
                "alert_radius_km": 4.0,
                "risk_threshold": "High",
            }
        ],
    )

    summary = engine.process_predictions(predictions=[prediction], users=[user])
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_different_alert_radii_determine_match() -> None:
    engine, sms, _, _, _ = _make_engine()
    # Point cell ~6 km away from both users (no cell_boundaries -> centre distance).
    prediction = _sample_prediction(
        cell_id="cell-6km",
        risk_level="High",
        latitude=31.1000,
        longitude=77.2000,
    )
    user_small = _sample_user(
        user_id="u-2km",
        saved_locations=[
            {
                "location_id": "l-small",
                "name": "Close",
                "latitude": 31.1000,
                "longitude": 77.1370,  # ~6.0 km from 77.2000
                "alert_radius_km": 2.0,
                "risk_threshold": "High",
            }
        ],
    )
    user_large = _sample_user(
        user_id="u-20km",
        saved_locations=[
            {
                "location_id": "l-large",
                "name": "Wide",
                "latitude": 31.1000,
                "longitude": 77.1370,
                "alert_radius_km": 20.0,
                "risk_threshold": "High",
            }
        ],
    )

    summary = engine.process_predictions(
        predictions=[prediction], users=[user_small, user_large]
    )
    assert summary.alerts_sent == 1
    assert [n.user_id for n in sms.sent_notifications] == ["u-20km"]


def test_multiple_saved_locations_matched_independently() -> None:
    engine, sms, email, _, _ = _make_engine()
    pred_north = _sample_prediction(
        cell_id="cell-north",
        risk_level="High",
        latitude=31.1000,
        longitude=77.1700,
    )
    pred_south = _sample_prediction(
        cell_id="cell-south",
        risk_level="Severe",
        latitude=30.7000,
        longitude=76.8000,
    )
    user = _sample_user(
        user_id="u-multi-loc",
        saved_locations=[
            {
                "location_id": "loc-north",
                "name": "North Home",
                "latitude": 31.1050,
                "longitude": 77.1750,
                "alert_radius_km": 5.0,
                "risk_threshold": "High",
                "channels": ["sms"],
                "preferred_language": "en",
            },
            {
                "location_id": "loc-south",
                "name": "South Office",
                "latitude": 30.7050,
                "longitude": 76.8050,
                "alert_radius_km": 5.0,
                "risk_threshold": "Severe",
                "channels": ["email"],
                "preferred_language": "hi",
            },
        ],
    )

    summary = engine.process_predictions(
        predictions=[pred_north, pred_south], users=[user]
    )
    assert summary.alerts_sent == 2
    assert len(sms.sent_notifications) == 1
    assert sms.sent_notifications[0].cell_id == "cell-north"
    assert sms.sent_notifications[0].language == Language.ENGLISH
    assert len(email.sent_notifications) == 1
    assert email.sent_notifications[0].cell_id == "cell-south"
    assert email.sent_notifications[0].language == Language.HINDI


def test_multiple_overlapping_cells_each_notify_affected_user() -> None:
    engine, sms, _, _, _ = _make_engine()
    cell_a = _sample_prediction(
        cell_id="cell-a",
        risk_level="High",
        latitude=31.1000,
        longitude=77.1700,
    )
    cell_b = _sample_prediction(
        cell_id="cell-b",
        risk_level="Severe",
        latitude=31.1100,
        longitude=77.1800,
    )
    user = _sample_user(
        user_id="u-overlap-cells",
        saved_locations=[
            {
                "location_id": "loc-1",
                "name": "Central Point",
                "latitude": 31.1050,
                "longitude": 77.1750,
                "alert_radius_km": 5.0,
                "risk_threshold": "High",
            }
        ],
    )

    summary = engine.process_predictions(predictions=[cell_a, cell_b], users=[user])
    assert summary.alerts_sent == 2
    assert [n.cell_id for n in sms.sent_notifications] == ["cell-a", "cell-b"]


def test_risk_threshold_filtering_per_saved_location() -> None:
    engine, sms, _, _, _ = _make_engine()
    high_pred = _sample_prediction(
        cell_id="cell-thresh", risk_level="High", latitude=31.1000, longitude=77.1700
    )
    severe_pred = _sample_prediction(
        cell_id="cell-thresh", risk_level="Severe", latitude=31.1000, longitude=77.1700
    )
    user = _sample_user(
        user_id="u-severe-only",
        saved_locations=[
            {
                "location_id": "loc-strict",
                "name": "Hospital",
                "latitude": 31.1000,
                "longitude": 77.1700,
                "alert_radius_km": 5.0,
                "risk_threshold": "Severe",
            }
        ],
    )

    high_summary = engine.process_predictions(predictions=[high_pred], users=[user])
    assert high_summary.alerts_sent == 0
    assert not sms.sent_notifications

    severe_summary = engine.process_predictions(predictions=[severe_pred], users=[user])
    assert severe_summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_invalid_coordinates_radii_boundaries_and_missing_geo_rejected() -> None:
    # Invalid user latitude, longitude, and out-of-range alert radii.
    for bad_loc in (
        {"location_id": "l1", "latitude": 91.0, "longitude": 77.0, "alert_radius_km": 5},
        {"location_id": "l2", "latitude": 31.0, "longitude": -181.0, "alert_radius_km": 5},
        {"location_id": "l3", "latitude": 31.0, "longitude": 77.0, "alert_radius_km": 1.9},
        {"location_id": "l4", "latitude": 31.0, "longitude": 77.0, "alert_radius_km": 20.1},
        {"location_id": "l5", "latitude": float("nan"), "longitude": 77.0, "alert_radius_km": 5},
    ):
        with pytest.raises(ValueError):
            UserProfile.from_record(
                {"user_id": "u-bad", "savedLocations": [bad_loc]}
            )

    # Prediction without usable geo info or invalid boundaries/coords is safely skipped.
    engine, sms, _, _, _ = _make_engine()
    bad_predictions = [
        {"cell_id": "no-geo", "risk_level": "Severe", "predicted_at": "2026-12-17T10:00:00Z"},
        {
            "cell_id": "bad-lat",
            "risk_level": "Severe",
            "latitude": -95.0,
            "longitude": 77.0,
            "predicted_at": "2026-12-17T10:00:00Z",
        },
        {
            "cell_id": "bad-bounds",
            "risk_level": "Severe",
            "cell_boundaries": {"min_lat": 32.0, "max_lat": 31.0, "min_lon": 77.0, "max_lon": 78.0},
            "predicted_at": "2026-12-17T10:00:00Z",
        },
        {
            "cell_id": "bad-poly",
            "risk_level": "Severe",
            "cell_boundaries": [[31.0, 77.0], [31.1, 77.1]],  # < 3 vertices
            "predicted_at": "2026-12-17T10:00:00Z",
        },
    ]

    summary = engine.process_predictions(
        predictions=bad_predictions,
        users=[_sample_user()],
    )
    assert summary.invalid_predictions == 4
    assert summary.actionable_predictions == 0
    assert summary.alerts_sent == 0
    assert not sms.sent_notifications

    with pytest.raises(ValueError):
        RiskPrediction(
            cell_id="direct-no-geo",
            risk_level=RiskLevel.SEVERE,
            predicted_at=datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc),
        )


def test_duplicate_prevention_across_overlapping_saved_locations() -> None:
    engine, sms, email, _, store = _make_engine()
    prediction = _sample_prediction(
        cell_id="cell-shared",
        risk_level="Severe",
        predicted_at="2026-12-17T10:00:00Z",
        latitude=31.1050,
        longitude=77.1750,
    )
    user = _sample_user(
        user_id="u-two-nearby",
        saved_locations=[
            {
                "location_id": "loc-home",
                "name": "Home",
                "latitude": 31.1040,
                "longitude": 77.1740,
                "alert_radius_km": 5.0,
                "risk_threshold": "High",
                "channels": ["sms", "email"],
            },
            {
                "location_id": "loc-gym",
                "name": "Gym",
                "latitude": 31.1060,
                "longitude": 77.1760,
                "alert_radius_km": 8.0,
                "risk_threshold": "High",
                "channels": ["sms", "email"],
            },
        ],
    )
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)

    first = engine.process_predictions(predictions=[prediction], users=[user], now=t0)
    assert first.alerts_sent == 1
    assert first.notifications_sent == 2
    assert first.duplicates_skipped == 0
    assert len(sms.sent_notifications) == 1
    assert len(email.sent_notifications) == 1
    assert len(store.records) == 2

    # Subsequent execution within 3 hours still skips both channels.
    second = engine.process_predictions(
        predictions=[prediction],
        users=[user],
        now=t0 + timedelta(minutes=30),
    )
    assert second.alerts_sent == 0
    assert second.duplicates_skipped == 2


def test_telugu_high_and_severe_alerts_with_and_without_metrics() -> None:
    engine, sms, _, _, _ = _make_engine()
    assert AlertConfig().supported_languages == ("en", "hi", "ta", "te")

    user = _sample_user(
        user_id="u-te",
        name="Srinivas",
        preferred_language="te",
        channels=["sms"],
    )
    high_pred = _sample_prediction(
        cell_id="cell-1",
        location="Araku Valley",
        risk_level="High",
        visibility=1.2,
        aqi=190,
        temperature=-1.5,
    )
    severe_pred = _sample_prediction(
        cell_id="cell-1",
        location="Lambasingi",
        risk_level="Severe",
        visibility=None,
        aqi=None,
        temperature=None,
    )

    high_summary = engine.process_predictions(predictions=[high_pred], users=[user])
    assert high_summary.alerts_sent == 1
    high_msg = sms.sent_notifications[0]
    assert high_msg.language == Language.TELUGU
    assert "WinterGuard" in high_msg.body
    assert "హెచ్చరిక" in high_msg.body
    assert "Srinivas" in high_msg.body
    assert "Araku Valley" in high_msg.body
    assert "అధికం (High)" in high_msg.body
    assert "ఉష్ణోగ్రత: -1.5°C" in high_msg.body
    assert "దృశ్యమానత: 1.2 km" in high_msg.body
    assert "AQI: 190" in high_msg.body
    assert "హెచ్చరిక" in high_msg.subject

    severe_summary = engine.process_predictions(predictions=[severe_pred], users=[user])
    assert severe_summary.alerts_sent == 1
    severe_msg = sms.sent_notifications[1]
    assert severe_msg.language == Language.TELUGU
    assert "Lambasingi" in severe_msg.body
    assert "తీవ్రం (Severe)" in severe_msg.body
    assert "ఉష్ణోగ్రత" not in severe_msg.body
    assert "దృశ్యమానత" not in severe_msg.body
    assert "AQI" not in severe_msg.body


def test_unsupported_language_falls_back_to_english() -> None:
    engine, sms, _, _, _ = _make_engine()
    user = _sample_user(
        user_id="u-fallback",
        name="Ananya",
        preferred_language="fr",
        channels=["sms"],
    )
    prediction = _sample_prediction(
        cell_id="cell-1",
        location="Kufri",
        risk_level="High",
    )

    summary = engine.process_predictions(predictions=[prediction], users=[user])
    assert summary.alerts_sent == 1
    sent = sms.sent_notifications[0]
    assert sent.language == Language.ENGLISH
    assert "WinterGuard Alert for Ananya" in sent.body
    assert "Kufri" in sent.body


def test_mock_users_file_includes_telugu_user_and_delivers_telugu_alert() -> None:
    from lambdas.alerts.alert_engine import load_json_records

    engine, sms, email, _, _ = _make_engine()
    raw_users = load_json_records(AlertConfig().mock_users_path)
    telugu_users = [u for u in raw_users if u.get("preferred_language") == "te"]
    assert len(telugu_users) >= 1

    # Trigger a Severe prediction covering mock-user-04 (Valley Clinic at 30.905, 77.105).
    severe_valley = _sample_prediction(
        cell_id="cell_valley_alert",
        location="Valley Clinic Zone",
        risk_level="Severe",
        latitude=30.905,
        longitude=77.105,
        visibility=0.8,
        aqi=240,
        temperature=-2.0,
    )
    summary = engine.process_predictions(predictions=[severe_valley], users=raw_users)

    assert summary.alerts_sent == 2
    telugu_user_id = telugu_users[0]["user_id"]
    telugu_sms = [n for n in sms.sent_notifications if n.user_id == telugu_user_id]
    telugu_email = [n for n in email.sent_notifications if n.user_id == telugu_user_id]
    assert len(telugu_sms) == 1
    assert len(telugu_email) == 1
    assert telugu_sms[0].language == Language.TELUGU
    assert "తీవ్రం (Severe)" in telugu_sms[0].body
    assert "ఉష్ణోగ్రత: -2°C" in telugu_sms[0].body
    assert "దృశ్యమానత: 0.8 km" in telugu_sms[0].body
    assert "AQI: 240" in telugu_sms[0].body


def test_concurrent_workers_cannot_send_duplicate_notifications() -> None:
    sms = MockSMSNotifier()
    store = InMemoryAlertHistoryStore()
    engine = AlertEngine(notifiers=[sms], history_store=store)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-race",
        risk_level="Severe",
        predicted_at="2026-12-17T11:50:00Z",
    )
    user = _sample_user(user_id="u-race", channels=["sms"])

    worker_count = 6
    barrier = threading.Barrier(worker_count)

    def _run_worker() -> object:
        barrier.wait()
        return engine.process_predictions(
            predictions=[prediction], users=[user], now=now
        )

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        summaries = [
            fut.result()
            for fut in [pool.submit(_run_worker) for _ in range(worker_count)]
        ]

    assert sum(s.alerts_sent for s in summaries) == 1
    assert sum(s.notifications_sent for s in summaries) == 1
    assert sum(s.duplicates_skipped for s in summaries) == worker_count - 1
    assert len(sms.sent_notifications) == 1


def test_idempotency_key_is_stable_across_retries() -> None:
    failing_email = MockEmailNotifier(should_fail=True)
    engine, _, email, _, _ = _make_engine(email=failing_email)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-idem",
        risk_level="High",
        predicted_at="2026-12-17T11:30:00Z",
    )
    user = _sample_user(user_id="u-idem", channels=["email"])

    first = engine.process_predictions(predictions=[prediction], users=[user], now=now)
    assert first.notifications_failed == 1
    expected_key = email.received_notifications[0].idempotency_key
    assert len(expected_key) == 32

    failing_email.should_fail = False
    retry = engine.process_predictions(
        predictions=[prediction],
        users=[user],
        now=now + timedelta(minutes=5),
    )
    assert retry.notifications_sent == 1
    assert email.sent_notifications[0].idempotency_key == expected_key
    assert retry.results[0].metadata["idempotency_key"] == expected_key


def test_send_succeeds_but_history_save_fails_blocks_immediate_duplicate(caplog) -> None:
    class _SaveFailingStore(InMemoryAlertHistoryStore):
        def save_alert(self, record) -> None:
            raise RuntimeError("DynamoDB write failed for +919876543210")

    sms = MockSMSNotifier()
    store = _SaveFailingStore()
    engine = AlertEngine(notifiers=[sms], history_store=store)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-save-fail",
        risk_level="Severe",
        predicted_at="2026-12-17T11:45:00Z",
    )
    user = _sample_user(user_id="u-save-fail", channels=["sms"])

    with caplog.at_level(logging.ERROR):
        first = engine.process_predictions(predictions=[prediction], users=[user], now=now)
        # Immediate retry within claim_timeout_seconds must be blocked by active claim.
        second = engine.process_predictions(
            predictions=[prediction],
            users=[user],
            now=now + timedelta(seconds=10),
        )

    assert first.notifications_sent == 1
    assert second.notifications_sent == 0
    assert second.duplicates_skipped == 1
    assert len(sms.sent_notifications) == 1
    latest = store.get_latest_record(
        "u-save-fail", "cell-save-fail", RiskLevel.SEVERE, NotificationChannel.SMS
    )
    assert latest is not None and latest.status == "claimed"
    assert "+919876543210" not in caplog.text
    assert "DynamoDB write failed" not in caplog.text


def test_stale_and_future_predictions_are_rejected() -> None:
    engine, sms, _, _, _ = _make_engine()
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    stale = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T05:59:00Z",  # 361 min old (> 360)
    )
    future = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T12:06:00Z",  # +6 min (> 5 min skew)
    )
    # Valid non-UTC offset (+05:30) equivalent to 11:30Z.
    valid_ist = _sample_prediction(
        cell_id="cell-1",
        risk_level="Severe",
        predicted_at="2026-12-17T17:00:00+05:30",
    )

    summary = engine.process_predictions(
        predictions=[stale, future, valid_ist],
        users=[_sample_user()],
        now=now,
    )
    assert summary.stale_predictions == 1
    assert summary.future_predictions == 1
    assert summary.actionable_predictions == 1
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_same_batch_consolidation_escalation_and_reduction() -> None:
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    # Escalation within batch: High @ 11:00Z and Severe @ 11:30Z -> only Severe sent.
    engine1, sms1, _, _, _ = _make_engine()
    escalation_summary = engine1.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-esc",
                risk_level="High",
                predicted_at="2026-12-17T11:00:00Z",
            ),
            _sample_prediction(
                cell_id="cell-esc",
                risk_level="Severe",
                predicted_at="2026-12-17T11:30:00Z",
            ),
        ],
        users=[_sample_user()],
        now=now,
    )
    assert escalation_summary.superseded_predictions == 1
    assert escalation_summary.alerts_sent == 1
    assert len(sms1.sent_notifications) == 1
    assert "Severe" in sms1.sent_notifications[0].body

    # Risk reduction within batch: Severe @ 11:00Z superseded by Low @ 11:30Z -> no alert!
    engine2, sms2, _, _, _ = _make_engine()
    reduction_summary = engine2.process_predictions(
        predictions=[
            _sample_prediction(
                cell_id="cell-red",
                risk_level="Severe",
                predicted_at="2026-12-17T11:00:00Z",
            ),
            _sample_prediction(
                cell_id="cell-red",
                risk_level="Low",
                predicted_at="2026-12-17T11:30:00Z",
            ),
        ],
        users=[_sample_user()],
        now=now,
    )
    assert reduction_summary.superseded_predictions == 1
    assert reduction_summary.ignored_predictions == 1
    assert reduction_summary.alerts_sent == 0
    assert not sms2.sent_notifications


def test_out_of_order_older_high_cannot_trigger_after_newer_severe() -> None:
    engine, sms, _, _, _ = _make_engine()
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    user = _sample_user()

    newer_severe = _sample_prediction(
        cell_id="cell-order",
        risk_level="Severe",
        predicted_at="2026-12-17T11:30:00Z",
    )
    older_high = _sample_prediction(
        cell_id="cell-order",
        risk_level="High",
        predicted_at="2026-12-17T11:00:00Z",
    )
    genuine_reduction_high = _sample_prediction(
        cell_id="cell-order",
        risk_level="High",
        predicted_at="2026-12-17T11:45:00Z",
    )

    s1 = engine.process_predictions([newer_severe], [user], now=now)
    s2 = engine.process_predictions([older_high], [user], now=now + timedelta(minutes=1))
    s3 = engine.process_predictions(
        [genuine_reduction_high], [user], now=now + timedelta(minutes=2)
    )

    assert s1.alerts_sent == 1
    assert s2.alerts_sent == 0
    assert s2.superseded_predictions == 1
    assert s3.alerts_sent == 1
    assert len(sms.sent_notifications) == 2


def test_exceptions_with_pii_and_credentials_never_leak_to_logs_or_results(caplog) -> None:
    secret_phone = "+919876543210"
    secret_email = "victim.secret@example.org"
    secret_cred = "AKIASECRETKEY12345"

    class _LeakyNotifier:
        channel = NotificationChannel.SMS
        supports_idempotency = True

        def send(self, user, alert):
            raise RuntimeError(
                f"SNS failure for {secret_phone} {secret_email} key={secret_cred}"
            )

    class _LeakySynthesizer:
        def synthesize(self, text: str, language: Language) -> VoiceArtifact:
            raise RuntimeError(
                f"Polly failure {secret_phone} {secret_email} key={secret_cred}"
            )

    voice = MockVoiceNotifier(synthesizer=_LeakySynthesizer())
    engine = AlertEngine(notifiers=[_LeakyNotifier(), voice])
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    user = _sample_user(
        user_id="u-pii-exc",
        phone=secret_phone,
        email=secret_email,
        channels=["sms", "voice"],
    )
    prediction = _sample_prediction(
        cell_id="cell-pii",
        risk_level="Severe",
        predicted_at="2026-12-17T11:50:00Z",
    )

    with caplog.at_level(logging.DEBUG):
        summary = engine.process_predictions([prediction], [user], now=now)

    assert summary.notifications_failed == 2
    for res in summary.results:
        assert res.status == "failed"
        assert res.error_category in {"notifier_exception", "preparation_error"}
        assert res.correlation_id.startswith("corr-")
        for secret in (secret_phone, secret_email, secret_cred):
            assert secret not in res.detail

    for secret in (secret_phone, secret_email, secret_cred):
        assert secret not in caplog.text


def test_translator_format_subject_exception_isolates_failure() -> None:
    class _BrokenSubjectTranslator(MockTemplateTranslator):
        def format_subject(self, user: UserProfile, prediction: RiskPrediction) -> str:
            if user.user_id == "u-broken":
                raise RuntimeError("Translate subject failure +919900112233")
            return super().format_subject(user, prediction)

    sms = MockSMSNotifier()
    engine = AlertEngine(translator=_BrokenSubjectTranslator(), notifiers=[sms])
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-trans-sub",
        risk_level="Severe",
        predicted_at="2026-12-17T11:50:00Z",
    )
    users = [
        _sample_user(user_id="u-broken", channels=["sms"]),
        _sample_user(user_id="u-healthy", channels=["sms"]),
    ]

    summary = engine.process_predictions([prediction], users, now=now)
    assert summary.alerts_failed == 1
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1
    assert sms.sent_notifications[0].user_id == "u-healthy"
    assert summary.results[0].error_category == "translation_error"
    assert "+919900112233" not in summary.results[0].detail


def test_translator_format_alert_exception_and_empty_body_resilience() -> None:
    class _BrokenBodyTranslator(MockTemplateTranslator):
        def format_alert(self, user: UserProfile, prediction: RiskPrediction) -> str:
            if user.user_id == "u-raises":
                raise ValueError("Translate body failed secret@example.com")
            if user.user_id == "u-empty":
                return "   "
            return super().format_alert(user, prediction)

    sms = MockSMSNotifier()
    engine = AlertEngine(translator=_BrokenBodyTranslator(), notifiers=[sms])
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-trans-body",
        risk_level="High",
        predicted_at="2026-12-17T11:50:00Z",
    )
    users = [
        _sample_user(user_id="u-raises", channels=["sms"]),
        _sample_user(user_id="u-empty", channels=["sms"]),
        _sample_user(user_id="u-ok", channels=["sms"]),
    ]

    summary = engine.process_predictions([prediction], users, now=now)
    assert summary.alerts_failed == 2
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1
    assert sms.sent_notifications[0].user_id == "u-ok"
    assert all("secret@example.com" not in r.detail for r in summary.results)


def test_overlapping_locations_group_by_channel_and_language_across_four_languages() -> None:
    engine, sms, email, voice, _ = _make_engine()
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    prediction = _sample_prediction(
        cell_id="cell-lang-mix",
        location="Valley Hub",
        risk_level="Severe",
        latitude=31.1050,
        longitude=77.1750,
        predicted_at="2026-12-17T11:50:00Z",
    )
    # Two overlapping locations: SMS in Hindi, Email in Tamil, and conflicting Voice (en vs te)
    # where user's configured preferred_language='te' resolves Voice deterministically to Telugu.
    user = _sample_user(
        user_id="u-multilingual",
        name="Kavya",
        preferred_language="te",
        saved_locations=[
            {
                "location_id": "loc-a",
                "name": "Home",
                "latitude": 31.1040,
                "longitude": 77.1740,
                "alert_radius_km": 5.0,
                "risk_threshold": "High",
                "channels": ["sms", "voice"],
                "preferred_language": "hi",
            },
            {
                "location_id": "loc-b",
                "name": "Clinic",
                "latitude": 31.1060,
                "longitude": 77.1760,
                "alert_radius_km": 6.0,
                "risk_threshold": "High",
                "channels": ["email", "voice"],
                "preferred_language": "te",
            },
        ],
    )
    # Also add an overlapping Tamil email location (loc-c) to verify per-channel language grouping,
    # plus an English user on the same cell.
    user["savedLocations"][1]["channels"] = ["voice"]
    user["savedLocations"].append(
        {
            "location_id": "loc-c",
            "name": "Depot",
            "latitude": 31.1055,
            "longitude": 77.1755,
            "alert_radius_km": 5.0,
            "risk_threshold": "High",
            "channels": ["email"],
            "preferred_language": "ta",
        }
    )
    user_en = _sample_user(
        user_id="u-en-same",
        name="Alex",
        preferred_language="en",
        channels=["sms"],
    )

    summary = engine.process_predictions([prediction], [user, user_en], now=now)
    assert summary.alerts_sent == 2
    assert len(sms.sent_notifications) == 2
    assert len(email.sent_notifications) == 1
    assert len(voice.sent_notifications) == 1

    u_sms = [n for n in sms.sent_notifications if n.user_id == "u-multilingual"][0]
    u_en_sms = [n for n in sms.sent_notifications if n.user_id == "u-en-same"][0]
    assert u_sms.language == Language.HINDI
    assert "चेतावनी" in u_sms.body
    assert email.sent_notifications[0].language == Language.TAMIL
    assert "எச்சரிக்கை" in email.sent_notifications[0].body
    assert voice.sent_notifications[0].language == Language.TELUGU
    assert "హెచ్చరిక" in voice.sent_notifications[0].body
    assert u_en_sms.language == Language.ENGLISH
    assert "WinterGuard Alert" in u_en_sms.body


def test_malformed_geojson_and_self_intersecting_polygons_rejected() -> None:
    malformed_cases = [
        # Malformed point inside ring (must fail, not silently skip)
        {
            "type": "Polygon",
            "coordinates": [[[77.0, 31.0], "bad-pt", [77.1, 31.1], [77.0, 31.1], [77.0, 31.0]]],
        },
        # Unclosed GeoJSON ring
        {
            "type": "Polygon",
            "coordinates": [[[77.0, 31.0], [77.1, 31.0], [77.1, 31.1], [77.0, 31.1]]],
        },
        # GeoJSON with interior hole ring
        {
            "type": "Polygon",
            "coordinates": [
                [[77.0, 31.0], [77.2, 31.0], [77.2, 31.2], [77.0, 31.2], [77.0, 31.0]],
                [[77.05, 31.05], [77.15, 31.05], [77.15, 31.15], [77.05, 31.15], [77.05, 31.05]],
            ],
        },
        # Self-intersecting bowtie polygon
        [[31.0, 77.0], [31.2, 77.2], [31.0, 77.2], [31.2, 77.0]],
        # Duplicate consecutive vertices
        [[31.0, 77.0], [31.0, 77.0], [31.2, 77.1], [31.1, 77.2]],
    ]
    for raw_boundary in malformed_cases:
        with pytest.raises(ValueError):
            CellBoundary.from_raw(raw_boundary)


def test_high_latitude_and_antimeridian_constraints_enforced() -> None:
    # Polar latitudes outside ±75° pilot limit are explicitly rejected.
    with pytest.raises(ValueError, match="pilot limit"):
        UserProfile.from_record(
            {
                "user_id": "u-polar",
                "savedLocations": [
                    {"location_id": "l-polar", "latitude": 80.0, "longitude": 10.0, "alert_radius_km": 5}
                ],
            }
        )
    with pytest.raises(ValueError, match="pilot limit"):
        RiskPrediction(
            cell_id="cell-polar",
            risk_level=RiskLevel.SEVERE,
            predicted_at=datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc),
            latitude=-76.0,
            longitude=10.0,
        )

    # Antimeridian-crossing cell boundary is explicitly rejected.
    with pytest.raises(ValueError, match="antimeridian"):
        CellBoundary.from_raw(
            [[10.0, 175.0], [10.0, -175.0], [11.0, -175.0], [11.0, 175.0]]
        )
    with pytest.raises(ValueError, match="antimeridian"):
        CellBoundary.from_raw(
            {"min_lat": 10.0, "max_lat": 11.0, "min_lon": -170.0, "max_lon": 170.0}
        )

    # Valid non-crossing cell right next to +180° matches a user just across -180° (~2.2 km).
    engine, sms, _, _, _ = _make_engine()
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    near_antimeridian_pred = _sample_prediction(
        cell_id="cell-180",
        risk_level="Severe",
        latitude=10.0,
        longitude=179.99,
        cell_boundaries={
            "min_lat": 9.95,
            "max_lat": 10.05,
            "min_lon": 179.95,
            "max_lon": 179.99,
        },
        predicted_at="2026-12-17T11:50:00Z",
    )
    user_across_180 = _sample_user(
        user_id="u-across-180",
        saved_locations=[
            {
                "location_id": "loc-180",
                "name": "East Dateline",
                "latitude": 10.0,
                "longitude": -179.99,
                "alert_radius_km": 4.0,
                "risk_threshold": "High",
            }
        ],
    )
    summary = engine.process_predictions([near_antimeridian_pred], [user_across_180], now=now)
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1


def test_metric_validation_visibility_aqi_temperature_and_risk_score() -> None:
    ts = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    # Negative temperature is valid.
    valid = RiskPrediction(
        cell_id="cell-neg-temp",
        risk_level=RiskLevel.HIGH,
        predicted_at=ts,
        latitude=31.1,
        longitude=77.1,
        temperature=-25.5,
        visibility=0.0,
        aqi=0.0,
        risk_score=0.0,
    )
    assert valid.temperature == -25.5

    invalid_kwargs_list = [
        {"visibility": -0.1},
        {"aqi": -5},
        {"risk_score": -0.01},
        {"temperature": float("nan")},
        {"temperature": float("inf")},
        {"temperature": float("-inf")},
        {"visibility": float("nan")},
        {"aqi": float("inf")},
        {"risk_score": float("nan")},
        {"aqi": True},
    ]
    for bad in invalid_kwargs_list:
        with pytest.raises(ValueError):
            RiskPrediction(
                cell_id="cell-bad-metric",
                risk_level=RiskLevel.HIGH,
                predicted_at=ts,
                latitude=31.1,
                longitude=77.1,
                **bad,
            )


def test_alert_config_validation_rejects_invalid_values(monkeypatch) -> None:
    for bad_kwargs in (
        {"dedup_window_hours": 0},
        {"dedup_window_hours": -2},
        {"dedup_window_hours": True},
        {"max_prediction_age_minutes": 0},
        {"max_future_skew_minutes": -1},
        {"claim_timeout_seconds": 0},
        {"actionable_risk_levels": ()},
        {"actionable_risk_levels": ("Extreme",)},
        {"supported_languages": ()},
        {"supported_languages": ("fr",)},
        {"supported_languages": ("en", "hi"), "default_language": "ta"},
    ):
        with pytest.raises(ValueError):
            AlertConfig(**bad_kwargs)

    monkeypatch.setenv("WINTERGUARD_USE_MOCKS", "maybe")
    with pytest.raises(ValueError):
        AlertConfig.from_env()

    monkeypatch.setenv("WINTERGUARD_USE_MOCKS", "true")
    monkeypatch.setenv("WINTERGUARD_DEDUP_HOURS", "not-an-int")
    with pytest.raises(ValueError):
        AlertConfig.from_env()


def test_fencing_blocks_expired_worker_a_from_overwriting_worker_b_claim() -> None:
    store = InMemoryAlertHistoryStore()
    config = AlertConfig(claim_timeout_seconds=10)
    prediction = _sample_prediction(
        cell_id="cell-fence",
        risk_level="Severe",
        predicted_at="2026-12-17T11:50:00Z",
    )
    user = _sample_user(user_id="u-fence", channels=["sms"])
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    entered_a = threading.Event()
    release_a = threading.Event()
    sent_records: list[str] = []

    class _GateNotifier:
        channel = NotificationChannel.SMS
        supports_idempotency = True

        def send(self, u, alert):
            if len(sent_records) == 0:
                sent_records.append("worker-a-entered")
                entered_a.set()
                release_a.wait(timeout=5.0)
                return NotificationResult(
                    channel=NotificationChannel.SMS,
                    user_id=u.user_id,
                    recipient_masked="***3210",
                    status="sent",
                    provider="gate",
                )
            sent_records.append("worker-b-sent")
            return NotificationResult(
                channel=NotificationChannel.SMS,
                user_id=u.user_id,
                recipient_masked="***3210",
                status="sent",
                provider="gate",
            )

    engine = AlertEngine(
        config=config,
        notifiers=[_GateNotifier()],
        history_store=store,
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(
            engine.process_predictions, [prediction], [user], t0
        )
        assert entered_a.wait(timeout=2.0)

        # Worker A's 10s lease expires; Worker B claims at t0 + 15s and completes.
        summary_b = engine.process_predictions(
            [prediction], [user], now=t0 + timedelta(seconds=15)
        )
        assert summary_b.alerts_sent == 1
        assert summary_b.notifications_sent == 1

        # Worker A resumes and attempts to finalize with its expired claim token.
        release_a.set()
        summary_a = fut_a.result(timeout=5.0)

    assert summary_a.results[0].status == DeliveryStatus.FAILED.value
    assert summary_a.results[0].error_category == "stale_claim_fenced"

    # Worker B's newer claim (fencing_version=2, status='sent') remains intact.
    latest = store.get_latest_record(
        "u-fence", "cell-fence", RiskLevel.SEVERE, NotificationChannel.SMS
    )
    assert latest is not None
    assert latest.status == DeliveryStatus.SENT.value
    assert latest.fencing_version == 2
    assert len(store.records) == 1
    assert store.records[0].fencing_version == 2


def test_lease_renewal_keeps_slow_worker_claim_alive() -> None:
    store = InMemoryAlertHistoryStore()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    lease = store.try_claim_delivery(
        user_id="u-renew",
        cell_id="cell-renew",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        alert_id="a-1",
        claimed_at=t0,
        dedup_window=timedelta(hours=3),
        claim_ttl=timedelta(seconds=5),
    )
    assert lease is not None
    assert lease.fencing_version == 1

    # Valid owner can renew before expiry.
    renewed = store.renew_claim(
        user_id="u-renew",
        cell_id="cell-renew",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        claim_token=lease.claim_token,
        fencing_version=lease.fencing_version,
        renewed_at=t0 + timedelta(seconds=3),
        claim_ttl=timedelta(seconds=5),
    )
    assert renewed is not None
    assert renewed.expires_at == t0 + timedelta(seconds=8)

    # Stale token or wrong fencing version cannot renew.
    assert (
        store.renew_claim(
            user_id="u-renew",
            cell_id="cell-renew",
            risk_level=RiskLevel.HIGH,
            channel=NotificationChannel.SMS,
            claim_token="wrong-token",
            fencing_version=1,
            renewed_at=t0 + timedelta(seconds=4),
            claim_ttl=timedelta(seconds=5),
        )
        is None
    )

    # Engine background lease renewal keeps a slow notifier's claim active.
    class _SlowNotifier:
        channel = NotificationChannel.SMS
        supports_idempotency = True

        def send(self, u, alert):
            time.sleep(0.15)
            return NotificationResult(
                channel=NotificationChannel.SMS,
                user_id=u.user_id,
                recipient_masked="***3210",
                status="sent",
                provider="slow",
            )

    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=1, lease_renewal_interval_seconds=0.04),
        notifiers=[_SlowNotifier()],
        history_store=InMemoryAlertHistoryStore(),
    )
    summary = engine.process_predictions(
        [_sample_prediction(cell_id="cell-slow", predicted_at="2026-12-17T11:55:00Z")],
        [_sample_user(user_id="u-slow")],
        now=t0,
    )
    assert summary.alerts_sent == 1
    assert summary.notifications_sent == 1


def test_ambiguous_provider_outcome_blocks_auto_resend_until_reconciled() -> None:
    class _AmbiguousThenOkNotifier:
        channel = NotificationChannel.EMAIL
        supports_idempotency = True

        def __init__(self) -> None:
            self.ambiguous_mode = True
            self.calls = 0

        def send(self, u, alert):
            self.calls += 1
            if self.ambiguous_mode:
                return NotificationResult(
                    channel=NotificationChannel.EMAIL,
                    user_id=u.user_id,
                    recipient_masked="a***@example.com",
                    status=DeliveryStatus.AMBIGUOUS.value,
                    provider="flaky_ses",
                    error_category="provider_outcome_unknown",
                    detail="Provider timed out; acceptance unknown.",
                )
            return NotificationResult(
                channel=NotificationChannel.EMAIL,
                user_id=u.user_id,
                recipient_masked="a***@example.com",
                status=DeliveryStatus.SENT.value,
                provider="flaky_ses",
            )

    notifier = _AmbiguousThenOkNotifier()
    store = InMemoryAlertHistoryStore()
    outbox = InMemoryDeliveryOutbox()
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[notifier],
        history_store=store,
        outbox=outbox,
    )
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    pred = _sample_prediction(cell_id="cell-ambig", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-ambig", channels=["email"])

    first = engine.process_predictions([pred], [user], now=t0)
    assert first.ambiguous_deliveries == 1
    assert first.notifications_sent == 0
    assert len(outbox.list_unresolved()) == 1
    assert outbox.list_unresolved()[0].reason_category == "provider_outcome_unknown"

    # Even well past claim_timeout_seconds, engine must NOT auto-resend.
    notifier.ambiguous_mode = False
    after_lease = engine.process_predictions(
        [pred], [user], now=t0 + timedelta(minutes=15)
    )
    assert after_lease.duplicates_skipped == 1
    assert notifier.calls == 1

    # Reconciling as 'failed' with verified provider receipt unlocks retry.
    entry = outbox.list_unresolved()[0]
    evidence = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="ses-lookup-not-sent-001",
        actor="reconciler",
        user_id="u-ambig",
        cell_id="cell-ambig",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.EMAIL,
        intended_status=DeliveryStatus.FAILED.value,
        provider="flaky_ses",
    )
    assert store.reconcile_delivery(
        "u-ambig",
        "cell-ambig",
        RiskLevel.HIGH,
        NotificationChannel.EMAIL,
        DeliveryStatus.FAILED.value,
        t0 + timedelta(minutes=16),
        evidence,
    )
    assert outbox.mark_resolved(entry.entry_id, DeliveryStatus.FAILED.value, evidence)
    retried = engine.process_predictions(
        [pred], [user], now=t0 + timedelta(minutes=17)
    )
    assert retried.notifications_sent == 1
    assert notifier.calls == 2


def test_provider_accepted_then_persistence_failed_creates_outbox_and_marks_ambiguous() -> None:
    class _PartialFailStore(InMemoryAlertHistoryStore):
        def save_alert(self, record, *, expected_claim_token=None, expected_fencing_version=None) -> bool:
            raise RuntimeError("Transient write failure")

    sms = MockSMSNotifier()
    store = _PartialFailStore()
    outbox = InMemoryDeliveryOutbox()
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[sms],
        history_store=store,
        outbox=outbox,
    )
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    pred = _sample_prediction(cell_id="cell-outbox", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-outbox", channels=["sms"])

    first = engine.process_predictions([pred], [user], now=t0)
    assert first.ambiguous_deliveries == 1
    unresolved = outbox.list_unresolved()
    assert len(unresolved) == 1
    assert unresolved[0].reason_category == "provider_accepted_local_persist_failed"

    # Second run after lease expiry must still not resend.
    second = engine.process_predictions(
        [pred], [user], now=t0 + timedelta(minutes=5)
    )
    assert second.notifications_sent == 0
    assert len(sms.sent_notifications) == 1


def test_fail_closed_when_mock_mode_disabled(monkeypatch) -> None:
    prod_cfg = AlertConfig(use_mock_services=False)

    with pytest.raises(ValueError, match="use_mock_services=False"):
        AlertEngine(config=prod_cfg)

    monkeypatch.setenv("WINTERGUARD_USE_MOCKS", "false")
    env_prod_cfg = AlertConfig.from_env()
    with pytest.raises(ValueError, match="use_mock_services=False"):
        AlertEngine(config=env_prod_cfg)

    # Boolean attribute flags alone must NOT allow arbitrary unregistered objects.
    class _FlagOnlyTranslator:
        is_production_adapter = True

        def format_subject(self, user, prediction) -> str:
            return "Subject"

        def format_alert(self, user, prediction) -> str:
            return "Body"

    class _FlagOnlyNotifier:
        is_production_adapter = True
        supports_idempotency = True

        def __init__(self, channel: NotificationChannel) -> None:
            self.channel = channel

        def send(self, user, alert):
            return NotificationResult(
                channel=self.channel,
                user_id=user.user_id,
                recipient_masked="***0000",
                status="sent",
                provider=f"prod_{self.channel.value}",
            )

    class _FakeDurableStore:
        is_durable = True

        def try_claim_delivery(self, *args, **kwargs):
            return None

        def is_claim_active(self, *args, **kwargs) -> bool:
            return False

        def renew_claim(self, *args, **kwargs):
            return None

        def get_last_sent_at(self, *args, **kwargs):
            return None

        def save_alert(self, *args, **kwargs) -> bool:
            return True

        def mark_ambiguous(self, *args, **kwargs) -> bool:
            return True

        def reconcile_delivery(self, *args, **kwargs) -> bool:
            return True

        def get_latest_cell_prediction_at(self, cell_id):
            return None

        def record_cell_prediction_at(self, cell_id, predicted_at) -> None:
            return None

        def record_ambiguous(self, entry) -> None:
            return None

        def has_unresolved(self, user_id, cell_id, risk_level, channel) -> bool:
            return False

        def list_unresolved(self):
            return []

        def mark_resolved(self, entry_id, resolved_status, evidence) -> bool:
            return True

        def reconcile_atomic(self, **kwargs) -> bool:
            return True

    class _VerifierStub:
        def verify_and_consume(self, *args, **kwargs) -> bool:
            return False

    class _AuthorizerStub:
        def verify_and_consume(self, *args, **kwargs) -> bool:
            return False

    # Passing adapters directly without a ProductionAdapterRegistry fails closed.
    with pytest.raises(ValueError, match="ProductionAdapterRegistry"):
        AlertEngine(
            config=prod_cfg,
            translator=_FlagOnlyTranslator(),
            notifiers=[
                _FlagOnlyNotifier(NotificationChannel.SMS),
                _FlagOnlyNotifier(NotificationChannel.EMAIL),
                _FlagOnlyNotifier(NotificationChannel.VOICE),
            ],
            history_store=_FakeDurableStore(),
            outbox=_FakeDurableStore(),
        )

    # Registry rejects mocks, in-memory stores, placeholders, and missing capabilities.
    registry = ProductionAdapterRegistry()
    with pytest.raises(ValueError):
        registry.register_translator(MockTemplateTranslator())
    with pytest.raises(ValueError):
        registry.register_translator(AWSTranslateAdapter())
    with pytest.raises(ValueError):
        registry.register_notifier(MockSMSNotifier())
    with pytest.raises(ValueError):
        registry.register_notifier(DeduplicatingProviderFake())
    with pytest.raises(ValueError):
        registry.register_notifier(AWSSNSAdapter())
    with pytest.raises(ValueError):
        registry.register_notifier(AWSSESAdapter())
    with pytest.raises(ValueError):
        registry.register_notifier(MockVoiceNotifier(synthesizer=AWSPollyAdapter()))
    with pytest.raises(ValueError):
        registry.register_durable_store(InMemoryAlertHistoryStore())  # type: ignore[arg-type]

    class _NoIdemNotifier:
        channel = NotificationChannel.SMS
        supports_idempotency = False

        def send(self, user, alert):
            return None

    with pytest.raises(ValueError, match="supports_idempotency"):
        registry.register_notifier(_NoIdemNotifier())  # type: ignore[arg-type]

    # Incomplete registry (missing Voice or verifiers) fails closed.
    registry.register_translator(_FlagOnlyTranslator())
    registry.register_notifier(_FlagOnlyNotifier(NotificationChannel.SMS))
    registry.register_notifier(_FlagOnlyNotifier(NotificationChannel.EMAIL))
    registry.register_durable_store(_FakeDurableStore())
    registry.register_receipt_verifier(_VerifierStub())
    registry.register_operator_authorizer(_AuthorizerStub())
    with pytest.raises(ValueError, match="voice"):
        AlertEngine(config=prod_cfg, adapter_registry=registry)

    # Complete trusted registry succeeds.
    registry.register_notifier(_FlagOnlyNotifier(NotificationChannel.VOICE))
    prod_engine = AlertEngine(config=prod_cfg, adapter_registry=registry)
    assert prod_engine.config.use_mock_services is False

    # Mock mode remains enabled by default for local development.
    mock_engine = AlertEngine(config=AlertConfig(use_mock_services=True))
    assert mock_engine.config.use_mock_services is True


def test_idempotency_key_across_changed_timestamp_retry_and_risk_escalation() -> None:
    failing_email = MockEmailNotifier(should_fail=True)
    engine, _, email, _, _ = _make_engine(email=failing_email)
    t0 = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    user = _sample_user(user_id="u-idem-scope", channels=["email"])

    pred_1000 = _sample_prediction(
        cell_id="cell-idem-2",
        risk_level="High",
        predicted_at="2026-12-17T11:50:00Z",
    )
    pred_1005 = _sample_prediction(
        cell_id="cell-idem-2",
        risk_level="High",
        predicted_at="2026-12-17T11:55:00Z",
    )
    pred_escalated = _sample_prediction(
        cell_id="cell-idem-2",
        risk_level="Severe",
        predicted_at="2026-12-17T12:02:00Z",
    )

    # Attempt 1 fails -> Retry with same timestamp fails -> Retry with changed timestamp succeeds.
    engine.process_predictions([pred_1000], [user], now=t0)
    k_attempt1 = email.received_notifications[-1].idempotency_key

    engine.process_predictions([pred_1000], [user], now=t0 + timedelta(minutes=2))
    k_same_ts = email.received_notifications[-1].idempotency_key
    assert k_same_ts == k_attempt1

    failing_email.should_fail = False
    engine.process_predictions([pred_1005], [user], now=t0 + timedelta(minutes=5))
    k_changed_ts = email.sent_notifications[-1].idempotency_key
    assert k_changed_ts == k_attempt1

    # Risk escalation (High -> Severe) produces a distinct delivery & idempotency key.
    esc_summary = engine.process_predictions(
        [pred_escalated], [user], now=t0 + timedelta(minutes=10)
    )
    assert esc_summary.notifications_sent == 1
    k_escalated = email.sent_notifications[-1].idempotency_key
    assert k_escalated != k_attempt1

    # After 3h dedup window expires, High gets a fresh delivery cycle idempotency key.
    after_window = engine.process_predictions(
        [_sample_prediction(cell_id="cell-idem-2", risk_level="High", predicted_at="2026-12-17T15:00:00Z")],
        [user],
        now=t0 + timedelta(hours=3, minutes=5),
    )
    assert after_window.notifications_sent == 1
    k_new_cycle = email.sent_notifications[-1].idempotency_key
    assert k_new_cycle != k_attempt1


def test_geo_rejects_long_edges_and_elongated_cells() -> None:
    # Long edge > 50 km (0.6° latitude ≈ 66.7 km).
    with pytest.raises(ValueError, match="edge length"):
        CellBoundary.from_raw(
            {"min_lat": 31.0, "max_lat": 31.6, "min_lon": 77.0, "max_lon": 77.3}
        )

    # Elongated cell > 10:1 aspect ratio (~33.4 km tall vs ~0.95 km wide).
    with pytest.raises(ValueError, match="aspect ratio"):
        CellBoundary.from_raw(
            {"min_lat": 31.0, "max_lat": 31.3, "min_lon": 77.0, "max_lon": 77.01}
        )


def test_geo_locations_close_to_alert_radius_threshold() -> None:
    engine, sms, _, _, _ = _make_engine()
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    # Cell edge at lon = 77.1500; at lat = 31.1000, 1° lon ≈ 95.21 km.
    # 4.0 km west of 77.1500 is ~0.04201° -> lon ≈ 77.10799.
    pred = _sample_prediction(
        cell_id="cell-thresh-geo",
        risk_level="High",
        latitude=31.1000,
        longitude=77.1700,
        cell_boundaries={
            "min_lat": 31.0800,
            "max_lat": 31.1200,
            "min_lon": 77.1500,
            "max_lon": 77.1900,
        },
        predicted_at="2026-12-17T11:50:00Z",
    )
    # Just inside 4.0 km (~3.90 km from west edge) vs just outside (~4.10 km).
    dist_inside = haversine_km(31.1000, 77.1090, 31.1000, 77.1500)
    dist_outside = haversine_km(31.1000, 77.1070, 31.1000, 77.1500)
    assert dist_inside < 4.0 < dist_outside

    users = [
        _sample_user(
            user_id="u-just-in",
            saved_locations=[
                {
                    "location_id": "l-in",
                    "name": "Just Inside",
                    "latitude": 31.1000,
                    "longitude": 77.1090,
                    "alert_radius_km": 4.0,
                    "risk_threshold": "High",
                }
            ],
        ),
        _sample_user(
            user_id="u-just-out",
            saved_locations=[
                {
                    "location_id": "l-out",
                    "name": "Just Outside",
                    "latitude": 31.1000,
                    "longitude": 77.1070,
                    "alert_radius_km": 4.0,
                    "risk_threshold": "High",
                }
            ],
        ),
    ]

    summary = engine.process_predictions([pred], users, now=now)
    assert summary.alerts_sent == 1
    assert [n.user_id for n in sms.sent_notifications] == ["u-just-in"]


class _FakeClock:
    def __init__(self, start: datetime) -> None:
        self._lock = threading.Lock()
        self._now = start

    def __call__(self) -> datetime:
        with self._lock:
            return self._now

    def advance(self, **kwargs) -> datetime:
        with self._lock:
            self._now = self._now + timedelta(**kwargs)
            return self._now


def test_expired_worker_and_competing_worker_share_idempotency_key_single_physical_delivery() -> None:
    store = InMemoryAlertHistoryStore()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    clock = _FakeClock(t0)

    entered_a = threading.Event()
    release_a = threading.Event()
    observed_keys: list[str] = []
    first_call = True

    def _hook(user, alert) -> None:
        nonlocal first_call
        observed_keys.append(alert.idempotency_key)
        if first_call:
            first_call = False
            entered_a.set()
            release_a.wait(timeout=5.0)

    provider = DeduplicatingProviderFake(
        channel=NotificationChannel.SMS,
        before_commit_hook=_hook,
    )
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[provider],
        history_store=store,
        clock=clock,
    )
    pred = _sample_prediction(cell_id="cell-dedup-prov", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-dedup-prov", channels=["sms"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(engine.process_predictions, [pred], [user])
        assert entered_a.wait(timeout=2.0)

        # Worker A's lease expires; Worker B claims and sends using the SAME idempotency key.
        clock.advance(seconds=15)
        summary_b = engine.process_predictions([pred], [user])
        assert summary_b.alerts_sent == 1

        release_a.set()
        summary_a = fut_a.result(timeout=5.0)

    assert len(observed_keys) == 2
    assert observed_keys[0] == observed_keys[1]
    assert len(provider.physical_deliveries) == 1
    assert provider.deduplicated_hits >= 1
    assert summary_a.results[0].error_category == "stale_claim_fenced"


def test_heartbeat_slow_notifier_and_competing_worker_with_provider_dedup() -> None:
    store = InMemoryAlertHistoryStore()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    clock = _FakeClock(t0)

    entered = threading.Event()
    renewed_twice = threading.Event()
    real_renew = store.renew_claim
    renew_calls = 0

    def _counting_renew(*args, **kwargs):
        nonlocal renew_calls
        clock.advance(seconds=0.4)
        res = real_renew(*args, **kwargs)
        renew_calls += 1
        if renew_calls >= 3:
            renewed_twice.set()
        return res

    store.renew_claim = _counting_renew  # type: ignore[method-assign]

    def _slow_hook(user, alert) -> None:
        entered.set()
        # Wait until heartbeat has extended the 1-second lease past 1.2s total elapsed.
        assert renewed_twice.wait(timeout=3.0)

    provider = DeduplicatingProviderFake(
        channel=NotificationChannel.SMS,
        before_commit_hook=_slow_hook,
    )
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=1, lease_renewal_interval_seconds=0.02),
        notifiers=[provider],
        history_store=store,
        clock=clock,
    )
    pred = _sample_prediction(cell_id="cell-hb", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-hb", channels=["sms"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(engine.process_predictions, [pred], [user])
        assert entered.wait(timeout=2.0)

        # Competing worker attempts while Worker A's heartbeat is renewing the lease.
        competing = engine.process_predictions([pred], [user])
        assert competing.duplicates_skipped == 1
        assert competing.notifications_sent == 0

        summary_a = fut_a.result(timeout=5.0)

    assert summary_a.alerts_sent == 1
    assert summary_a.notifications_sent == 1
    assert len(provider.physical_deliveries) == 1


def test_heartbeat_renewal_exception_and_delay_mark_ambiguous_no_pii_leak(caplog, capsys) -> None:
    secret_phone = "+919876543210"
    secret_cred = "AKIAHEARTBEATSECRET"

    # Case 1: Renewal exception while request is in progress -> marked ambiguous, no PII leaked.
    store1 = InMemoryAlertHistoryStore()
    outbox1 = InMemoryDeliveryOutbox()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    def _boom_renew(*args, **kwargs):
        raise RuntimeError(f"Renewal error for {secret_phone} {secret_cred}")

    store1.renew_claim = _boom_renew  # type: ignore[method-assign]

    class _SlowMockSMS(MockSMSNotifier):
        def send(self, u, alert):
            time.sleep(0.08)
            return super().send(u, alert)

    engine1 = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=1, lease_renewal_interval_seconds=0.02),
        notifiers=[_SlowMockSMS()],
        history_store=store1,
        outbox=outbox1,
    )
    pred = _sample_prediction(cell_id="cell-hb-err", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-hb-err", phone=secret_phone, channels=["sms"])

    with caplog.at_level(logging.DEBUG):
        summary1 = engine1.process_predictions([pred], [user], now=t0)

    captured_err = capsys.readouterr().err
    assert secret_phone not in caplog.text and secret_cred not in caplog.text
    assert secret_phone not in captured_err and secret_cred not in captured_err
    assert summary1.ambiguous_deliveries == 1
    assert summary1.results[0].status == DeliveryStatus.AMBIGUOUS.value
    assert summary1.results[0].error_category == "lease_renewal_error"
    assert len(outbox1.list_unresolved()) == 1

    # Retrying blindly does not resend ambiguous delivery.
    retry1 = engine1.process_predictions([pred], [user], now=t0 + timedelta(minutes=10))
    assert retry1.notifications_sent == 0
    assert retry1.duplicates_skipped == 1

    # Case 2: Renewal delay returns None -> marked ambiguous and not blindly retried.
    store2 = InMemoryAlertHistoryStore()
    outbox2 = InMemoryDeliveryOutbox()
    store2.renew_claim = (lambda *args, **kwargs: None)  # type: ignore[method-assign]
    engine2 = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=1, lease_renewal_interval_seconds=0.02),
        notifiers=[_SlowMockSMS()],
        history_store=store2,
        outbox=outbox2,
    )
    summary2 = engine2.process_predictions([pred], [user], now=t0)
    assert summary2.ambiguous_deliveries == 1
    assert summary2.results[0].error_category == "lease_lost"
    assert len(outbox2.list_unresolved()) == 1


def test_lease_checked_before_send_aborts_if_expired_prior_to_provider() -> None:
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    clock = _FakeClock(t0)
    provider = DeduplicatingProviderFake(channel=NotificationChannel.SMS)

    class _SlowTranslator(MockTemplateTranslator):
        def format_alert(self, user, prediction) -> str:
            clock.advance(seconds=15)  # Lease expires during message formatting
            return super().format_alert(user, prediction)

    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        translator=_SlowTranslator(),
        notifiers=[provider],
        clock=clock,
    )
    pred = _sample_prediction(cell_id="cell-pre-send", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-pre-send", channels=["sms"])

    summary = engine.process_predictions([pred], [user])
    assert summary.notifications_failed == 1
    assert summary.results[0].error_category == "lease_lost_before_send"
    assert len(provider.physical_deliveries) == 0


def test_fail_closed_when_outbox_or_both_stores_fail_across_lease_expiry() -> None:
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    pred = _sample_prediction(cell_id="cell-dual-fail", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-dual-fail", channels=["sms"])

    # Subcase A: Outbox write fails while history mark_ambiguous succeeds.
    class _FailingOutbox(InMemoryDeliveryOutbox):
        def record_ambiguous(self, entry) -> None:
            raise RuntimeError("Outbox unavailable")

    class _AmbigProvider:
        channel = NotificationChannel.SMS
        supports_idempotency = True

        def send(self, u, alert):
            return NotificationResult(
                channel=NotificationChannel.SMS,
                user_id=u.user_id,
                recipient_masked="***3210",
                status=DeliveryStatus.AMBIGUOUS.value,
                provider="ambig_prov",
            )

    engine_outbox_fail = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[_AmbigProvider()],
        history_store=InMemoryAlertHistoryStore(),
        outbox=_FailingOutbox(),
    )
    s_outbox = engine_outbox_fail.process_predictions([pred], [user], now=t0)
    assert s_outbox.ambiguous_deliveries == 1
    # After lease expiry, history_store's 'ambiguous' state blocks retry.
    s_outbox_after = engine_outbox_fail.process_predictions(
        [pred], [user], now=t0 + timedelta(minutes=10)
    )
    assert s_outbox_after.duplicates_skipped == 1

    # Subcase B: BOTH history write AND outbox write fail after provider accepted!
    class _BothFailStore(InMemoryAlertHistoryStore):
        def save_alert(self, record, *, expected_claim_token=None, expected_fencing_version=None) -> bool:
            raise RuntimeError("History DB down")

    sms = MockSMSNotifier()
    engine_both_fail = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[sms],
        history_store=_BothFailStore(),
        outbox=_FailingOutbox(),
    )
    s_both = engine_both_fail.process_predictions([pred], [user], now=t0)
    assert s_both.recovery_required_deliveries == 1
    assert s_both.results[0].error_category == "recovery_required"
    assert len(sms.sent_notifications) == 1

    # Even after lease expiry, engine fails closed and never resends.
    s_both_after = engine_both_fail.process_predictions(
        [pred], [user], now=t0 + timedelta(minutes=15)
    )
    assert s_both_after.recovery_required_deliveries == 1
    assert s_both_after.results[0].error_category == "recovery_required"
    assert len(sms.sent_notifications) == 1


def test_expired_owner_cannot_finalize_even_without_replacement_claim() -> None:
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    clock = _FakeClock(t0)
    store = InMemoryAlertHistoryStore()
    outbox = InMemoryDeliveryOutbox()

    class _ExpirySimNotifier(MockSMSNotifier):
        def send(self, u, alert):
            clock.advance(seconds=15)  # Exceeds 10s lease while inside send; no worker B!
            return super().send(u, alert)

    sms = _ExpirySimNotifier()
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[sms],
        history_store=store,
        outbox=outbox,
        clock=clock,
    )
    pred = _sample_prediction(cell_id="cell-no-replace", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-no-replace", channels=["sms"])

    # Provider succeeded on expired claim -> MUST become ambiguous + outbox, NEVER retryable failure.
    summary = engine.process_predictions([pred], [user])
    assert summary.ambiguous_deliveries == 1
    assert summary.results[0].status == DeliveryStatus.AMBIGUOUS.value
    assert summary.results[0].error_category == "stale_claim_ambiguous"
    assert not store.records
    latest = store.get_latest_record(
        "u-no-replace", "cell-no-replace", RiskLevel.HIGH, NotificationChannel.SMS
    )
    assert latest is not None and latest.status == DeliveryStatus.CLAIMED.value
    assert len(outbox.list_unresolved()) == 1

    # Subsequent retry attempt must be blocked automatically.
    retry = engine.process_predictions([pred], [user])
    assert retry.notifications_sent == 0
    assert retry.duplicates_skipped == 1
    assert len(sms.sent_notifications) == 1


def test_reconciliation_evidence_idempotency_concurrency_and_partial_crash_recovery() -> None:
    with pytest.raises(ValueError):
        ReconciliationEvidence(
            source="guess",
            reference_id="r1",
            actor="op",
            user_id="u",
            cell_id="c",
            risk_level=RiskLevel.HIGH,
            channel=NotificationChannel.SMS,
            intended_status="sent",
        )
    with pytest.raises(ValueError):
        ReconciliationEvidence(
            source="operator_override",
            reference_id="t1",
            actor="op",
            user_id="u",
            cell_id="c",
            risk_level=RiskLevel.HIGH,
            channel=NotificationChannel.SMS,
            intended_status="sent",
            note="",
        )

    store = InMemoryAlertHistoryStore()
    outbox = InMemoryDeliveryOutbox()
    verifier = InMemoryProviderReceiptRegistry()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    class _AmbigNotifier:
        channel = NotificationChannel.EMAIL
        supports_idempotency = True

        def send(self, u, alert):
            return NotificationResult(
                channel=NotificationChannel.EMAIL,
                user_id=u.user_id,
                recipient_masked="a***@example.com",
                status=DeliveryStatus.AMBIGUOUS.value,
                provider="ambig_ses",
            )

    engine = AlertEngine(
        notifiers=[_AmbigNotifier()],
        history_store=store,
        outbox=outbox,
        receipt_verifier=verifier,
    )
    pred = _sample_prediction(cell_id="cell-rec", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-rec", channels=["email"])
    engine.process_predictions([pred], [user], now=t0)
    assert len(outbox.list_unresolved()) == 1

    verifier.register_receipt(
        receipt_id="ses-msg-999",
        provider="ambig_ses",
        user_id="u-rec",
        cell_id="cell-rec",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.EMAIL,
        status=DeliveryStatus.SENT.value,
    )
    evidence = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="ses-msg-999",
        actor="reconciler_job",
        user_id="u-rec",
        cell_id="cell-rec",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.EMAIL,
        intended_status=DeliveryStatus.SENT.value,
        provider="ambig_ses",
    )

    # Simulate partial crash: history reconciles first, outbox still unresolved.
    assert store.reconcile_delivery(
        "u-rec",
        "cell-rec",
        RiskLevel.HIGH,
        NotificationChannel.EMAIL,
        DeliveryStatus.SENT.value,
        t0 + timedelta(minutes=2),
        evidence,
    )
    assert len(outbox.list_unresolved()) == 1

    # Concurrent reconciliation calls converge idempotently and complete outbox resolution.
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(
            pool.map(
                lambda _: engine.reconcile_ambiguous_delivery(
                    user_id="u-rec",
                    cell_id="cell-rec",
                    risk_level=RiskLevel.HIGH,
                    channel=NotificationChannel.EMAIL,
                    resolved_status=DeliveryStatus.SENT.value,
                    evidence=evidence,
                    reconciled_at=t0 + timedelta(minutes=3),
                ),
                range(4),
            )
        )
    assert all(outcomes)
    assert len(outbox.list_unresolved()) == 0
    assert len(store.records) == 1

    # Conflicting status transition is rejected.
    bad_conflict_evidence = replace_evidence_status(evidence, DeliveryStatus.FAILED.value)
    assert not engine.reconcile_ambiguous_delivery(
        user_id="u-rec",
        cell_id="cell-rec",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.EMAIL,
        resolved_status=DeliveryStatus.FAILED.value,
        evidence=bad_conflict_evidence,
    )


def test_translation_failure_with_history_persistence_failure_does_not_abort_healthy_user() -> None:
    class _BrokenForOneTranslator(MockTemplateTranslator):
        def format_alert(self, user, prediction) -> str:
            if user.user_id == "u-trans-fail":
                raise RuntimeError("Translate crash +919000111222")
            return super().format_alert(user, prediction)

    class _FailOnTranslationStore(InMemoryAlertHistoryStore):
        def save_alert(self, record, *, expected_claim_token=None, expected_fencing_version=None) -> bool:
            if record.user_id == "u-trans-fail":
                raise RuntimeError("History save failed during translation recovery")
            return super().save_alert(
                record,
                expected_claim_token=expected_claim_token,
                expected_fencing_version=expected_fencing_version,
            )

    sms = MockSMSNotifier()
    engine = AlertEngine(
        translator=_BrokenForOneTranslator(),
        notifiers=[sms],
        history_store=_FailOnTranslationStore(),
    )
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    pred = _sample_prediction(cell_id="cell-trans-rec", predicted_at="2026-12-17T11:50:00Z")
    users = [
        _sample_user(user_id="u-trans-fail", channels=["sms"]),
        _sample_user(user_id="u-healthy-next", channels=["sms"]),
    ]

    summary = engine.process_predictions([pred], users, now=now)
    assert summary.alerts_failed == 1
    assert summary.alerts_sent == 1
    assert len(sms.sent_notifications) == 1
    assert sms.sent_notifications[0].user_id == "u-healthy-next"
    assert summary.results[0].error_category == "translation_and_persistence_error"
    assert "+919000111222" not in summary.results[0].detail


def replace_evidence_status(
    ev: ReconciliationEvidence, new_status: str
) -> ReconciliationEvidence:
    return ReconciliationEvidence(
        source=ev.source,
        reference_id=ev.reference_id,
        actor=ev.actor,
        user_id=ev.user_id,
        cell_id=ev.cell_id,
        risk_level=ev.risk_level,
        channel=ev.channel,
        intended_status=new_status,
        provider=ev.provider,
        idempotency_key=ev.idempotency_key,
        note=ev.note,
    )


def _analytical_spherical_cross_track_km(
    p_lat: float,
    p_lon: float,
    boundary: CellBoundary,
) -> float:
    """Independent analytical spherical trigonometry geodesic distance reference."""
    earth_r = 6371.0

    def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        d_lam = math.radians(lon2 - lon1)
        y = math.sin(d_lam) * math.cos(phi2)
        x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lam)
        return math.atan2(y, x)

    def _central_angle(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        return haversine_km(lat1, lon1, lat2, lon2) / earth_r

    verts = boundary.vertices
    min_d = float("inf")
    for i in range(len(verts)):
        a_lat, a_lon = verts[i]
        b_lat, b_lon = verts[(i + 1) % len(verts)]

        delta_ab = _central_angle(a_lat, a_lon, b_lat, b_lon)
        delta_ap = _central_angle(a_lat, a_lon, p_lat, p_lon)
        delta_bp = _central_angle(b_lat, b_lon, p_lat, p_lon)
        if delta_ab <= 1e-12:
            min_d = min(min_d, delta_ap * earth_r)
            continue

        theta_ab = _bearing(a_lat, a_lon, b_lat, b_lon)
        theta_ap = _bearing(a_lat, a_lon, p_lat, p_lon)
        d_xt = math.asin(max(-1.0, min(1.0, math.sin(delta_ap) * math.sin(theta_ap - theta_ab))))

        # Along-track distance from A to closest point on great circle AB.
        cos_xt = math.cos(d_xt)
        if abs(cos_xt) <= 1e-12:
            d_at = 0.0
        else:
            d_at = math.acos(max(-1.0, min(1.0, math.cos(delta_ap) / cos_xt)))

        # Check projection direction from A toward B and that it lies on [0, delta_ab].
        if math.cos(theta_ap - theta_ab) >= 0.0 and d_at <= delta_ab:
            edge_d = abs(d_xt) * earth_r
        else:
            edge_d = min(delta_ap, delta_bp) * earth_r

        if edge_d < min_d:
            min_d = edge_d
    return min_d


def test_geodesic_distance_matches_independent_analytical_reference() -> None:
    # Test Equator (0°), Mid (31.1°), Sub-Arctic (60°), and High-Pilot (74.5°) across E-W, N-S, diagonal edges.
    cases = [
        (
            CellBoundary.from_raw({"min_lat": -0.1, "max_lat": 0.1, "min_lon": 10.0, "max_lon": 10.3}),
            0.0,
            9.96,
        ),
        (
            CellBoundary.from_raw({"min_lat": 31.0, "max_lat": 31.2, "min_lon": 77.0, "max_lon": 77.3}),
            31.25,
            77.15,
        ),
        (
            CellBoundary.from_raw([[60.0, 20.0], [60.2, 20.4], [60.35, 20.1], [60.15, 19.8]]),
            60.02,
            20.32,
        ),
        (
            CellBoundary.from_raw({"min_lat": 74.2, "max_lat": 74.5, "min_lon": 15.0, "max_lon": 16.2}),
            74.60,
            15.60,
        ),
    ]

    for boundary, q_lat, q_lon in cases:
        computed_km = min_distance_to_boundary_km(q_lat, q_lon, boundary)
        analytical_km = _analytical_spherical_cross_track_km(q_lat, q_lon, boundary)
        assert abs(computed_km - analytical_km) < 1e-9  # exact analytical agreement

    # Threshold boundary test at 74.4° latitude (4.0 km radius).
    polar_edge = CellBoundary.from_raw(
        {"min_lat": 74.2, "max_lat": 74.4, "min_lon": 15.0, "max_lon": 16.0}
    )
    assert min_distance_to_boundary_km(74.435, 15.5, polar_edge) < 4.0
    assert min_distance_to_boundary_km(74.437, 15.5, polar_edge) > 4.0


def test_reconciliation_rejects_fabricated_reused_mismatched_and_conflicting_evidence() -> None:
    store = InMemoryAlertHistoryStore()
    outbox = InMemoryDeliveryOutbox()
    verifier = InMemoryProviderReceiptRegistry()
    authorizer = InMemoryOperatorDecisionRegistry()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    class _AmbigSMS:
        channel = NotificationChannel.SMS
        supports_idempotency = True

        def send(self, u, alert):
            return NotificationResult(
                channel=NotificationChannel.SMS,
                user_id=u.user_id,
                recipient_masked="***3210",
                status=DeliveryStatus.AMBIGUOUS.value,
                provider="mock_sns",
            )

    engine = AlertEngine(
        notifiers=[_AmbigSMS()],
        history_store=store,
        outbox=outbox,
        receipt_verifier=verifier,
        operator_authorizer=authorizer,
    )
    pred_a = _sample_prediction(cell_id="cell-ev-a", predicted_at="2026-12-17T11:50:00Z")
    pred_b = _sample_prediction(cell_id="cell-ev-b", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-ev", channels=["sms"])
    engine.process_predictions([pred_a, pred_b], [user], now=t0)

    # 1. Caller-fabricated receipt (not registered in trusted verifier) is rejected.
    fabricated = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="fabricated-receipt-1",
        actor="caller",
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="mock_sns",
    )
    res_fab = engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="sent",
        evidence=fabricated,
    )
    assert not res_fab
    assert res_fab.error_category == "unverified_evidence"

    # 2. Register legitimate receipt for cell-ev-a; mismatched provider/cell/status rejected.
    verifier.register_receipt(
        receipt_id="real-rcpt-a",
        provider="mock_sns",
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        status="sent",
    )
    mismatched_provider = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="real-rcpt-a",
        actor="reconciler",
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="wrong_provider",
    )
    assert not engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="sent",
        evidence=mismatched_provider,
    )

    valid_a = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="real-rcpt-a",
        actor="reconciler",
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="mock_sns",
    )
    assert engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-a",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="sent",
        evidence=valid_a,
    )

    # 3. Replay of real-rcpt-a for cell-ev-b is rejected.
    replay_b = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="real-rcpt-a",
        actor="reconciler",
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="mock_sns",
    )
    assert not engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="sent",
        evidence=replay_b,
    )

    # 4. Fabricated operator override is rejected; audited decision succeeds.
    unregistered_op = ReconciliationEvidence(
        source="operator_override",
        reference_id="ticket-fake",
        actor="op-1",
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="failed",
        note="Manual override without audit entry",
    )
    assert not engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="failed",
        evidence=unregistered_op,
    )

    authorizer.record_decision(
        decision_id="ticket-audit-42",
        operator_id="op-oncall",
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="failed",
        audit_reason="Verified no SMS gateway log for key",
    )
    audited_op = ReconciliationEvidence(
        source="operator_override",
        reference_id="ticket-audit-42",
        actor="op-oncall",
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="failed",
        note="Verified no SMS gateway log for key",
    )
    assert engine.reconcile_ambiguous_delivery(
        user_id="u-ev",
        cell_id="cell-ev-b",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="failed",
        evidence=audited_op,
    )


def test_recovery_guard_retained_when_reconciliation_fails_across_expiry_and_retry() -> None:
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    clock = _FakeClock(t0)

    class _BothFailStore(InMemoryAlertHistoryStore):
        def save_alert(self, record, *, expected_claim_token=None, expected_fencing_version=None) -> bool:
            raise RuntimeError("History DB offline")

    class _FailThenFixOutbox(InMemoryDeliveryOutbox):
        def __init__(self) -> None:
            super().__init__()
            self.fail_writes = True

        def record_ambiguous(self, entry) -> None:
            if self.fail_writes:
                raise RuntimeError("Outbox DB offline")
            super().record_ambiguous(entry)

        def mark_resolved(self, entry_id, resolved_status, evidence) -> bool:
            if self.fail_writes:
                raise RuntimeError("Outbox resolve offline")
            return super().mark_resolved(entry_id, resolved_status, evidence)

    sms = MockSMSNotifier()
    verifier = InMemoryProviderReceiptRegistry()
    outbox = _FailThenFixOutbox()
    engine = AlertEngine(
        config=AlertConfig(claim_timeout_seconds=10),
        notifiers=[sms],
        history_store=_BothFailStore(),
        outbox=outbox,
        clock=clock,
        receipt_verifier=verifier,
    )
    pred = _sample_prediction(cell_id="cell-guard", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-guard", channels=["sms"])

    first = engine.process_predictions([pred], [user])
    assert first.recovery_required_deliveries == 1

    # Reconciliation fails because history_store raises -> recovery guard MUST remain!
    verifier.register_receipt(
        receipt_id="rcpt-guard-1",
        provider="mock_sns",
        user_id="u-guard",
        cell_id="cell-guard",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        status="sent",
    )
    evidence = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="rcpt-guard-1",
        actor="reconciler",
        user_id="u-guard",
        cell_id="cell-guard",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="mock_sns",
    )
    rec_res = engine.reconcile_ambiguous_delivery(
        user_id="u-guard",
        cell_id="cell-guard",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        resolved_status="sent",
        evidence=evidence,
    )
    assert not rec_res

    # Advance past lease expiry and retry: recovery barrier must still halt!
    clock.advance(seconds=30)
    retry = engine.process_predictions([pred], [user])
    assert retry.recovery_required_deliveries == 1
    assert retry.results[0].error_category == "recovery_required"
    assert len(sms.sent_notifications) == 1


def test_concurrent_reconciliation_across_separate_engines_and_atomic_outbox() -> None:
    store = InMemoryAlertHistoryStore()
    outbox = InMemoryDeliveryOutbox()
    verifier = InMemoryProviderReceiptRegistry()
    authorizer = InMemoryOperatorDecisionRegistry()
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    class _AmbigVoice:
        channel = NotificationChannel.VOICE
        supports_idempotency = True

        def send(self, u, alert):
            return NotificationResult(
                channel=NotificationChannel.VOICE,
                user_id=u.user_id,
                recipient_masked="***3210",
                status=DeliveryStatus.AMBIGUOUS.value,
                provider="mock_voice",
            )

    engine_1 = AlertEngine(
        notifiers=[_AmbigVoice()],
        history_store=store,
        outbox=outbox,
        receipt_verifier=verifier,
        operator_authorizer=authorizer,
    )
    engine_2 = AlertEngine(
        notifiers=[_AmbigVoice()],
        history_store=store,
        outbox=outbox,
        receipt_verifier=verifier,
        operator_authorizer=authorizer,
    )

    pred = _sample_prediction(cell_id="cell-shared-eng", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-shared-eng", channels=["voice"])
    engine_1.process_predictions([pred], [user], now=t0)
    assert len(outbox.list_unresolved()) == 1

    # Conflicting history failure must NOT mutate outbox state.
    verifier.register_receipt(
        receipt_id="rcpt-ok",
        provider="mock_voice",
        user_id="u-shared-eng",
        cell_id="cell-shared-eng",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.VOICE,
        status="sent",
    )
    verifier.register_receipt(
        receipt_id="rcpt-conflict",
        provider="mock_voice",
        user_id="u-shared-eng",
        cell_id="cell-shared-eng",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.VOICE,
        status="failed",
    )
    ev_sent = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="rcpt-ok",
        actor="reconciler",
        user_id="u-shared-eng",
        cell_id="cell-shared-eng",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.VOICE,
        intended_status="sent",
        provider="mock_voice",
    )
    ev_failed = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="rcpt-conflict",
        actor="reconciler",
        user_id="u-shared-eng",
        cell_id="cell-shared-eng",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.VOICE,
        intended_status="failed",
        provider="mock_voice",
    )

    # Concurrent reconciliation across TWO separate AlertEngine instances with conflicting decisions.
    def _reconcile(eng_and_ev):
        eng, ev = eng_and_ev
        return eng.reconcile_ambiguous_delivery(
            user_id="u-shared-eng",
            cell_id="cell-shared-eng",
            risk_level=RiskLevel.HIGH,
            channel=NotificationChannel.VOICE,
            resolved_status=ev.intended_status,
            evidence=ev,
            reconciled_at=t0 + timedelta(minutes=2),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_reconcile, [(engine_1, ev_sent), (engine_2, ev_failed)]))

    # Exactly one decision wins and both history and outbox agree on that status.
    wins = [r for r in results if r.reconciled]
    losses = [r for r in results if not r.reconciled]
    assert len(wins) == 1
    assert len(losses) == 1
    assert len(outbox.list_unresolved()) == 0
    resolved_entry = outbox.list_all()[0]
    latest_hist = store.get_latest_record(
        "u-shared-eng", "cell-shared-eng", RiskLevel.HIGH, NotificationChannel.VOICE
    )
    assert latest_hist is not None
    assert resolved_entry.resolved_status == latest_hist.status


def test_enabled_channels_enforced_at_delivery_and_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WINTERGUARD_ENABLED_CHANNELS", "sms,email")
    cfg = AlertConfig.from_env()
    assert cfg.enabled_channels == ("sms", "email")

    engine = AlertEngine(config=cfg)
    now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
    pred = _sample_prediction(cell_id="cell-dis", predicted_at="2026-12-17T11:50:00Z")
    user = _sample_user(user_id="u-dis", channels=["sms", "email", "voice"])

    summary = engine.process_predictions([pred], [user], now=now)
    assert summary.notifications_sent == 2
    assert summary.notifications_failed == 1
    voice_results = [r for r in summary.results if r.channel == NotificationChannel.VOICE]
    assert len(voice_results) == 1
    assert voice_results[0].error_category == "channel_disabled"
    assert len(engine.notifiers[NotificationChannel.VOICE].sent_notifications) == 0  # type: ignore[attr-defined]

    # Disable SMS and Email too -> only disabled channel errors, zero deliveries.
    voice_only_engine = AlertEngine(config=AlertConfig(enabled_channels=("voice",)))
    s2 = voice_only_engine.process_predictions(
        [pred], [_sample_user(user_id="u-no-sms-email", channels=["sms", "email"])], now=now
    )
    assert s2.alerts_failed == 1
    assert s2.notifications_sent == 0
    assert all(r.error_category == "channel_disabled" for r in s2.results)

    monkeypatch.setenv("WINTERGUARD_ENABLED_CHANNELS", "push")
    with pytest.raises(ValueError, match="Unsupported channel"):
        AlertConfig.from_env()


def test_reconciliation_sanitizes_storage_exceptions_with_pii_and_credentials(caplog) -> None:
    secret_phone = "+919911223344"
    secret_email = "leaked.user@example.org"
    secret_cred = "AKIARECONCILESECRET99"

    class _LeakyStore(InMemoryAlertHistoryStore):
        def reconcile_delivery(self, *args, **kwargs) -> bool:
            raise RuntimeError(
                f"Storage error for {secret_phone} {secret_email} {secret_cred}"
            )

    verifier = InMemoryProviderReceiptRegistry()
    verifier.register_receipt(
        receipt_id="rcpt-priv-1",
        provider="mock_sns",
        user_id="u-priv-rec",
        cell_id="cell-priv-rec",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        status="sent",
    )
    engine = AlertEngine(history_store=_LeakyStore(), receipt_verifier=verifier)
    ev = ReconciliationEvidence(
        source="provider_receipt",
        reference_id="rcpt-priv-1",
        actor="reconciler",
        user_id="u-priv-rec",
        cell_id="cell-priv-rec",
        risk_level=RiskLevel.HIGH,
        channel=NotificationChannel.SMS,
        intended_status="sent",
        provider="mock_sns",
    )

    with caplog.at_level(logging.DEBUG):
        res = engine.reconcile_ambiguous_delivery(
            user_id="u-priv-rec",
            cell_id="cell-priv-rec",
            risk_level=RiskLevel.HIGH,
            channel=NotificationChannel.SMS,
            resolved_status="sent",
            evidence=ev,
        )

    assert not res
    assert res.error_category == "reconciliation_storage_error"
    assert res.correlation_id.startswith("corr-")
    for secret in (secret_phone, secret_email, secret_cred):
        assert secret not in res.detail
        assert secret not in caplog.text
