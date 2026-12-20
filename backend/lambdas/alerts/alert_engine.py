"""Core WinterGuard alert engine, fenced claim store, and reconciliation outbox.

All business logic is decoupled from AWS services via Protocol interfaces so
local mock adapters can later be swapped for SNS, SES, Translate, Polly, and
DynamoDB without changing the engine.

Important concurrency & durability limitations:
- `InMemoryAlertHistoryStore`, `InMemoryDeliveryOutbox`, and
  `InMemoryProviderReceiptRegistry` / `InMemoryOperatorDecisionRegistry` use
  process-local `threading.Lock` synchronization. They protect concurrent
  threads inside a SINGLE Python process ONLY and do NOT provide distributed
  atomicity across separate AWS Lambda instances or containers.
- Local process-memory state (including `_recovery_required_keys`, active claims,
  outbox entries, and consumed evidence IDs) is LOST on process restart. Do NOT
  claim restart safety or cross-process atomicity until a durable shared
  `DurableAlertStore` (e.g. DynamoDB with conditional transactions) is implemented.
- `DeduplicatingProviderFake` and local registries simulate verification
  boundaries for testing only and do NOT authenticate operators or prove that
  real AWS SNS, SES, or Polly APIs provide identical idempotency semantics.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

from .config import AlertConfig
from .geo import cell_intersects_radius
from .models import (
    RISK_LEVEL_ORDER,
    AlertMessage,
    AlertProcessingSummary,
    AlertRecord,
    ClaimLease,
    DeliveryStatus,
    Language,
    NotificationChannel,
    NotificationResult,
    OutboxEntry,
    ReconciliationEvidence,
    ReconciliationResult,
    RiskLevel,
    RiskPrediction,
    SavedLocation,
    UserProfile,
    ensure_utc,
    risk_meets_threshold,
)
from .notify import (
    AWSSESAdapter,
    AWSSNSAdapter,
    DeduplicatingProviderFake,
    MockEmailNotifier,
    MockSMSNotifier,
    MockVoiceNotifier,
    Notifier,
)
from .translate import AWSTranslateAdapter, MockTemplateTranslator, Translator
from .voice import AWSPollyAdapter

logger = logging.getLogger(__name__)

_SHARED_RECONCILE_LOCKS_GUARD = threading.Lock()
_SHARED_RECONCILE_LOCKS: dict[tuple[int, int], threading.Lock] = {}


def _get_shared_reconcile_lock(history_store: object, outbox: object) -> threading.Lock:
    """Return a shared lock across AlertEngine instances sharing store+outbox."""
    pair_key = (id(history_store), id(outbox))
    with _SHARED_RECONCILE_LOCKS_GUARD:
        lock = _SHARED_RECONCILE_LOCKS.get(pair_key)
        if lock is None:
            lock = threading.Lock()
            _SHARED_RECONCILE_LOCKS[pair_key] = lock
        return lock


def build_idempotency_key(
    user_id: str,
    cell_id: str,
    risk_level: RiskLevel,
    channel: NotificationChannel,
    window_anchor: datetime,
) -> str:
    """Create a deterministic idempotency key scoped to a logical delivery cycle."""
    raw = (
        f"{user_id}|{cell_id}|{risk_level.value}|{channel.value}|"
        f"{ensure_utc(window_anchor).isoformat()}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class ProviderReceiptVerifier(Protocol):
    """Trusted verification boundary for provider delivery receipts."""

    def verify_and_consume(
        self,
        evidence: ReconciliationEvidence,
        *,
        expected_user_id: str,
        expected_cell_id: str,
        expected_risk_level: RiskLevel,
        expected_channel: NotificationChannel,
        expected_status: str,
        expected_idempotency_key: str = "",
    ) -> bool:
        """Verify receipt authenticity, key binding, and prevent replay."""
        ...


class OperatorDecisionAuthorizer(Protocol):
    """Explicit audited decision interface for manual operator overrides.

    Note: Production deployments must back this interface with authenticated
    IAM/OIDC identity and durable audit logging; local dataclasses alone do not
    authenticate operators.
    """

    def verify_and_consume(
        self,
        evidence: ReconciliationEvidence,
        *,
        expected_user_id: str,
        expected_cell_id: str,
        expected_risk_level: RiskLevel,
        expected_channel: NotificationChannel,
        expected_status: str,
    ) -> bool:
        """Verify an audited operator decision matches the target delivery and was not replayed."""
        ...


@dataclass(frozen=True)
class _RegisteredReceipt:
    receipt_id: str
    provider: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    channel: NotificationChannel
    status: str
    idempotency_key: str = ""


class InMemoryProviderReceiptRegistry:
    """Local test registry simulating trusted provider receipt verification."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._receipts: dict[str, _RegisteredReceipt] = {}
        self._consumed_binding: dict[
            str, tuple[str, str, RiskLevel, NotificationChannel, str]
        ] = {}

    def register_receipt(
        self,
        *,
        receipt_id: str,
        provider: str,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        status: str,
        idempotency_key: str = "",
    ) -> None:
        if status not in (DeliveryStatus.SENT.value, DeliveryStatus.FAILED.value):
            raise ValueError("Receipt status must be 'sent' or 'failed'.")
        with self._lock:
            self._receipts[receipt_id] = _RegisteredReceipt(
                receipt_id=receipt_id,
                provider=provider,
                user_id=user_id,
                cell_id=cell_id,
                risk_level=risk_level,
                channel=channel,
                status=status,
                idempotency_key=idempotency_key,
            )

    def verify_and_consume(
        self,
        evidence: ReconciliationEvidence,
        *,
        expected_user_id: str,
        expected_cell_id: str,
        expected_risk_level: RiskLevel,
        expected_channel: NotificationChannel,
        expected_status: str,
        expected_idempotency_key: str = "",
    ) -> bool:
        if evidence.source != "provider_receipt":
            return False
        target = (
            expected_user_id,
            expected_cell_id,
            expected_risk_level,
            expected_channel,
            expected_status,
        )
        with self._lock:
            registered = self._receipts.get(evidence.reference_id)
            if registered is None:
                return False
            if (
                registered.provider != evidence.provider
                or registered.user_id != expected_user_id
                or registered.cell_id != expected_cell_id
                or registered.risk_level != expected_risk_level
                or registered.channel != expected_channel
                or registered.status != expected_status
            ):
                return False
            if (
                expected_idempotency_key
                and registered.idempotency_key
                and registered.idempotency_key != expected_idempotency_key
            ):
                return False

            prev_binding = self._consumed_binding.get(evidence.reference_id)
            if prev_binding is not None:
                return prev_binding == target
            self._consumed_binding[evidence.reference_id] = target
            return True


@dataclass(frozen=True)
class _AuditedOperatorDecision:
    decision_id: str
    operator_id: str
    user_id: str
    cell_id: str
    risk_level: RiskLevel
    channel: NotificationChannel
    intended_status: str
    audit_reason: str


class InMemoryOperatorDecisionRegistry:
    """Local test registry simulating audited operator decisions (does NOT authenticate IAM)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._decisions: dict[str, _AuditedOperatorDecision] = {}
        self._consumed_binding: dict[
            str, tuple[str, str, RiskLevel, NotificationChannel, str]
        ] = {}

    def record_decision(
        self,
        *,
        decision_id: str,
        operator_id: str,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        intended_status: str,
        audit_reason: str,
    ) -> None:
        if intended_status not in (
            DeliveryStatus.SENT.value,
            DeliveryStatus.FAILED.value,
        ):
            raise ValueError("intended_status must be 'sent' or 'failed'.")
        if not audit_reason or not audit_reason.strip():
            raise ValueError("audit_reason is required.")
        with self._lock:
            self._decisions[decision_id] = _AuditedOperatorDecision(
                decision_id=decision_id,
                operator_id=operator_id,
                user_id=user_id,
                cell_id=cell_id,
                risk_level=risk_level,
                channel=channel,
                intended_status=intended_status,
                audit_reason=audit_reason.strip(),
            )

    def verify_and_consume(
        self,
        evidence: ReconciliationEvidence,
        *,
        expected_user_id: str,
        expected_cell_id: str,
        expected_risk_level: RiskLevel,
        expected_channel: NotificationChannel,
        expected_status: str,
    ) -> bool:
        if evidence.source != "operator_override":
            return False
        target = (
            expected_user_id,
            expected_cell_id,
            expected_risk_level,
            expected_channel,
            expected_status,
        )
        with self._lock:
            decision = self._decisions.get(evidence.reference_id)
            if decision is None:
                return False
            if (
                decision.operator_id != evidence.actor
                or decision.user_id != expected_user_id
                or decision.cell_id != expected_cell_id
                or decision.risk_level != expected_risk_level
                or decision.channel != expected_channel
                or decision.intended_status != expected_status
            ):
                return False

            prev_binding = self._consumed_binding.get(evidence.reference_id)
            if prev_binding is not None:
                return prev_binding == target
            self._consumed_binding[evidence.reference_id] = target
            return True


class DeliveryOutbox(Protocol):
    """Outbox interface for ambiguous deliveries needing reconciliation (DynamoDB-ready)."""

    def record_ambiguous(self, entry: OutboxEntry) -> None:
        """Persist an outbox item for later provider reconciliation."""
        ...

    def has_unresolved(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
    ) -> bool:
        """Return True if an unresolved outbox entry exists for this delivery key."""
        ...

    def list_unresolved(self) -> list[OutboxEntry]:
        """Return unresolved ambiguous delivery entries."""
        ...

    def mark_resolved(
        self,
        entry_id: str,
        resolved_status: str,
        evidence: ReconciliationEvidence,
    ) -> bool:
        """Conditionally and idempotently resolve an outbox entry with evidence."""
        ...


class InMemoryDeliveryOutbox:
    """Thread-safe in-memory outbox for local ambiguous delivery tracking."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, OutboxEntry] = {}

    def record_ambiguous(self, entry: OutboxEntry) -> None:
        with self._lock:
            self._entries[entry.entry_id] = entry

    def has_unresolved(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
    ) -> bool:
        with self._lock:
            return any(
                not e.resolved
                and e.user_id == user_id
                and e.cell_id == cell_id
                and e.risk_level == risk_level
                and e.channel == channel
                for e in self._entries.values()
            )

    def list_unresolved(self) -> list[OutboxEntry]:
        with self._lock:
            return [e for e in self._entries.values() if not e.resolved]

    def list_all(self) -> list[OutboxEntry]:
        with self._lock:
            return list(self._entries.values())

    def has_conflicting_resolution(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        intended_status: str,
    ) -> bool:
        with self._lock:
            return any(
                e.resolved
                and e.user_id == user_id
                and e.cell_id == cell_id
                and e.risk_level == risk_level
                and e.channel == channel
                and e.resolved_status != intended_status
                for e in self._entries.values()
            )

    def mark_resolved(
        self,
        entry_id: str,
        resolved_status: str,
        evidence: ReconciliationEvidence,
    ) -> bool:
        if not isinstance(evidence, ReconciliationEvidence):
            raise ValueError("Reconciliation requires valid ReconciliationEvidence.")
        if resolved_status not in (
            DeliveryStatus.SENT.value,
            DeliveryStatus.FAILED.value,
        ):
            raise ValueError("resolved_status must be 'sent' or 'failed'.")

        with self._lock:
            entry = self._entries.get(entry_id)
            if entry is None:
                return False
            if (
                entry.user_id != evidence.user_id
                or entry.cell_id != evidence.cell_id
                or entry.risk_level != evidence.risk_level
                or entry.channel != evidence.channel
                or evidence.intended_status != resolved_status
            ):
                return False
            if entry.resolved:
                return entry.resolved_status == resolved_status
            self._entries[entry_id] = replace(
                entry,
                resolved=True,
                resolved_status=resolved_status,
                resolved_reference=evidence.reference_id,
                resolved_actor=evidence.actor,
            )
            return True


