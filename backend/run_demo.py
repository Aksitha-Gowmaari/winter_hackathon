"""Local end-to-end demonstration for WinterGuard Alerts & Notifications.

Uses mock data and mock notification services only. No real SMS, email, or
voice messages are sent and no AWS credentials or resources are required.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from lambdas.alerts.alert_engine import (  # noqa: E402
    AlertEngine,
    InMemoryAlertHistoryStore,
    load_json_records,
)
from lambdas.alerts.config import AlertConfig  # noqa: E402
from lambdas.alerts.notify import (  # noqa: E402
    MockEmailNotifier,
    MockSMSNotifier,
    MockVoiceNotifier,
)


def _configure_utf8_output() -> None:
    """Configure stdout/stderr for UTF-8 on Windows consoles without PYTHONIOENCODING."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _banner(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def run_demo() -> None:
    """Execute local mock demonstration across all core alert features."""
    _configure_utf8_output()
    print("WinterGuard Alerts & Notifications - LOCAL MOCK DEMONSTRATION")
    print("NOTE: Using mock services only. No real messages or AWS calls are made.")

    config = AlertConfig.from_env()
    base_predictions = load_json_records(config.mock_predictions_path)
    base_users = load_json_records(config.mock_users_path)

    # 1. Standard mock_data/ execution
    _banner("1. Repository mock_data/ Run (English, Hindi, Tamil + Risk Thresholds)")
    mock_sms = MockSMSNotifier()
    mock_email = MockEmailNotifier()
    mock_voice = MockVoiceNotifier()
    mock_engine = AlertEngine(
        config=config,
        notifiers=[mock_sms, mock_email, mock_voice],
        history_store=InMemoryAlertHistoryStore(),
    )
    t0 = datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)
    s_base = mock_engine.process_predictions(base_predictions, base_users, now=t0)
    print(
        f"Predictions={s_base.total_predictions}, Actionable={s_base.actionable_predictions}, "
        f"Ignored={s_base.ignored_predictions}, AlertsSent={s_base.alerts_sent}, "
        f"NotificationsSent={s_base.notifications_sent}"
    )
    for rec in mock_sms.sent_notifications + mock_email.sent_notifications + mock_voice.sent_notifications:
        print(
            f"  [{rec.channel.value.upper()}][{rec.language.value}] "
            f"user={rec.user_id} target={rec.recipient_masked} cell={rec.cell_id} | {rec.body}"
        )

    # 2. Comprehensive scenario walkthrough
    _banner("2. Geo-Matching, Overlap, Telugu, Partial Failure, Retry, Dedup & Stale/Invalid")
    scenario_predictions = [
        {
            "cell_id": "cell_invalid_no_geo",
            "risk_level": "Severe",
            "predicted_at": "2026-12-17T10:15:00Z",
        },
        {
            "cell_id": "cell_stale_old",
            "location": "Old Forecast Zone",
            "latitude": 31.1048,
            "longitude": 77.1734,
            "risk_level": "Severe",
            "predicted_at": "2026-12-17T02:00:00Z",
        },
        {
            "cell_id": "cell_edge_high",
            "location": "West Ridge Sector",
            "latitude": 31.1000,
            "longitude": 77.2000,
            "cell_boundaries": {
                "min_lat": 31.0500,
                "max_lat": 31.1500,
                "min_lon": 77.1500,
                "max_lon": 77.2500,
            },
            "risk_score": 0.79,
            "risk_level": "High",
            "visibility": 1.4,
            "aqi": 175,
            "temperature": -2.5,
            "predicted_at": "2026-12-17T10:15:00Z",
        },
        {
            "cell_id": "cell_severe_valley",
            "location": "Valley Severe Zone",
            "latitude": 30.9050,
            "longitude": 77.1050,
            "cell_boundaries": {
                "min_lat": 30.8800,
                "max_lat": 30.9300,
                "min_lon": 77.0800,
                "max_lon": 77.1300,
            },
            "risk_score": 0.94,
            "risk_level": "Severe",
            "visibility": 0.5,
            "aqi": 280,
            "temperature": -5.0,
            "predicted_at": "2026-12-17T10:20:00Z",
        },
    ]

    scenario_users = [
        *base_users,  # includes mock-user-04 (Priya, Telugu) in Valley Severe Zone
        {
            "user_id": "demo-edge-user",
            "name": "Vikram",
            "phone": "+910000000201",
            "savedLocations": [
                {
                    "location_id": "loc-edge",
                    "name": "West Gate",
                    "latitude": 31.1000,
                    "longitude": 77.1200,  # centre outside 4km, cell edge inside 4km
                    "alert_radius_km": 4.0,
                    "risk_threshold": "High",
                    "channels": ["sms"],
                    "preferred_language": "en",
                }
            ],
        },
        {
            "user_id": "demo-outside-user",
            "name": "Neha",
            "phone": "+910000000202",
            "savedLocations": [
                {
                    "location_id": "loc-outside",
                    "name": "Distant Town",
                    "latitude": 31.1000,
                    "longitude": 77.0200,
                    "alert_radius_km": 5.0,
                    "risk_threshold": "High",
                    "channels": ["sms"],
                    "preferred_language": "en",
                }
            ],
        },
        {
            "user_id": "demo-severe-threshold",
            "name": "Deepak",
            "phone": "+910000000203",
            "savedLocations": [
                {
                    "location_id": "loc-strict",
                    "name": "Summit Station",
                    "latitude": 31.1000,
                    "longitude": 77.2000,
                    "alert_radius_km": 5.0,
                    "risk_threshold": "Severe",  # ignores High cell_edge_high
                    "channels": ["sms"],
                    "preferred_language": "en",
                }
            ],
        },
        {
            "user_id": "demo-overlap-user",
            "name": "Anjali",
            "phone": "+910000000204",
            "email": "anjali.demo@example.invalid",
            "preferred_language": "en",
            "savedLocations": [
                {
                    "location_id": "loc-a",
                    "name": "Valley Home",
                    "latitude": 30.9040,
                    "longitude": 77.1040,
                    "alert_radius_km": 5.0,
                    "risk_threshold": "High",
                    "channels": ["sms"],
                    "preferred_language": "hi",
                },
                {
                    "location_id": "loc-b",
                    "name": "Valley Office",
                    "latitude": 30.9060,
                    "longitude": 77.1060,
                    "alert_radius_km": 6.0,
                    "risk_threshold": "High",
                    "channels": ["email"],
                    "preferred_language": "en",
                },
            ],
        },
    ]

    sms = MockSMSNotifier()
    # Simulate email failure for Telugu user mock-user-04 on initial pass.
    email = MockEmailNotifier(fail_user_ids={"mock-user-04"})
    voice = MockVoiceNotifier()
    store = InMemoryAlertHistoryStore()
    engine = AlertEngine(config=config, notifiers=[sms, email, voice], history_store=store)

    step1 = engine.process_predictions(scenario_predictions, scenario_users, now=t0)
    print(
        f"Step 1 (T=10:30Z): invalid={step1.invalid_predictions}, stale={step1.stale_predictions}, "
        f"actionable={step1.actionable_predictions}, alerts_sent={step1.alerts_sent}, "
        f"partial_failures={step1.partial_failures}, sent={step1.notifications_sent}, "
        f"failed={step1.notifications_failed}"
    )
    for rec in sms.sent_notifications + email.sent_notifications:
        print(
            f"  SENT [{rec.channel.value.upper()}][{rec.language.value}] "
            f"user={rec.user_id} cell={rec.cell_id} | {rec.body}"
        )

    # Clear failure and retry after 5 minutes: only failed email for mock-user-04 sends.
    email.fail_user_ids.clear()
    step2 = engine.process_predictions(
        scenario_predictions, scenario_users, now=t0 + timedelta(minutes=5)
    )
    print(
        f"\nStep 2 (T=10:35Z, +5m retry): alerts_sent={step2.alerts_sent}, "
        f"duplicates_skipped={step2.duplicates_skipped}, sent={step2.notifications_sent}, "
        f"failed={step2.notifications_failed}"
    )

    # Repeat within 3-hour dedup window.
    step3 = engine.process_predictions(
        scenario_predictions, scenario_users, now=t0 + timedelta(hours=1)
    )
    print(
        f"Step 3 (T=11:30Z, +1h within 3h window): alerts_sent={step3.alerts_sent}, "
        f"duplicates_skipped={step3.duplicates_skipped}, sent={step3.notifications_sent}"
    )
    print(f"Total persisted history records (sent + failed): {len(store.delivery_records)}")


if __name__ == "__main__":
    run_demo()
