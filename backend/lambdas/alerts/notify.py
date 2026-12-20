"""Notification channel interfaces and mock/AWS adapter placeholders.

Separates SMS, Email, and Voice dispatch contracts from future AWS SNS, SES,
Polly, and SQS retry/DLQ integrations.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .models import (
    AlertMessage,
    Language,
    NotificationChannel,
    NotificationResult,
    UserProfile,
)
from .voice import MockVoiceSynthesizer, VoiceSynthesizer

logger = logging.getLogger(__name__)


def mask_contact(value: str | None) -> str:
    """Mask phone numbers or email addresses so PII is never logged."""
    if not value:
        return "<missing>"
    if "@" in value:
        local, _, domain = value.partition("@")
        prefix = local[0] if local else "*"
        return f"{prefix}***@{domain}"
    visible = value[-4:] if len(value) >= 4 else value
    return f"***{visible}"


@dataclass(frozen=True)
class RecordedNotification:
    """In-memory record of a notification processed by a mock notifier."""

    alert_id: str
    user_id: str
    cell_id: str
    channel: NotificationChannel
    language: Language
    subject: str
    body: str
    recipient_masked: str
    status: str
    detail: str = ""
    idempotency_key: str = ""
    metadata: dict[str, str] = field(default_factory=dict)


class Notifier(Protocol):
    """Common contract for outbound notification channel dispatchers.

    Provider idempotency contract:
    Every retryable notifier MUST declare `supports_idempotency = True` and
    accept `alert.idempotency_key` on every outbound dispatch. `AlertEngine`
    rejects adapters that do not declare this capability. Real AWS
    SNS/SES/Polly idempotency semantics must be independently verified against
    each AWS API before production use.
    """

    channel: NotificationChannel
    supports_idempotency: bool

    def send(self, user: UserProfile, alert: AlertMessage) -> NotificationResult:
        """Send an alert message to a user via this channel."""
        ...


class _BaseMockNotifier:
    """Shared thread-safe local delivery logic for mock SMS, Email, and Voice."""

    channel: NotificationChannel
    provider: str
    supports_idempotency = True

    def __init__(
        self,
        should_fail: bool = False,
        fail_user_ids: set[str] | None = None,
    ) -> None:
        self.should_fail = should_fail
        self.fail_user_ids = set(fail_user_ids or ())
        self._lock = threading.Lock()
        self.received_notifications: list[RecordedNotification] = []
        self.sent_notifications: list[RecordedNotification] = []

    def _get_contact(self, user: UserProfile) -> str | None:
        raise NotImplementedError

    def _prepare_metadata(
        self, user: UserProfile, alert: AlertMessage
    ) -> dict[str, str]:
        return {}

    def send(self, user: UserProfile, alert: AlertMessage) -> NotificationResult:
        contact = self._get_contact(user)
        masked = mask_contact(contact)

        if not contact:
            return self._record_failure(
                user=user,
                alert=alert,
                masked=masked,
                error_category="missing_contact",
                detail=f"Missing contact details for {self.channel.value}.",
            )

        if self.should_fail or user.user_id in self.fail_user_ids:
            return self._record_failure(
                user=user,
                alert=alert,
                masked=masked,
                error_category="simulated_failure",
                detail=f"Simulated {self.channel.value} delivery failure.",
            )

        try:
            metadata = self._prepare_metadata(user, alert)
        except Exception as exc:
            # Never expose raw exception text (may contain PII or credentials).
            correlation_id = f"corr-{uuid.uuid4().hex[:8]}"
            logger.warning(
                "Channel preparation error: channel=%s alert_id=%s user_id=%s "
                "category=preparation_error error_type=%s correlation_id=%s",
                self.channel.value,
                alert.alert_id,
                user.user_id,
                type(exc).__name__,
                correlation_id,
            )
            return self._record_failure(
                user=user,
                alert=alert,
                masked=masked,
                error_category="preparation_error",
                detail=f"Channel preparation failed (category=preparation_error, correlation_id={correlation_id}).",
                correlation_id=correlation_id,
                log_failure=False,
            )

        if alert.idempotency_key:
            metadata = {**metadata, "idempotency_key": alert.idempotency_key}

        record = RecordedNotification(
            alert_id=alert.alert_id,
            user_id=user.user_id,
            cell_id=alert.cell_id,
            channel=self.channel,
            language=alert.language,
            subject=alert.subject,
            body=alert.body,
            recipient_masked=masked,
            status="sent",
            detail="Delivered via local mock service.",
            idempotency_key=alert.idempotency_key,
            metadata=metadata,
        )
        with self._lock:
            self.received_notifications.append(record)
            self.sent_notifications.append(record)

        logger.info(
            "Mock notification sent: channel=%s alert_id=%s user_id=%s cell_id=%s",
            self.channel.value,
            alert.alert_id,
            user.user_id,
            alert.cell_id,
        )
        return NotificationResult(
            channel=self.channel,
            user_id=user.user_id,
            recipient_masked=masked,
            status="sent",
            provider=self.provider,
            detail=record.detail,
            metadata=metadata,
        )

    def _record_failure(
        self,
        user: UserProfile,
        alert: AlertMessage,
        masked: str,
        error_category: str,
        detail: str,
        correlation_id: str | None = None,
        log_failure: bool = True,
    ) -> NotificationResult:
        corr_id = correlation_id or f"corr-{uuid.uuid4().hex[:8]}"
        record = RecordedNotification(
            alert_id=alert.alert_id,
            user_id=user.user_id,
            cell_id=alert.cell_id,
            channel=self.channel,
            language=alert.language,
            subject=alert.subject,
            body=alert.body,
            recipient_masked=masked,
            status="failed",
            detail=detail,
            idempotency_key=alert.idempotency_key,
        )
        with self._lock:
            self.received_notifications.append(record)

        if log_failure:
            logger.warning(
                "Mock notification failed: channel=%s alert_id=%s user_id=%s "
                "category=%s correlation_id=%s",
                self.channel.value,
                alert.alert_id,
                user.user_id,
                error_category,
                corr_id,
            )
        return NotificationResult(
            channel=self.channel,
            user_id=user.user_id,
            recipient_masked=masked,
            status="failed",
            provider=self.provider,
            detail=detail,
            error_category=error_category,
            correlation_id=corr_id,
        )


class MockSMSNotifier(_BaseMockNotifier):
    """Local mock SMS dispatcher."""

    channel = NotificationChannel.SMS
    provider = "mock_sns"

    def _get_contact(self, user: UserProfile) -> str | None:
        return user.phone


class MockEmailNotifier(_BaseMockNotifier):
    """Local mock Email dispatcher."""

    channel = NotificationChannel.EMAIL
    provider = "mock_ses"

    def _get_contact(self, user: UserProfile) -> str | None:
        return user.email


class MockVoiceNotifier(_BaseMockNotifier):
    """Local mock Voice dispatcher backed by a VoiceSynthesizer."""

    channel = NotificationChannel.VOICE
    provider = "mock_voice"

    def __init__(
        self,
        synthesizer: VoiceSynthesizer | None = None,
        should_fail: bool = False,
        fail_user_ids: set[str] | None = None,
    ) -> None:
        super().__init__(should_fail=should_fail, fail_user_ids=fail_user_ids)
        self.synthesizer = synthesizer or MockVoiceSynthesizer()

    def _get_contact(self, user: UserProfile) -> str | None:
        return user.phone

    def _prepare_metadata(
        self, user: UserProfile, alert: AlertMessage
    ) -> dict[str, str]:
        artifact = self.synthesizer.synthesize(alert.body, alert.language)
        return {
            "audio_reference": artifact.audio_reference,
            "voice_provider": artifact.provider,
        }


class AWSSNSAdapter:
    """Placeholder adapter for future AWS SNS SMS delivery."""

    channel = NotificationChannel.SMS
    supports_idempotency = False

    def send(self, user: UserProfile, alert: AlertMessage) -> NotificationResult:
        """Future AWS SNS implementation (requires boto3 and AWS credentials)."""
        raise NotImplementedError("AWS SNS integration is deferred.")


class AWSSESAdapter:
    """Placeholder adapter for future AWS SES email delivery."""

    channel = NotificationChannel.EMAIL
    supports_idempotency = False

    def send(self, user: UserProfile, alert: AlertMessage) -> NotificationResult:
        """Future AWS SES implementation (requires boto3 and AWS credentials)."""
        raise NotImplementedError("AWS SES integration is deferred.")


class DeduplicatingProviderFake:
    """Local provider fake that deduplicates physical deliveries by idempotency_key.

    Distinct from database fencing: even if two workers hold overlapping or
    sequential leases and both invoke `send()` with the same `idempotency_key`,
    this fake executes at most one physical delivery and returns the cached
    `NotificationResult` to repeated calls.

    Note: This is a local test fake only; real AWS SNS/SES/Polly APIs must be
    independently verified before claiming equivalent provider deduplication.
    """

    supports_idempotency = True

    def __init__(
        self,
        channel: NotificationChannel = NotificationChannel.SMS,
        provider: str = "fake_dedup_provider",
        before_commit_hook: Callable[[UserProfile, AlertMessage], None] | None = None,
    ) -> None:
        self.channel = channel
        self.provider = provider
        self.before_commit_hook = before_commit_hook
        self._lock = threading.Lock()
        self._results_by_key: dict[str, NotificationResult] = {}
        self.physical_deliveries: list[RecordedNotification] = []
        self.deduplicated_hits: int = 0

    def _get_contact(self, user: UserProfile) -> str | None:
        if self.channel == NotificationChannel.EMAIL:
            return user.email
        return user.phone

    def send(self, user: UserProfile, alert: AlertMessage) -> NotificationResult:
        if not alert.idempotency_key or not alert.idempotency_key.strip():
            raise ValueError("Provider idempotency contract requires non-empty idempotency_key.")

        key = alert.idempotency_key.strip()
        with self._lock:
            cached = self._results_by_key.get(key)
            if cached is not None:
                self.deduplicated_hits += 1
                return cached

        contact = self._get_contact(user)
        masked = mask_contact(contact)
        if not contact:
            return NotificationResult(
                channel=self.channel,
                user_id=user.user_id,
                recipient_masked=masked,
                status="failed",
                provider=self.provider,
                error_category="missing_contact",
                detail=f"Missing contact details for {self.channel.value}.",
            )

        if self.before_commit_hook is not None:
            self.before_commit_hook(user, alert)

        with self._lock:
            cached = self._results_by_key.get(key)
            if cached is not None:
                self.deduplicated_hits += 1
                return cached

            record = RecordedNotification(
                alert_id=alert.alert_id,
                user_id=user.user_id,
                cell_id=alert.cell_id,
                channel=self.channel,
                language=alert.language,
                subject=alert.subject,
                body=alert.body,
                recipient_masked=masked,
                status="sent",
                detail="Delivered once via deduplicating provider fake.",
                idempotency_key=key,
                metadata={"idempotency_key": key},
            )
            self.physical_deliveries.append(record)
            result = NotificationResult(
                channel=self.channel,
                user_id=user.user_id,
                recipient_masked=masked,
                status="sent",
                provider=self.provider,
                detail=record.detail,
                metadata={"idempotency_key": key},
            )
            self._results_by_key[key] = result
            return result