class AlertHistoryStore(Protocol):
    """Persistence interface for fenced per-channel alert claims and history."""

    def try_claim_delivery(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        alert_id: str,
        claimed_at: datetime,
        dedup_window: timedelta,
        claim_ttl: timedelta,
    ) -> ClaimLease | None:
        ...

    def is_claim_active(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        *,
        claim_token: str,
        fencing_version: int,
        at_time: datetime,
    ) -> bool:
        ...

    def renew_claim(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        claim_token: str,
        fencing_version: int,
        renewed_at: datetime,
        claim_ttl: timedelta,
    ) -> ClaimLease | None:
        ...

    def get_last_sent_at(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel | None = None,
    ) -> datetime | None:
        ...

    def save_alert(
        self,
        record: AlertRecord,
        *,
        expected_claim_token: str | None = None,
        expected_fencing_version: int | None = None,
    ) -> bool:
        ...

    def mark_ambiguous(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        alert_id: str,
        recorded_at: datetime,
        *,
        expected_claim_token: str,
        expected_fencing_version: int,
        idempotency_key: str = "",
    ) -> bool:
        ...

    def reconcile_delivery(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        resolved_status: str,
        reconciled_at: datetime,
        evidence: ReconciliationEvidence,
        expected_fencing_version: int | None = None,
    ) -> bool:
        ...

    def get_latest_cell_prediction_at(self, cell_id: str) -> datetime | None:
        ...

    def record_cell_prediction_at(self, cell_id: str, predicted_at: datetime) -> None:
        ...


class DurableAlertStore(AlertHistoryStore, DeliveryOutbox, Protocol):
    """Unified durable shared-store interface required for production mode.

    A production DynamoDB implementation must combine claims, delivery state,
    and outbox records with atomic conditional transactions (`TransactWriteItems`
    / `ConditionExpression`) so cross-process concurrency and restart safety hold.
    """

    def reconcile_atomic(
        self,
        *,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        resolved_status: str,
        reconciled_at: datetime,
        evidence: ReconciliationEvidence,
        expected_fencing_version: int | None = None,
    ) -> bool:
        """Atomically transition both delivery state and outbox records."""
        ...


class InMemoryAlertHistoryStore:
    """Thread-safe in-memory per-channel store with fencing tokens and leases.

    Concurrency & durability limitation: Uses process-local `threading.Lock`.
    State is lost on process restart and is NOT atomic across AWS Lambda workers.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: list[AlertRecord] = []
        self._delivery_records: list[AlertRecord] = []
        self._latest_sent_by_key: dict[
            tuple[str, str, RiskLevel, NotificationChannel], datetime
        ] = {}
        self._active_claims_by_key: dict[
            tuple[str, str, RiskLevel, NotificationChannel], ClaimLease
        ] = {}
        self._ambiguous_by_key: dict[
            tuple[str, str, RiskLevel, NotificationChannel], AlertRecord
        ] = {}
        self._latest_record_by_key: dict[
            tuple[str, str, RiskLevel, NotificationChannel], AlertRecord
        ] = {}
        self._fencing_versions: dict[
            tuple[str, str, RiskLevel, NotificationChannel], int
        ] = defaultdict(int)
        self._logical_idempotency_keys: dict[
            tuple[str, str, RiskLevel, NotificationChannel], str
        ] = {}
        self._reconciled_outcomes: dict[
            tuple[str, str, RiskLevel, NotificationChannel], tuple[str, int]
        ] = {}
        self._latest_cell_prediction_at: dict[str, datetime] = {}

    @property
    def records(self) -> list[AlertRecord]:
        """Return a copy of all successfully delivered alert records."""
        with self._lock:
            return list(self._records)

    @property
    def delivery_records(self) -> list[AlertRecord]:
        """Return a copy of all terminal per-channel delivery records."""
        with self._lock:
            return list(self._delivery_records)

    def get_latest_record(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
    ) -> AlertRecord | None:
        """Return the most recent delivery or claim record for a channel key."""
        with self._lock:
            return self._latest_record_by_key.get(
                (user_id, cell_id, risk_level, channel)
            )

    def try_claim_delivery(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        alert_id: str,
        claimed_at: datetime,
        dedup_window: timedelta,
        claim_ttl: timedelta,
    ) -> ClaimLease | None:
        now_utc = ensure_utc(claimed_at)
        key = (user_id, cell_id, risk_level, channel)

        with self._lock:
            last_sent = self._latest_sent_by_key.get(key)
            if last_sent is not None and (now_utc - last_sent) < dedup_window:
                return None

            if key in self._ambiguous_by_key:
                return None

            active_lease = self._active_claims_by_key.get(key)
            if active_lease is not None and now_utc < active_lease.expires_at:
                return None

            latest_rec = self._latest_record_by_key.get(key)
            retrying_current_cycle = (
                latest_rec is not None
                and latest_rec.status
                in (DeliveryStatus.FAILED.value, DeliveryStatus.CLAIMED.value)
                and key in self._logical_idempotency_keys
            )
            if retrying_current_cycle:
                idem_key = self._logical_idempotency_keys[key]
            else:
                idem_key = build_idempotency_key(
                    user_id=user_id,
                    cell_id=cell_id,
                    risk_level=risk_level,
                    channel=channel,
                    window_anchor=now_utc,
                )
                self._logical_idempotency_keys[key] = idem_key

            self._fencing_versions[key] += 1
            fencing_version = self._fencing_versions[key]
            claim_token = f"tok-{uuid.uuid4().hex[:16]}"
            lease = ClaimLease(
                claim_token=claim_token,
                fencing_version=fencing_version,
                idempotency_key=idem_key,
                claimed_at=now_utc,
                expires_at=now_utc + claim_ttl,
            )
            self._active_claims_by_key[key] = lease
            self._reconciled_outcomes.pop(key, None)
            self._latest_record_by_key[key] = AlertRecord(
                alert_id=alert_id,
                user_id=user_id,
                cell_id=cell_id,
                risk_level=risk_level,
                sent_at=now_utc,
                channel=channel,
                status=DeliveryStatus.CLAIMED.value,
                channels=(),
                claim_token=claim_token,
                fencing_version=fencing_version,
                idempotency_key=idem_key,
            )
            return lease

    def is_claim_active(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        *,
        claim_token: str,
        fencing_version: int,
        at_time: datetime,
    ) -> bool:
        now_utc = ensure_utc(at_time)
        key = (user_id, cell_id, risk_level, channel)
        with self._lock:
            active_lease = self._active_claims_by_key.get(key)
            return (
                active_lease is not None
                and active_lease.claim_token == claim_token
                and active_lease.fencing_version == fencing_version
                and now_utc < active_lease.expires_at
            )

    def renew_claim(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        claim_token: str,
        fencing_version: int,
        renewed_at: datetime,
        claim_ttl: timedelta,
    ) -> ClaimLease | None:
        now_utc = ensure_utc(renewed_at)
        key = (user_id, cell_id, risk_level, channel)

        with self._lock:
            active_lease = self._active_claims_by_key.get(key)
            if (
                active_lease is None
                or active_lease.claim_token != claim_token
                or active_lease.fencing_version != fencing_version
                or now_utc >= active_lease.expires_at
            ):
                return None

            renewed_lease = replace(
                active_lease,
                expires_at=max(active_lease.expires_at, now_utc + claim_ttl),
            )
            self._active_claims_by_key[key] = renewed_lease
            return renewed_lease

    def get_last_sent_at(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel | None = None,
    ) -> datetime | None:
        with self._lock:
            if channel is not None:
                return self._latest_sent_by_key.get(
                    (user_id, cell_id, risk_level, channel)
                )

            matching = [
                sent_at
                for (u_id, c_id, r_level, _), sent_at in self._latest_sent_by_key.items()
                if u_id == user_id and c_id == cell_id and r_level == risk_level
            ]
            return max(matching) if matching else None

    def save_alert(
        self,
        record: AlertRecord,
        *,
        expected_claim_token: str | None = None,
        expected_fencing_version: int | None = None,
    ) -> bool:
        sent_utc = ensure_utc(record.sent_at)
        target_channels = (
            (record.channel,) if record.channel is not None else record.channels
        )
        normalized = AlertRecord(
            alert_id=record.alert_id,
            user_id=record.user_id,
            cell_id=record.cell_id,
            risk_level=record.risk_level,
            sent_at=sent_utc,
            channel=record.channel,
            status=record.status,
            channels=record.channels,
            claim_token=record.claim_token or (expected_claim_token or ""),
            fencing_version=record.fencing_version or (expected_fencing_version or 0),
            idempotency_key=record.idempotency_key,
        )

        with self._lock:
            if expected_claim_token is not None or expected_fencing_version is not None:
                for ch in target_channels:
                    key = (record.user_id, record.cell_id, record.risk_level, ch)
                    active_lease = self._active_claims_by_key.get(key)
                    if (
                        active_lease is None
                        or active_lease.claim_token != expected_claim_token
                        or active_lease.fencing_version != expected_fencing_version
                        or sent_utc >= active_lease.expires_at
                    ):
                        return False

            for ch in target_channels:
                key = (record.user_id, record.cell_id, record.risk_level, ch)
                self._latest_record_by_key[key] = normalized
                self._active_claims_by_key.pop(key, None)
                if record.status == DeliveryStatus.AMBIGUOUS.value:
                    self._ambiguous_by_key[key] = normalized
                elif record.status == DeliveryStatus.SENT.value:
                    self._ambiguous_by_key.pop(key, None)

            if record.status == DeliveryStatus.CLAIMED.value:
                return True

            self._delivery_records.append(normalized)
            if record.status != DeliveryStatus.SENT.value:
                return True

            self._records.append(normalized)
            for ch in target_channels:
                key = (record.user_id, record.cell_id, record.risk_level, ch)
                previous = self._latest_sent_by_key.get(key)
                if previous is None or sent_utc > previous:
                    self._latest_sent_by_key[key] = sent_utc
            return True

    def mark_ambiguous(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        alert_id: str,
        recorded_at: datetime,
        *,
        expected_claim_token: str,
        expected_fencing_version: int,
        idempotency_key: str = "",
    ) -> bool:
        return self.save_alert(
            AlertRecord(
                alert_id=alert_id,
                user_id=user_id,
                cell_id=cell_id,
                risk_level=risk_level,
                sent_at=recorded_at,
                channel=channel,
                status=DeliveryStatus.AMBIGUOUS.value,
                channels=(),
                claim_token=expected_claim_token,
                fencing_version=expected_fencing_version,
                idempotency_key=idempotency_key,
            ),
            expected_claim_token=expected_claim_token,
            expected_fencing_version=expected_fencing_version,
        )

    def has_conflicting_reconciliation(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        intended_status: str,
    ) -> bool:
        key = (user_id, cell_id, risk_level, channel)
        with self._lock:
            reconciled = self._reconciled_outcomes.get(key)
            if reconciled is not None:
                return reconciled[0] != intended_status
            latest = self._latest_record_by_key.get(key)
            if latest is not None and latest.status in (
                DeliveryStatus.SENT.value,
                DeliveryStatus.FAILED.value,
            ):
                if key not in self._ambiguous_by_key:
                    return latest.status != intended_status
            return False

    def reconcile_delivery(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        resolved_status: str,
        reconciled_at: datetime,
        evidence: ReconciliationEvidence,
        expected_fencing_version: int | None = None,
    ) -> bool:
        if not isinstance(evidence, ReconciliationEvidence):
            raise ValueError("Reconciliation requires valid ReconciliationEvidence.")
        if resolved_status not in (
            DeliveryStatus.SENT.value,
            DeliveryStatus.FAILED.value,
        ):
            raise ValueError("resolved_status must be 'sent' or 'failed'.")
        if (
            evidence.user_id != user_id
            or evidence.cell_id != cell_id
            or evidence.risk_level != risk_level
            or evidence.channel != channel
            or evidence.intended_status != resolved_status
        ):
            return False

        now_utc = ensure_utc(reconciled_at)
        key = (user_id, cell_id, risk_level, channel)

        with self._lock:
            ambiguous = self._ambiguous_by_key.get(key)
            if ambiguous is None:
                reconciled = self._reconciled_outcomes.get(key)
                if reconciled is None:
                    return False
                prev_status, prev_version = reconciled
                if (
                    expected_fencing_version is not None
                    and prev_version != expected_fencing_version
                ):
                    return False
                return prev_status == resolved_status

            if (
                expected_fencing_version is not None
                and ambiguous.fencing_version != expected_fencing_version
            ):
                return False

            self._ambiguous_by_key.pop(key, None)
            resolved = AlertRecord(
                alert_id=ambiguous.alert_id,
                user_id=user_id,
                cell_id=cell_id,
                risk_level=risk_level,
                sent_at=now_utc,
                channel=channel,
                status=resolved_status,
                channels=(channel,) if resolved_status == DeliveryStatus.SENT.value else (),
                claim_token=ambiguous.claim_token,
                fencing_version=ambiguous.fencing_version,
                idempotency_key=ambiguous.idempotency_key,
            )
            self._latest_record_by_key[key] = resolved
            self._reconciled_outcomes[key] = (
                resolved_status,
                ambiguous.fencing_version,
            )
            self._delivery_records.append(resolved)
            if resolved_status == DeliveryStatus.SENT.value:
                self._records.append(resolved)
                previous = self._latest_sent_by_key.get(key)
                if previous is None or now_utc > previous:
                    self._latest_sent_by_key[key] = now_utc
            return True

    def get_latest_cell_prediction_at(self, cell_id: str) -> datetime | None:
        with self._lock:
            return self._latest_cell_prediction_at.get(cell_id)

    def record_cell_prediction_at(self, cell_id: str, predicted_at: datetime) -> None:
        pred_utc = ensure_utc(predicted_at)
        with self._lock:
            previous = self._latest_cell_prediction_at.get(cell_id)
            if previous is None or pred_utc > previous:
                self._latest_cell_prediction_at[cell_id] = pred_utc


class ProductionAdapterRegistry:
    """Explicit trusted adapter registration required when use_mock_services=False.

    Rejects mock, in-memory, and placeholder classes regardless of boolean flags.
    Because no real AWS adapters exist in this phase, leaving this registry
    incomplete causes production mode to fail closed.
    """

    _DISALLOWED_ADAPTER_TYPES = (
        MockTemplateTranslator,
        AWSTranslateAdapter,
        MockSMSNotifier,
        MockEmailNotifier,
        MockVoiceNotifier,
        DeduplicatingProviderFake,
        AWSSNSAdapter,
        AWSSESAdapter,
        InMemoryAlertHistoryStore,
        InMemoryDeliveryOutbox,
        InMemoryProviderReceiptRegistry,
        InMemoryOperatorDecisionRegistry,
    )

    def __init__(self) -> None:
        self._translator: Translator | None = None
        self._notifiers: dict[NotificationChannel, Notifier] = {}
        self._durable_store: DurableAlertStore | None = None
        self._receipt_verifier: ProviderReceiptVerifier | None = None
        self._operator_authorizer: OperatorDecisionAuthorizer | None = None

    @classmethod
    def _reject_disallowed(cls, obj: object, role: str) -> None:
        if isinstance(obj, cls._DISALLOWED_ADAPTER_TYPES):
            raise ValueError(
                f"{type(obj).__name__} is a mock/placeholder and cannot be registered as production {role}."
            )
        synthesizer = getattr(obj, "synthesizer", None)
        if isinstance(synthesizer, AWSPollyAdapter):
            raise ValueError("AWSPollyAdapter placeholder cannot be registered for production.")

    def register_translator(self, translator: Translator) -> None:
        self._reject_disallowed(translator, "translator")
        if not callable(getattr(translator, "format_subject", None)) or not callable(
            getattr(translator, "format_alert", None)
        ):
            raise ValueError("Translator must implement format_subject and format_alert.")
        self._translator = translator

    def register_notifier(self, notifier: Notifier) -> None:
        self._reject_disallowed(notifier, "notifier")
        if getattr(notifier, "supports_idempotency", False) is not True:
            raise ValueError(
                f"Notifier {type(notifier).__name__} must declare supports_idempotency=True."
            )
        channel = getattr(notifier, "channel", None)
        if not isinstance(channel, NotificationChannel):
            raise ValueError("Notifier must declare a valid NotificationChannel.")
        self._notifiers[channel] = notifier

    def register_durable_store(self, store: DurableAlertStore) -> None:
        self._reject_disallowed(store, "durable_store")
        required_methods = (
            "try_claim_delivery",
            "is_claim_active",
            "renew_claim",
            "get_last_sent_at",
            "save_alert",
            "mark_ambiguous",
            "reconcile_delivery",
            "record_ambiguous",
            "has_unresolved",
            "list_unresolved",
            "mark_resolved",
            "reconcile_atomic",
        )
        for method in required_methods:
            if not callable(getattr(store, method, None)):
                raise ValueError(f"DurableAlertStore must implement '{method}'.")
        self._durable_store = store

    def register_receipt_verifier(self, verifier: ProviderReceiptVerifier) -> None:
        self._reject_disallowed(verifier, "receipt_verifier")
        if not callable(getattr(verifier, "verify_and_consume", None)):
            raise ValueError("ProviderReceiptVerifier must implement verify_and_consume.")
        self._receipt_verifier = verifier

    def register_operator_authorizer(self, authorizer: OperatorDecisionAuthorizer) -> None:
        self._reject_disallowed(authorizer, "operator_authorizer")
        if not callable(getattr(authorizer, "verify_and_consume", None)):
            raise ValueError("OperatorDecisionAuthorizer must implement verify_and_consume.")
        self._operator_authorizer = authorizer

    def validate_complete(self, config: AlertConfig) -> None:
        if self._translator is None or self._durable_store is None:
            raise ValueError(
                "Production mode (use_mock_services=False) requires registered translator and DurableAlertStore."
            )
        if self._receipt_verifier is None or self._operator_authorizer is None:
            raise ValueError(
                "Production mode requires registered receipt_verifier and operator_authorizer."
            )
        for ch_str in config.enabled_channels:
            ch = NotificationChannel(ch_str)
            if ch not in self._notifiers:
                raise ValueError(
                    f"Production mode requires a registered notifier for enabled channel '{ch.value}'."
                )


def load_json_records(path: Path) -> list[Any]:
    """Load a JSON array from disk."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list in {path}.")
    return data


def _default_notifiers() -> dict[NotificationChannel, Notifier]:
    sms = MockSMSNotifier()
    email = MockEmailNotifier()
    voice = MockVoiceNotifier()
    return {
        sms.channel: sms,
        email.channel: email,
        voice.channel: voice,
    }


def _new_correlation_id() -> str:
    return f"corr-{uuid.uuid4().hex[:8]}"


def _validate_notifier_idempotency(notifiers: Mapping[NotificationChannel, Notifier]) -> None:
    for notifier in notifiers.values():
        if getattr(notifier, "supports_idempotency", False) is not True:
            raise ValueError(
                f"Notifier {type(notifier).__name__} must declare supports_idempotency=True "
                "and accept alert.idempotency_key."
            )


class AlertEngine:
    """Coordinates prediction validation, filtering, matching, dedup, and delivery."""

    def __init__(
        self,
        config: AlertConfig | None = None,
        translator: Translator | None = None,
        notifiers: Sequence[Notifier] | Mapping[NotificationChannel, Notifier] | None = None,
        history_store: AlertHistoryStore | None = None,
        outbox: DeliveryOutbox | None = None,
        clock: Callable[[], datetime] | None = None,
        adapter_registry: ProductionAdapterRegistry | None = None,
        receipt_verifier: ProviderReceiptVerifier | None = None,
        operator_authorizer: OperatorDecisionAuthorizer | None = None,
    ) -> None:
        self.config = config or AlertConfig()
        self._clock = clock
        self._recovery_lock = threading.Lock()
        self._recovery_required_keys: dict[
            tuple[str, str, RiskLevel, NotificationChannel], OutboxEntry
        ] = {}

        if not self.config.use_mock_services:
            if adapter_registry is None:
                raise ValueError(
                    "Production mode (use_mock_services=False) requires an explicit "
                    "ProductionAdapterRegistry; silent mock fallbacks are disabled."
                )
            adapter_registry.validate_complete(self.config)
            self.translator = adapter_registry._translator  # type: ignore[assignment]
            self.history_store = adapter_registry._durable_store  # type: ignore[assignment]
            self.outbox = adapter_registry._durable_store  # type: ignore[assignment]
            self.notifiers = dict(adapter_registry._notifiers)
            self.receipt_verifier = adapter_registry._receipt_verifier  # type: ignore[assignment]
            self.operator_authorizer = adapter_registry._operator_authorizer  # type: ignore[assignment]
        else:
            self.translator = translator or MockTemplateTranslator()
            self.history_store = history_store or InMemoryAlertHistoryStore()
            self.outbox = outbox or InMemoryDeliveryOutbox()
            self.receipt_verifier = receipt_verifier or InMemoryProviderReceiptRegistry()
            self.operator_authorizer = (
                operator_authorizer or InMemoryOperatorDecisionRegistry()
            )
            if notifiers is None:
                self.notifiers = _default_notifiers()
            elif isinstance(notifiers, Mapping):
                self.notifiers = dict(notifiers)
            else:
                self.notifiers = {notifier.channel: notifier for notifier in notifiers}

        _validate_notifier_idempotency(self.notifiers)
        self._reconcile_lock = _get_shared_reconcile_lock(
            self.history_store, self.outbox
        )
        self._actionable_levels = {
            RiskLevel(level) for level in self.config.actionable_risk_levels
        }
        self._enabled_channels = {
            NotificationChannel(ch) for ch in self.config.enabled_channels
        }

    def _current_time(self, fallback: datetime) -> datetime:
        if self._clock is not None:
            return ensure_utc(self._clock())
        return ensure_utc(fallback)

    def _is_recovery_required(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
    ) -> bool:
        with self._recovery_lock:
            return (user_id, cell_id, risk_level, channel) in self._recovery_required_keys

    def _mark_recovery_required(
        self,
        *,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        lease: ClaimLease,
        reason_category: str,
        recorded_at: datetime,
    ) -> OutboxEntry:
        entry = OutboxEntry(
            entry_id=f"recovery-{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            cell_id=cell_id,
            risk_level=risk_level,
            channel=channel,
            idempotency_key=lease.idempotency_key,
            claim_token=lease.claim_token,
            fencing_version=lease.fencing_version,
            reason_category=reason_category,
            created_at=ensure_utc(recorded_at),
        )
        with self._recovery_lock:
            self._recovery_required_keys[
                (user_id, cell_id, risk_level, channel)
            ] = entry
        return entry

    def validate_predictions(
        self, raw_predictions: Sequence[RiskPrediction | Mapping[str, Any]]
    ) -> tuple[list[RiskPrediction], int]:
        """Validate prediction records and count invalid entries safely."""
        valid: list[RiskPrediction] = []
        invalid_count = 0
        for index, raw in enumerate(raw_predictions):
            try:
                valid.append(RiskPrediction.from_record(raw))
            except (TypeError, ValueError) as exc:
                invalid_count += 1
                logger.warning(
                    "Skipping invalid prediction record at index=%d error_type=%s",
                    index,
                    type(exc).__name__,
                )
        return valid, invalid_count

    def validate_users(
        self, raw_users: Sequence[UserProfile | Mapping[str, Any]]
    ) -> list[UserProfile]:
        """Parse user records, safely skipping malformed entries without logging PII."""
        valid: list[UserProfile] = []
        for index, raw in enumerate(raw_users):
            try:
                valid.append(UserProfile.from_record(raw))
            except (TypeError, ValueError) as exc:
                logger.warning(
                    "Skipping invalid user record at index=%d error_type=%s",
                    index,
                    type(exc).__name__,
                )
        return valid

    def filter_timely_predictions(
        self,
        predictions: Sequence[RiskPrediction],
        now: datetime | None = None,
    ) -> tuple[list[RiskPrediction], int, int, int]:
        """Reject stale, future-skewed, and out-of-order predictions."""
        current_time = self._current_time(now or datetime.now(timezone.utc))
        max_age = timedelta(minutes=self.config.max_prediction_age_minutes)
        max_skew = timedelta(minutes=self.config.max_future_skew_minutes)

        timely: list[RiskPrediction] = []
        stale_count = 0
        future_count = 0
        out_of_order_count = 0

        for prediction in predictions:
            pred_utc = ensure_utc(prediction.predicted_at)
            if (current_time - pred_utc) > max_age:
                stale_count += 1
                logger.info(
                    "Skipping stale prediction: cell_id=%s predicted_at=%s",
                    prediction.cell_id,
                    pred_utc.isoformat(),
                )
                continue

            if (pred_utc - current_time) > max_skew:
                future_count += 1
                logger.warning(
                    "Skipping future prediction beyond clock skew: cell_id=%s predicted_at=%s",
                    prediction.cell_id,
                    pred_utc.isoformat(),
                )
                continue

            latest_seen = self.history_store.get_latest_cell_prediction_at(
                prediction.cell_id
            )
            if latest_seen is not None and pred_utc < ensure_utc(latest_seen):
                out_of_order_count += 1
                logger.info(
                    "Skipping out-of-order prediction: cell_id=%s predicted_at=%s",
                    prediction.cell_id,
                    pred_utc.isoformat(),
                )
                continue

            timely.append(prediction)

        return timely, stale_count, future_count, out_of_order_count

    def consolidate_predictions(
        self, predictions: Sequence[RiskPrediction]
    ) -> tuple[list[RiskPrediction], int]:
        """Consolidate predictions per cell so newer timestamps supersede older ones."""
        by_cell: dict[str, RiskPrediction] = {}
        for prediction in predictions:
            existing = by_cell.get(prediction.cell_id)
            if existing is None:
                by_cell[prediction.cell_id] = prediction
                continue
            cand_key = (
                ensure_utc(prediction.predicted_at),
                RISK_LEVEL_ORDER[prediction.risk_level],
            )
            curr_key = (
                ensure_utc(existing.predicted_at),
                RISK_LEVEL_ORDER[existing.risk_level],
            )
            if cand_key > curr_key:
                by_cell[prediction.cell_id] = prediction

        consolidated = list(by_cell.values())
        superseded_count = len(predictions) - len(consolidated)
        return consolidated, superseded_count

    def filter_actionable_predictions(
        self, predictions: Sequence[RiskPrediction]
    ) -> list[RiskPrediction]:
        """Select predictions with High or Severe winter risk."""
        return [
            prediction
            for prediction in predictions
            if prediction.risk_level in self._actionable_levels
        ]

    def match_user_locations(
        self, prediction: RiskPrediction, user: UserProfile
    ) -> list[SavedLocation]:
        """Return saved locations intersecting the prediction cell and meeting risk threshold."""
        matched: list[SavedLocation] = []
        for location in user.saved_locations:
            if not risk_meets_threshold(prediction.risk_level, location.risk_threshold):
                continue
            if cell_intersects_radius(
                user_lat=location.latitude,
                user_lon=location.longitude,
                alert_radius_km=location.alert_radius_km,
                cell_lat=prediction.latitude,
                cell_lon=prediction.longitude,
                cell_boundaries=prediction.cell_boundaries,
            ):
                matched.append(location)
        return matched

    def match_affected_users(
        self, prediction: RiskPrediction, users: Sequence[UserProfile]
    ) -> list[UserProfile]:
        """Find users with at least one saved location matching the prediction cell."""
        return [
            user
            for user in users
            if self.match_user_locations(prediction, user)
        ]

    def is_duplicate_alert(
        self,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        now: datetime | None = None,
        channel: NotificationChannel | None = None,
    ) -> bool:
        """Return True if the same (user, cell, risk_level, channel) was sent within 3 hours."""
        current_time = self._current_time(now or datetime.now(timezone.utc))
        last_sent_at = self.history_store.get_last_sent_at(
            user_id=user_id,
            cell_id=cell_id,
            risk_level=risk_level,
            channel=channel,
        )
        if last_sent_at is None:
            return False
        elapsed = current_time - ensure_utc(last_sent_at)
        return elapsed < timedelta(hours=self.config.dedup_window_hours)

    def _resolve_channel_languages(
        self,
        user: UserProfile,
        matched_locations: Sequence[SavedLocation],
    ) -> dict[NotificationChannel, Language]:
        """Deterministically choose one language per channel across overlapping locations."""
        sorted_locs = sorted(matched_locations, key=lambda loc: loc.location_id)
        languages_by_channel: dict[NotificationChannel, list[Language]] = defaultdict(list)
        for loc in sorted_locs:
            for ch in loc.channels:
                languages_by_channel[ch].append(loc.preferred_language)

        resolved: dict[NotificationChannel, Language] = {}
        for ch, langs in languages_by_channel.items():
            if user.preferred_language in langs:
                resolved[ch] = user.preferred_language
            else:
                resolved[ch] = langs[0]
        return resolved

    def build_alert_message(
        self,
        user: UserProfile,
        prediction: RiskPrediction,
        now: datetime | None = None,
        idempotency_key: str = "",
    ) -> AlertMessage:
        """Generate a personalised, localised alert payload and validate non-empty content."""
        created_at = self._current_time(now or datetime.now(timezone.utc))
        subject = self.translator.format_subject(user, prediction)
        body = self.translator.format_alert(user, prediction)
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("Translator returned an empty alert subject.")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("Translator returned an empty alert body.")

        return AlertMessage(
            alert_id=f"alert-{uuid.uuid4().hex[:12]}",
            user_id=user.user_id,
            cell_id=prediction.cell_id,
            risk_level=prediction.risk_level,
            language=user.preferred_language,
            subject=subject,
            body=body,
            created_at=created_at,
            idempotency_key=idempotency_key,
        )

    def _send_with_optional_renewal(
        self,
        notifier: Notifier,
        user: UserProfile,
        alert: AlertMessage,
        lease: ClaimLease,
        claim_ttl: timedelta,
        check_time: datetime,
    ) -> NotificationResult:
        """Check lease before sending, optionally renew in-flight, and flag ambiguity if lost."""
        if not self.history_store.is_claim_active(
            user.user_id,
            alert.cell_id,
            alert.risk_level,
            notifier.channel,
            claim_token=lease.claim_token,
            fencing_version=lease.fencing_version,
            at_time=self._current_time(check_time),
        ):
            corr_id = _new_correlation_id()
            logger.warning(
                "Claim lost before provider send: user_id=%s cell_id=%s channel=%s "
                "category=lease_lost_before_send correlation_id=%s",
                user.user_id,
                alert.cell_id,
                notifier.channel.value,
                corr_id,
            )
            return NotificationResult(
                channel=notifier.channel,
                user_id=user.user_id,
                recipient_masked="<aborted>",
                status=DeliveryStatus.FAILED.value,
                provider="lease_guard",
                error_category="lease_lost_before_send",
                correlation_id=corr_id,
                detail=f"Delivery aborted before send due to lost claim (correlation_id={corr_id}).",
            )

        interval = self.config.lease_renewal_interval_seconds
        if interval is None:
            return notifier.send(user, alert)

        stop_event = threading.Event()
        lease_lost = threading.Event()
        loss_lock = threading.Lock()
        loss_info = {"category": "", "correlation_id": ""}
        lease_holder = [lease]
        wall_start = datetime.now(timezone.utc)

        def _record_loss(category: str, corr_id: str) -> None:
            with loss_lock:
                loss_info["category"] = category
                loss_info["correlation_id"] = corr_id
            lease_lost.set()

        def _renew_loop() -> None:
            while not stop_event.wait(interval):
                try:
                    if self._clock is not None:
                        renew_now = ensure_utc(self._clock())
                    else:
                        renew_now = lease.claimed_at + (
                            datetime.now(timezone.utc) - wall_start
                        )
                    renewed = self.history_store.renew_claim(
                        user_id=user.user_id,
                        cell_id=alert.cell_id,
                        risk_level=alert.risk_level,
                        channel=notifier.channel,
                        claim_token=lease_holder[0].claim_token,
                        fencing_version=lease_holder[0].fencing_version,
                        renewed_at=renew_now,
                        claim_ttl=claim_ttl,
                    )
                except Exception as exc:
                    corr_id = _new_correlation_id()
                    logger.warning(
                        "Lease renewal failed: user_id=%s cell_id=%s channel=%s "
                        "category=lease_renewal_error error_type=%s correlation_id=%s",
                        user.user_id,
                        alert.cell_id,
                        notifier.channel.value,
                        type(exc).__name__,
                        corr_id,
                    )
                    _record_loss("lease_renewal_error", corr_id)
                    break

                if renewed is None:
                    corr_id = _new_correlation_id()
                    logger.warning(
                        "Lease renewal rejected: user_id=%s cell_id=%s channel=%s "
                        "category=lease_lost correlation_id=%s",
                        user.user_id,
                        alert.cell_id,
                        notifier.channel.value,
                        corr_id,
                    )
                    _record_loss("lease_lost", corr_id)
                    break
                lease_holder[0] = renewed

        thread = threading.Thread(target=_renew_loop, daemon=True)
        thread.start()
        send_exc: Exception | None = None
        result: NotificationResult | None = None
        try:
            result = notifier.send(user, alert)
        except Exception as exc:
            send_exc = exc
        finally:
            stop_event.set()
            thread.join(timeout=1.0)

        if lease_lost.is_set():
            with loss_lock:
                category = loss_info["category"] or "lease_lost_in_flight"
                corr_id = loss_info["correlation_id"] or _new_correlation_id()
            logger.warning(
                "In-flight provider request became ambiguous after lease loss: "
                "user_id=%s cell_id=%s channel=%s category=%s correlation_id=%s",
                user.user_id,
                alert.cell_id,
                notifier.channel.value,
                category,
                corr_id,
            )
            masked = result.recipient_masked if result is not None else "<in_flight>"
            provider = result.provider if result is not None else "in_flight"
            metadata = dict(result.metadata) if result is not None else {}
            return NotificationResult(
                channel=notifier.channel,
                user_id=user.user_id,
                recipient_masked=masked,
                status=DeliveryStatus.AMBIGUOUS.value,
                provider=provider,
                error_category=category,
                correlation_id=corr_id,
                metadata=metadata,
                detail=(
                    f"Provider outcome ambiguous after lease loss "
                    f"(category={category}, correlation_id={corr_id})."
                ),
            )

        if send_exc is not None:
            raise send_exc
        assert result is not None
        return result

    def _dispatch_to_user(
        self,
        user: UserProfile,
        alert: AlertMessage,
        channels: Sequence[NotificationChannel] | None = None,
        leases: Mapping[NotificationChannel, ClaimLease] | None = None,
        claim_ttl: timedelta | None = None,
        check_time: datetime | None = None,
    ) -> list[NotificationResult]:
        """Send an alert across selected channels without exposing raw exceptions."""
        target_channels = user.channels if channels is None else tuple(channels)
        if not target_channels:
            corr_id = _new_correlation_id()
            return [
                NotificationResult(
                    channel=NotificationChannel.SMS,
                    user_id=user.user_id,
                    recipient_masked="<none>",
                    status=DeliveryStatus.FAILED.value,
                    provider="none",
                    detail=f"User has no notification channels enabled (correlation_id={corr_id}).",
                    error_category="no_channels",
                    correlation_id=corr_id,
                )
            ]

        user_results: list[NotificationResult] = []
        ttl = claim_ttl or timedelta(seconds=self.config.claim_timeout_seconds)
        now_check = check_time or alert.created_at

        for channel in target_channels:
            notifier = self.notifiers.get(channel)
            if notifier is None:
                corr_id = _new_correlation_id()
                user_results.append(
                    NotificationResult(
                        channel=channel,
                        user_id=user.user_id,
                        recipient_masked="<unconfigured>",
                        status=DeliveryStatus.FAILED.value,
                        provider="unconfigured",
                        detail=f"No notifier registered for channel {channel.value} (correlation_id={corr_id}).",
                        error_category="unconfigured_channel",
                        correlation_id=corr_id,
                    )
                )
                continue

            lease = leases.get(channel) if leases else None
            idem_key = lease.idempotency_key if lease else alert.idempotency_key
            channel_alert = (
                replace(alert, idempotency_key=idem_key)
                if idem_key != alert.idempotency_key
                else alert
            )

            try:
                if lease is not None:
                    result = self._send_with_optional_renewal(
                        notifier, user, channel_alert, lease, ttl, now_check
                    )
                else:
                    result = notifier.send(user, channel_alert)
            except Exception as exc:
                corr_id = _new_correlation_id()
                logger.warning(
                    "Notifier raised exception: channel=%s alert_id=%s user_id=%s "
                    "category=notifier_exception error_type=%s correlation_id=%s",
                    channel.value,
                    alert.alert_id,
                    user.user_id,
                    type(exc).__name__,
                    corr_id,
                )
                result = NotificationResult(
                    channel=channel,
                    user_id=user.user_id,
                    recipient_masked="<error>",
                    status=DeliveryStatus.FAILED.value,
                    provider="error",
                    detail=f"Delivery failed (category=notifier_exception, correlation_id={corr_id}).",
                    error_category="notifier_exception",
                    correlation_id=corr_id,
                )
            user_results.append(result)
        return user_results

    def _record_ambiguous_to_outbox(
        self,
        *,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        lease: ClaimLease,
        reason_category: str,
        recorded_at: datetime,
    ) -> bool:
        entry = OutboxEntry(
            entry_id=f"outbox-{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            cell_id=cell_id,
            risk_level=risk_level,
            channel=channel,
            idempotency_key=lease.idempotency_key,
            claim_token=lease.claim_token,
            fencing_version=lease.fencing_version,
            reason_category=reason_category,
            created_at=ensure_utc(recorded_at),
        )
        try:
            self.outbox.record_ambiguous(entry)
            return True
        except Exception as exc:
            corr_id = _new_correlation_id()
            logger.error(
                "Outbox recording failed: user_id=%s cell_id=%s channel=%s "
                "category=outbox_error error_type=%s correlation_id=%s",
                user_id,
                cell_id,
                channel.value,
                type(exc).__name__,
                corr_id,
            )
            return False

    def _safe_save_alert(
        self,
        record: AlertRecord,
        *,
        expected_claim_token: str | None = None,
        expected_fencing_version: int | None = None,
    ) -> tuple[bool, bool]:
        """Attempt fenced persistence. Returns `(saved, had_storage_exception)`."""
        try:
            saved = self.history_store.save_alert(
                record,
                expected_claim_token=expected_claim_token,
                expected_fencing_version=expected_fencing_version,
            )
            return saved, False
        except Exception as exc:
            corr_id = _new_correlation_id()
            logger.error(
                "Alert history persistence failed: alert_id=%s user_id=%s cell_id=%s "
                "channel=%s category=history_store_error error_type=%s correlation_id=%s",
                record.alert_id,
                record.user_id,
                record.cell_id,
                record.channel.value if record.channel else "none",
                type(exc).__name__,
                corr_id,
            )
            return False, True

    def _finalize_channel_result(
        self,
        *,
        alert: AlertMessage,
        result: NotificationResult,
        lease: ClaimLease,
        current_time: datetime,
    ) -> tuple[NotificationResult, bool, bool]:
        """Persist a fenced channel outcome. Returns `(result, is_ambiguous, recovery_required)`."""
        final_time = self._current_time(current_time)

        if result.error_category == "lease_lost_before_send":
            return result, False, False

        record = AlertRecord(
            alert_id=alert.alert_id,
            user_id=alert.user_id,
            cell_id=alert.cell_id,
            risk_level=alert.risk_level,
            sent_at=final_time,
            channel=result.channel,
            status=result.status,
            channels=(result.channel,) if result.success else (),
            claim_token=lease.claim_token,
            fencing_version=lease.fencing_version,
            idempotency_key=lease.idempotency_key,
        )

        # Case 1: Provider outcome is unknown / ambiguous (or lease lost in flight).
        if result.is_ambiguous:
            outbox_ok = self._record_ambiguous_to_outbox(
                user_id=alert.user_id,
                cell_id=alert.cell_id,
                risk_level=alert.risk_level,
                channel=result.channel,
                lease=lease,
                reason_category=result.error_category or "provider_outcome_unknown",
                recorded_at=final_time,
            )
            history_ok = False
            try:
                history_ok = self.history_store.mark_ambiguous(
                    user_id=alert.user_id,
                    cell_id=alert.cell_id,
                    risk_level=alert.risk_level,
                    channel=result.channel,
                    alert_id=alert.alert_id,
                    recorded_at=final_time,
                    expected_claim_token=lease.claim_token,
                    expected_fencing_version=lease.fencing_version,
                    idempotency_key=lease.idempotency_key,
                )
            except Exception as exc:
                corr_id = _new_correlation_id()
                logger.error(
                    "Failed marking ambiguous state: user_id=%s cell_id=%s channel=%s "
                    "category=history_store_error error_type=%s correlation_id=%s",
                    alert.user_id,
                    alert.cell_id,
                    result.channel.value,
                    type(exc).__name__,
                    corr_id,
                )

            if not outbox_ok and not history_ok:
                self._mark_recovery_required(
                    user_id=alert.user_id,
                    cell_id=alert.cell_id,
                    risk_level=alert.risk_level,
                    channel=result.channel,
                    lease=lease,
                    reason_category="history_and_outbox_write_failed",
                    recorded_at=final_time,
                )
                corr_id = result.correlation_id or _new_correlation_id()
                return (
                    replace(
                        result,
                        status=DeliveryStatus.AMBIGUOUS.value,
                        error_category="recovery_required",
                        correlation_id=corr_id,
                        detail=(
                            "Provider outcome ambiguous and both history/outbox writes failed; "
                            f"manual recovery required (correlation_id={corr_id})."
                        ),
                    ),
                    True,
                    True,
                )
            return result, True, False

        # Case 2: Provider returned 'sent' or 'failed'; persist under fencing + expiry check.
        saved, storage_exc = self._safe_save_alert(
            record,
            expected_claim_token=lease.claim_token,
            expected_fencing_version=lease.fencing_version,
        )
        if storage_exc:
            if result.success:
                outbox_ok = self._record_ambiguous_to_outbox(
                    user_id=alert.user_id,
                    cell_id=alert.cell_id,
                    risk_level=alert.risk_level,
                    channel=result.channel,
                    lease=lease,
                    reason_category="provider_accepted_local_persist_failed",
                    recorded_at=final_time,
                )
                history_ok = False
                try:
                    history_ok = self.history_store.mark_ambiguous(
                        user_id=alert.user_id,
                        cell_id=alert.cell_id,
                        risk_level=alert.risk_level,
                        channel=result.channel,
                        alert_id=alert.alert_id,
                        recorded_at=final_time,
                        expected_claim_token=lease.claim_token,
                        expected_fencing_version=lease.fencing_version,
                        idempotency_key=lease.idempotency_key,
                    )
                except Exception:
                    pass

                if not outbox_ok and not history_ok:
                    self._mark_recovery_required(
                        user_id=alert.user_id,
                        cell_id=alert.cell_id,
                        risk_level=alert.risk_level,
                        channel=result.channel,
                        lease=lease,
                        reason_category="provider_accepted_both_stores_failed",
                        recorded_at=final_time,
                    )
                    corr_id = _new_correlation_id()
                    return (
                        replace(
                            result,
                            status=DeliveryStatus.AMBIGUOUS.value,
                            error_category="recovery_required",
                            correlation_id=corr_id,
                            detail=(
                                "Provider accepted notification but both history and outbox writes failed; "
                                f"manual recovery required (correlation_id={corr_id})."
                            ),
                        ),
                        True,
                        True,
                    )
                return result, True, False
            return result, False, False

        if not saved:
            # Fencing or lease-expiry rejection.
            # If the provider ALREADY reported success and no newer worker has
            # finalized 'sent' in the history store, NEVER convert to an ordinary
            # retryable failure: record an ambiguous outbox / recovery barrier.
            if result.success:
                dedup_window = timedelta(hours=self.config.dedup_window_hours)
                last_sent = self.history_store.get_last_sent_at(
                    alert.user_id, alert.cell_id, alert.risk_level, result.channel
                )
                already_completed_by_peer = (
                    last_sent is not None
                    and (final_time - ensure_utc(last_sent)) < dedup_window
                )
                if already_completed_by_peer:
                    corr_id = _new_correlation_id()
                    logger.warning(
                        "Stale claim fenced after peer completion: alert_id=%s user_id=%s "
                        "cell_id=%s channel=%s category=stale_claim_fenced correlation_id=%s",
                        alert.alert_id,
                        alert.user_id,
                        alert.cell_id,
                        result.channel.value,
                        corr_id,
                    )
                    return (
                        replace(
                            result,
                            status=DeliveryStatus.FAILED.value,
                            error_category="stale_claim_fenced",
                            correlation_id=corr_id,
                            detail=f"Claim expired and was superseded by a completed peer delivery (correlation_id={corr_id}).",
                        ),
                        False,
                        False,
                    )

                outbox_ok = self._record_ambiguous_to_outbox(
                    user_id=alert.user_id,
                    cell_id=alert.cell_id,
                    risk_level=alert.risk_level,
                    channel=result.channel,
                    lease=lease,
                    reason_category="provider_accepted_expired_claim",
                    recorded_at=final_time,
                )
                corr_id = _new_correlation_id()
                logger.warning(
                    "Provider accepted delivery on expired/fenced claim without peer completion: "
                    "alert_id=%s user_id=%s cell_id=%s channel=%s category=stale_claim_ambiguous correlation_id=%s",
                    alert.alert_id,
                    alert.user_id,
                    alert.cell_id,
                    result.channel.value,
                    corr_id,
                )
                if not outbox_ok:
                    self._mark_recovery_required(
                        user_id=alert.user_id,
                        cell_id=alert.cell_id,
                        risk_level=alert.risk_level,
                        channel=result.channel,
                        lease=lease,
                        reason_category="provider_accepted_expired_claim_outbox_failed",
                        recorded_at=final_time,
                    )
                    return (
                        replace(
                            result,
                            status=DeliveryStatus.AMBIGUOUS.value,
                            error_category="recovery_required",
                            correlation_id=corr_id,
                            detail=(
                                "Provider accepted on expired claim and outbox persistence failed; "
                                f"manual recovery required (correlation_id={corr_id})."
                            ),
                        ),
                        True,
                        True,
                    )
                return (
                    replace(
                        result,
                        status=DeliveryStatus.AMBIGUOUS.value,
                        error_category="stale_claim_ambiguous",
                        correlation_id=corr_id,
                        detail=(
                            "Provider accepted delivery after claim expiry; recorded in outbox "
                            f"for reconciliation (correlation_id={corr_id})."
                        ),
                    ),
                    True,
                    False,
                )

            corr_id = _new_correlation_id()
            logger.warning(
                "Stale or expired claim fenced on failed delivery: alert_id=%s user_id=%s "
                "cell_id=%s channel=%s category=stale_claim_fenced correlation_id=%s",
                alert.alert_id,
                alert.user_id,
                alert.cell_id,
                result.channel.value,
                corr_id,
            )
            return (
                replace(
                    result,
                    status=DeliveryStatus.FAILED.value,
                    error_category="stale_claim_fenced",
                    correlation_id=corr_id,
                    detail=f"Claim expired or was fenced by a newer worker (correlation_id={corr_id}).",
                ),
                False,
                False,
            )

        return result, False, False

    def _verify_reconciliation_evidence(
        self,
        evidence: ReconciliationEvidence,
        *,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        resolved_status: str,
    ) -> bool:
        if not isinstance(evidence, ReconciliationEvidence):
            return False
        if (
            evidence.user_id != user_id
            or evidence.cell_id != cell_id
            or evidence.risk_level != risk_level
            or evidence.channel != channel
            or evidence.intended_status != resolved_status
        ):
            return False

        if evidence.source == "provider_receipt":
            return self.receipt_verifier.verify_and_consume(
                evidence,
                expected_user_id=user_id,
                expected_cell_id=cell_id,
                expected_risk_level=risk_level,
                expected_channel=channel,
                expected_status=resolved_status,
                expected_idempotency_key=evidence.idempotency_key,
            )
        if evidence.source == "operator_override":
            return self.operator_authorizer.verify_and_consume(
                evidence,
                expected_user_id=user_id,
                expected_cell_id=cell_id,
                expected_risk_level=risk_level,
                expected_channel=channel,
                expected_status=resolved_status,
            )
        return False

    def reconcile_ambiguous_delivery(
        self,
        *,
        user_id: str,
        cell_id: str,
        risk_level: RiskLevel,
        channel: NotificationChannel,
        resolved_status: str,
        evidence: ReconciliationEvidence,
        reconciled_at: datetime | None = None,
        expected_fencing_version: int | None = None,
    ) -> ReconciliationResult:
        """Conditionally and idempotently reconcile an ambiguous/recovery delivery."""
        if resolved_status not in (
            DeliveryStatus.SENT.value,
            DeliveryStatus.FAILED.value,
        ):
            corr_id = _new_correlation_id()
            return ReconciliationResult(
                reconciled=False,
                status="rejected",
                error_category="invalid_resolution_status",
                correlation_id=corr_id,
                detail=f"Invalid reconciliation status (correlation_id={corr_id}).",
            )

        now_utc = self._current_time(reconciled_at or datetime.now(timezone.utc))
        key = (user_id, cell_id, risk_level, channel)

        with self._reconcile_lock:
            try:
                verified = self._verify_reconciliation_evidence(
                    evidence,
                    user_id=user_id,
                    cell_id=cell_id,
                    risk_level=risk_level,
                    channel=channel,
                    resolved_status=resolved_status,
                )
            except Exception as exc:
                corr_id = _new_correlation_id()
                logger.error(
                    "Evidence verification failed: user_id=%s cell_id=%s channel=%s "
                    "category=evidence_verifier_error error_type=%s correlation_id=%s",
                    user_id,
                    cell_id,
                    channel.value,
                    type(exc).__name__,
                    corr_id,
                )
                return ReconciliationResult(
                    reconciled=False,
                    status="error",
                    error_category="evidence_verifier_error",
                    correlation_id=corr_id,
                    detail=f"Evidence verification failed (correlation_id={corr_id}).",
                )

            if not verified:
                corr_id = _new_correlation_id()
                logger.warning(
                    "Unverified, mismatched, or replayed reconciliation evidence rejected: "
                    "user_id=%s cell_id=%s channel=%s category=unverified_evidence correlation_id=%s",
                    user_id,
                    cell_id,
                    channel.value,
                    corr_id,
                )
                return ReconciliationResult(
                    reconciled=False,
                    status="rejected",
                    error_category="unverified_evidence",
                    correlation_id=corr_id,
                    detail=f"Reconciliation evidence rejected (correlation_id={corr_id}).",
                )

            # Use DurableAlertStore.reconcile_atomic if unified durable store is used.
            reconcile_atomic = getattr(self.history_store, "reconcile_atomic", None)
            if self.history_store is self.outbox and callable(reconcile_atomic):
                try:
                    ok = bool(
                        reconcile_atomic(
                            user_id=user_id,
                            cell_id=cell_id,
                            risk_level=risk_level,
                            channel=channel,
                            resolved_status=resolved_status,
                            reconciled_at=now_utc,
                            evidence=evidence,
                            expected_fencing_version=expected_fencing_version,
                        )
                    )
                except Exception as exc:
                    corr_id = _new_correlation_id()
                    logger.error(
                        "Atomic reconciliation failed: user_id=%s cell_id=%s channel=%s "
                        "category=reconciliation_storage_error error_type=%s correlation_id=%s",
                        user_id,
                        cell_id,
                        channel.value,
                        type(exc).__name__,
                        corr_id,
                    )
                    return ReconciliationResult(
                        reconciled=False,
                        status="error",
                        error_category="reconciliation_storage_error",
                        correlation_id=corr_id,
                        detail=f"Reconciliation failed safely (correlation_id={corr_id}).",
                    )
                if not ok:
                    corr_id = _new_correlation_id()
                    return ReconciliationResult(
                        reconciled=False,
                        status="rejected",
                        error_category="reconciliation_conflict",
                        correlation_id=corr_id,
                        detail=f"Reconciliation state conflict (correlation_id={corr_id}).",
                    )
                with self._recovery_lock:
                    self._recovery_required_keys.pop(key, None)
                return ReconciliationResult(reconciled=True, status=resolved_status)

            # Separate local stores: check conflict before mutating either store.
            try:
                has_outbox_conflict = getattr(
                    self.outbox, "has_conflicting_resolution", None
                )
                if callable(has_outbox_conflict) and has_outbox_conflict(
                    user_id, cell_id, risk_level, channel, resolved_status
                ):
                    corr_id = _new_correlation_id()
                    return ReconciliationResult(
                        reconciled=False,
                        status="rejected",
                        error_category="conflicting_reconciliation_status",
                        correlation_id=corr_id,
                        detail=f"Outbox already resolved with conflicting status (correlation_id={corr_id}).",
                    )

                has_history_conflict = getattr(
                    self.history_store, "has_conflicting_reconciliation", None
                )
                if callable(has_history_conflict) and has_history_conflict(
                    user_id, cell_id, risk_level, channel, resolved_status
                ):
                    corr_id = _new_correlation_id()
                    return ReconciliationResult(
                        reconciled=False,
                        status="rejected",
                        error_category="conflicting_reconciliation_status",
                        correlation_id=corr_id,
                        detail=f"History store already resolved with conflicting status (correlation_id={corr_id}).",
                    )

                matching_entries = [
                    e
                    for e in self.outbox.list_unresolved()
                    if e.user_id == user_id
                    and e.cell_id == cell_id
                    and e.risk_level == risk_level
                    and e.channel == channel
                ]

                with self._recovery_lock:
                    recovery_entry = self._recovery_required_keys.get(key)

                history_ok = self.history_store.reconcile_delivery(
                    user_id=user_id,
                    cell_id=cell_id,
                    risk_level=risk_level,
                    channel=channel,
                    resolved_status=resolved_status,
                    reconciled_at=now_utc,
                    evidence=evidence,
                    expected_fencing_version=expected_fencing_version,
                )

                # If history_store wasn't marked ambiguous because persistence had failed
                # during _finalize_channel_result (e.g. stale_claim_ambiguous or recovery_required),
                # persist the reconciled decision via save_alert when matching outbox/recovery exists.
                if not history_ok and (recovery_entry is not None or matching_entries):
                    ref_entry = recovery_entry or matching_entries[0]
                    history_ok = self.history_store.save_alert(
                        AlertRecord(
                            alert_id=ref_entry.entry_id,
                            user_id=user_id,
                            cell_id=cell_id,
                            risk_level=risk_level,
                            sent_at=now_utc,
                            channel=channel,
                            status=resolved_status,
                            channels=(
                                (channel,)
                                if resolved_status == DeliveryStatus.SENT.value
                                else ()
                            ),
                            claim_token=ref_entry.claim_token,
                            fencing_version=ref_entry.fencing_version,
                            idempotency_key=ref_entry.idempotency_key,
                        )
                    )

                if not history_ok:
                    # Do NOT mutate outbox state if history transition failed.
                    corr_id = _new_correlation_id()
                    return ReconciliationResult(
                        reconciled=False,
                        status="rejected",
                        error_category="history_reconciliation_failed",
                        correlation_id=corr_id,
                        detail=f"History transition rejected; outbox unchanged (correlation_id={corr_id}).",
                    )

                for entry in matching_entries:
                    if not self.outbox.mark_resolved(
                        entry.entry_id, resolved_status, evidence
                    ):
                        corr_id = _new_correlation_id()
                        return ReconciliationResult(
                            reconciled=False,
                            status="rejected",
                            error_category="outbox_reconciliation_failed",
                            correlation_id=corr_id,
                            detail=f"Outbox transition rejected; recovery guard retained (correlation_id={corr_id}).",
                        )

                # Retain _recovery_required_keys until EVERY persistence transition succeeded.
                with self._recovery_lock:
                    self._recovery_required_keys.pop(key, None)

                return ReconciliationResult(reconciled=True, status=resolved_status)

            except Exception as exc:
                corr_id = _new_correlation_id()
                logger.error(
                    "Reconciliation storage error: user_id=%s cell_id=%s channel=%s "
                    "category=reconciliation_storage_error error_type=%s correlation_id=%s",
                    user_id,
                    cell_id,
                    channel.value,
                    type(exc).__name__,
                    corr_id,
                )
                return ReconciliationResult(
                    reconciled=False,
                    status="error",
                    error_category="reconciliation_storage_error",
                    correlation_id=corr_id,
                    detail=f"Reconciliation failed due to storage error (correlation_id={corr_id}).",
                )

    def process_predictions(
        self,
        predictions: Sequence[RiskPrediction | Mapping[str, Any]],
        users: Sequence[UserProfile | Mapping[str, Any]],
        now: datetime | None = None,
    ) -> AlertProcessingSummary:
        """Validate, consolidate, filter, match, atomically claim, notify, and summarize."""
        current_time = self._current_time(now or datetime.now(timezone.utc))
        valid_predictions, invalid_count = self.validate_predictions(predictions)
        valid_users = self.validate_users(users)

        timely_predictions, stale_count, future_count, out_of_order_count = (
            self.filter_timely_predictions(valid_predictions, now=current_time)
        )
        consolidated_predictions, in_batch_superseded = self.consolidate_predictions(
            timely_predictions
        )
        superseded_count = out_of_order_count + in_batch_superseded

        for pred in consolidated_predictions:
            self.history_store.record_cell_prediction_at(pred.cell_id, pred.predicted_at)

        actionable = self.filter_actionable_predictions(consolidated_predictions)
        ignored_count = len(consolidated_predictions) - len(actionable)

        dedup_window = timedelta(hours=self.config.dedup_window_hours)
        claim_ttl = timedelta(seconds=self.config.claim_timeout_seconds)

        all_results: list[NotificationResult] = []
        alerts_sent = 0
        alerts_failed = 0
        partial_failures = 0
        duplicates_skipped = 0
        notifications_sent = 0
        notifications_failed = 0
        ambiguous_deliveries = 0
        recovery_required_deliveries = 0

        for prediction in actionable:
            for user in valid_users:
                matched_locations = self.match_user_locations(prediction, user)
                if not matched_locations:
                    continue

                channel_languages = self._resolve_channel_languages(
                    user, matched_locations
                )
                if not channel_languages:
                    corr_id = _new_correlation_id()
                    all_results.append(
                        NotificationResult(
                            channel=NotificationChannel.SMS,
                            user_id=user.user_id,
                            recipient_masked="<none>",
                            status=DeliveryStatus.FAILED.value,
                            provider="none",
                            detail=f"User has no notification channels enabled (correlation_id={corr_id}).",
                            error_category="no_channels",
                            correlation_id=corr_id,
                        )
                    )
                    notifications_failed += 1
                    alerts_failed += 1
                    continue

                # Enforce enabled_channels at actual delivery time and check guards.
                leases_by_language: dict[Language, dict[NotificationChannel, ClaimLease]] = (
                    defaultdict(dict)
                )
                halted_results: list[NotificationResult] = []
                disabled_count_for_user = 0

                for channel, language in channel_languages.items():
                    if channel not in self._enabled_channels:
                        corr_id = _new_correlation_id()
                        disabled_count_for_user += 1
                        notifications_failed += 1
                        halted_results.append(
                            NotificationResult(
                                channel=channel,
                                user_id=user.user_id,
                                recipient_masked="<disabled>",
                                status=DeliveryStatus.FAILED.value,
                                provider="config_guard",
                                error_category="channel_disabled",
                                correlation_id=corr_id,
                                detail=f"Channel '{channel.value}' is disabled by configuration (correlation_id={corr_id}).",
                            )
                        )
                        continue

                    if self._is_recovery_required(
                        user.user_id,
                        prediction.cell_id,
                        prediction.risk_level,
                        channel,
                    ):
                        corr_id = _new_correlation_id()
                        halted_results.append(
                            NotificationResult(
                                channel=channel,
                                user_id=user.user_id,
                                recipient_masked="<halted>",
                                status=DeliveryStatus.AMBIGUOUS.value,
                                provider="recovery_guard",
                                error_category="recovery_required",
                                correlation_id=corr_id,
                                detail=(
                                    "Delivery halted fail-closed: manual recovery required "
                                    f"(correlation_id={corr_id})."
                                ),
                            )
                        )
                        ambiguous_deliveries += 1
                        recovery_required_deliveries += 1
                        continue

                    try:
                        has_unresolved = self.outbox.has_unresolved(
                            user_id=user.user_id,
                            cell_id=prediction.cell_id,
                            risk_level=prediction.risk_level,
                            channel=channel,
                        )
                    except Exception as exc:
                        corr_id = _new_correlation_id()
                        logger.error(
                            "Outbox query failed fail-closed: user_id=%s cell_id=%s channel=%s "
                            "category=outbox_error error_type=%s correlation_id=%s",
                            user.user_id,
                            prediction.cell_id,
                            channel.value,
                            type(exc).__name__,
                            corr_id,
                        )
                        halted_results.append(
                            NotificationResult(
                                channel=channel,
                                user_id=user.user_id,
                                recipient_masked="<halted>",
                                status=DeliveryStatus.AMBIGUOUS.value,
                                provider="outbox_guard",
                                error_category="recovery_required",
                                correlation_id=corr_id,
                                detail=(
                                    "Outbox check failed; delivery halted fail-closed "
                                    f"(correlation_id={corr_id})."
                                ),
                            )
                        )
                        ambiguous_deliveries += 1
                        recovery_required_deliveries += 1
                        continue

                    if has_unresolved:
                        duplicates_skipped += 1
                        logger.info(
                            "Unresolved outbox delivery skipped: user_id=%s cell_id=%s "
                            "risk=%s channel=%s",
                            user.user_id,
                            prediction.cell_id,
                            prediction.risk_level.value,
                            channel.value,
                        )
                        continue

                    claim_alert_id = f"claim-{uuid.uuid4().hex[:12]}"
                    try:
                        lease = self.history_store.try_claim_delivery(
                            user_id=user.user_id,
                            cell_id=prediction.cell_id,
                            risk_level=prediction.risk_level,
                            channel=channel,
                            alert_id=claim_alert_id,
                            claimed_at=self._current_time(current_time),
                            dedup_window=dedup_window,
                            claim_ttl=claim_ttl,
                        )
                    except Exception as exc:
                        corr_id = _new_correlation_id()
                        logger.error(
                            "Claim operation failed: user_id=%s cell_id=%s channel=%s "
                            "category=history_store_error error_type=%s correlation_id=%s",
                            user.user_id,
                            prediction.cell_id,
                            channel.value,
                            type(exc).__name__,
                            corr_id,
                        )
                        halted_results.append(
                            NotificationResult(
                                channel=channel,
                                user_id=user.user_id,
                                recipient_masked="<error>",
                                status=DeliveryStatus.FAILED.value,
                                provider="history_store",
                                detail=f"Claim failed (category=history_store_error, correlation_id={corr_id}).",
                                error_category="history_store_error",
                                correlation_id=corr_id,
                            )
                        )
                        notifications_failed += 1
                        continue

                    if lease is None:
                        duplicates_skipped += 1
                        logger.info(
                            "Duplicate, active-claim, or ambiguous channel skipped: "
                            "user_id=%s cell_id=%s risk=%s channel=%s",
                            user.user_id,
                            prediction.cell_id,
                            prediction.risk_level.value,
                            channel.value,
                        )
                    else:
                        leases_by_language[language][channel] = lease

                all_results.extend(halted_results)
                if not leases_by_language:
                    if disabled_count_for_user > 0 and disabled_count_for_user == len(
                        channel_languages
                    ):
                        alerts_failed += 1
                    continue

                user_results: list[NotificationResult] = []
                for language, channel_leases in leases_by_language.items():
                    channels_for_lang = list(channel_leases.keys())
                    effective_user = replace(
                        user,
                        preferred_language=language,
                        channels=tuple(channels_for_lang),
                    )
                    try:
                        alert = self.build_alert_message(
                            effective_user, prediction, now=current_time
                        )
                    except Exception as exc:
                        corr_id = _new_correlation_id()
                        logger.warning(
                            "Message formatting failed: user_id=%s cell_id=%s language=%s "
                            "category=translation_error error_type=%s correlation_id=%s",
                            user.user_id,
                            prediction.cell_id,
                            language.value,
                            type(exc).__name__,
                            corr_id,
                        )
                        for ch, lease in channel_leases.items():
                            saved, storage_exc = self._safe_save_alert(
                                AlertRecord(
                                    alert_id=f"failed-{corr_id}",
                                    user_id=user.user_id,
                                    cell_id=prediction.cell_id,
                                    risk_level=prediction.risk_level,
                                    sent_at=self._current_time(current_time),
                                    channel=ch,
                                    status=DeliveryStatus.FAILED.value,
                                    channels=(),
                                    claim_token=lease.claim_token,
                                    fencing_version=lease.fencing_version,
                                    idempotency_key=lease.idempotency_key,
                                ),
                                expected_claim_token=lease.claim_token,
                                expected_fencing_version=lease.fencing_version,
                            )
                            if storage_exc or not saved:
                                user_results.append(
                                    NotificationResult(
                                        channel=ch,
                                        user_id=user.user_id,
                                        recipient_masked="<masked>",
                                        status=DeliveryStatus.FAILED.value,
                                        provider="translator_recovery",
                                        detail=(
                                            "Message formatting failed and failure state could not be persisted "
                                            f"(category=translation_and_persistence_error, correlation_id={corr_id})."
                                        ),
                                        error_category="translation_and_persistence_error",
                                        correlation_id=corr_id,
                                    )
                                )
                            else:
                                user_results.append(
                                    NotificationResult(
                                        channel=ch,
                                        user_id=user.user_id,
                                        recipient_masked="<masked>",
                                        status=DeliveryStatus.FAILED.value,
                                        provider="translator",
                                        detail=f"Message formatting failed (category=translation_error, correlation_id={corr_id}).",
                                        error_category="translation_error",
                                        correlation_id=corr_id,
                                    )
                                )
                        continue

                    lang_results = self._dispatch_to_user(
                        effective_user,
                        alert,
                        channels=channels_for_lang,
                        leases=channel_leases,
                        claim_ttl=claim_ttl,
                        check_time=current_time,
                    )
                    for result in lang_results:
                        final_result, is_ambiguous, recovery_req = (
                            self._finalize_channel_result(
                                alert=alert,
                                result=result,
                                lease=channel_leases[result.channel],
                                current_time=current_time,
                            )
                        )
                        if is_ambiguous:
                            ambiguous_deliveries += 1
                        if recovery_req:
                            recovery_required_deliveries += 1
                        user_results.append(final_result)

                all_results.extend(user_results)
                succeeded_count = sum(1 for r in user_results if r.success)
                failed_count = sum(
                    1
                    for r in user_results
                    if not r.success and not r.is_ambiguous
                )

                notifications_sent += succeeded_count
                notifications_failed += failed_count

                if succeeded_count > 0:
                    alerts_sent += 1
                    if failed_count > 0 or disabled_count_for_user > 0:
                        partial_failures += 1
                elif failed_count > 0 or disabled_count_for_user > 0:
                    alerts_failed += 1

        return AlertProcessingSummary(
            total_predictions=len(predictions),
            invalid_predictions=invalid_count,
            ignored_predictions=ignored_count,
            actionable_predictions=len(actionable),
            alerts_sent=alerts_sent,
            alerts_failed=alerts_failed,
            duplicates_skipped=duplicates_skipped,
            notifications_sent=notifications_sent,
            notifications_failed=notifications_failed,
            partial_failures=partial_failures,
            stale_predictions=stale_count,
            future_predictions=future_count,
            superseded_predictions=superseded_count,
            ambiguous_deliveries=ambiguous_deliveries,
            recovery_required_deliveries=recovery_required_deliveries,
            results=tuple(all_results),
        )

    def process_from_files(
        self,
        predictions_path: Path | None = None,
        users_path: Path | None = None,
        now: datetime | None = None,
    ) -> AlertProcessingSummary:
        """Convenience runner that loads JSON records from mock_data files."""
        raw_predictions = load_json_records(
            predictions_path or self.config.mock_predictions_path
        )
        raw_users = load_json_records(users_path or self.config.mock_users_path)
        return self.process_predictions(raw_predictions, raw_users, now=now)
