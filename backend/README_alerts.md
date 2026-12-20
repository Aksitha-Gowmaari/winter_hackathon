# WinterGuard — Alerts & Notifications Module

Local-first implementation of the **WinterGuard Alerts & Notifications** module.
All notification and translation paths run locally with mock services only; no
AWS credentials, cloud resources, or real outbound messages are used.

## Implemented Capabilities

### 1. Four Supported Languages & Fallback
- **Supported languages:** English (`en`), Hindi (`hi`), Tamil (`ta`), and Telugu (`te`).
- **Fallback:** Unsupported or missing language codes default safely to English (`en`).
- **Channel/language grouping:** Overlapping saved locations for a user are grouped deterministically by `(channel, language)`. When overlapping locations specify conflicting languages for the same channel, `user.preferred_language` takes precedence if present; otherwise selection is deterministic by `location_id`.
- *(Note: Local text templates cover all four languages. Regional TTS voice synthesis via AWS Polly is not yet implemented or verified.)*

### 2. Geographic Matching & Pilot Limits
- Matches each saved location (`latitude`, `longitude`, `alert_radius_km` in `2–20 km`, `risk_threshold`) against prediction centre coordinates and `cell_boundaries` (bounding boxes, GeoJSON Polygons, or vertex lists) using **exact spherical great-circle (geodesic) arc distance** (`haversine_km` + 3D unit-vector arc projection) and **gnomonic point-in-polygon** checks (`geo.py`).
- Spherical Earth (`R = 6371.0 km`) vs. WGS84 ellipsoid flattening can differ by up to ~`0.5%` (~`0.1 km` at a `20 km` radius).
- **Provisional pilot geometry bounds** (subject to AI/data team confirmation):
  - Latitudes within `[-75.0°, +75.0°]`
  - Max cell edge `50.0 km`, max vertex span `100.0 km`, max aspect ratio `10:1`
  - Antimeridian-crossing polygons (`> 180°` longitude span), holes, unclosed GeoJSON rings, and self-intersecting polygons are rejected explicitly.

### 3. Prediction Freshness & Consolidation
- All timestamps are normalized to UTC.
- Predictions older than `max_prediction_age_minutes` (default `360` minutes / 6 hours) or further ahead than `max_future_skew_minutes` (default `5` minutes) are rejected.
- Same-batch predictions for the same `cell_id` are consolidated by newest `predicted_at` (with higher risk severity as tie-breaker) **before** actionable filtering (`High`/`Severe`), so risk reduction (`Severe -> Low`) suppresses outdated alerts and escalation (`High -> Severe`) uses the newest risk level.
- Cross-batch out-of-order predictions older than the latest prediction seen for a `cell_id` are skipped.

### 4. Per-Channel Deduplication, Claim Lifecycle & Reconciliation
- Deduplication and delivery tracking key on `(user_id, cell_id, risk_level, channel)` with a configurable `dedup_window_hours` (default `3` hours).
- **Claim lifecycle states (`DeliveryStatus`):**
  - `claimed`: Acquired atomically via `try_claim_delivery()` with a unique `claim_token`, monotonically increasing `fencing_version`, and `claim_timeout_seconds` lease (default `300s`). Supports heartbeat lease renewal (`renew_claim`) with a thread-safe `lease_lost` signal and pre-send lease checks.
  - `sent`: Provider accepted the request and local state persisted; blocks duplicate sends for `dedup_window_hours`.
  - `failed`: Provider rejected the request (or formatting failed, or lease expired before send); immediately eligible for retry while keeping the same logical `idempotency_key`.
  - `ambiguous`: Provider outcome is unknown, lease was lost while a provider request was in flight, OR provider accepted the request while persistence failed or the claim expired without a peer completing `"sent"`. Recorded in `DeliveryOutbox` (`InMemoryDeliveryOutbox`) and **never automatically resent merely because a lease expires**.
- **Verified reconciliation boundary:** `reconcile_ambiguous_delivery()` requires delivery-bound `ReconciliationEvidence` verified by `ProviderReceiptVerifier` (`InMemoryProviderReceiptRegistry` locally) or `OperatorDecisionAuthorizer` (`InMemoryOperatorDecisionRegistry` locally), preventing fabricated, mismatched, replayed, or conflicting evidence. Local dataclasses and in-memory registries do **not** authenticate operators in production (IAM/OIDC is required).
- Finalizing a claim requires **both** valid `claim_token`/`fencing_version` ownership **and** an unexpired lease (`sent_at < expires_at`).
- If **both** `history_store` and `outbox` writes fail after provider acceptance (or reconciliation fails), `AlertEngine` retains an in-process fail-closed recovery guard (`_recovery_required_keys`, category `recovery_required`) until every persistence transition succeeds.

### 5. Retry Behaviour & Provider Idempotency Contract
- Every notifier must declare `supports_idempotency = True` and accept `alert.idempotency_key`.
- `idempotency_key` is scoped to the logical delivery cycle `(user_id, cell_id, risk_level, channel, cycle_anchor)`.
- `DeduplicatingProviderFake` (`notify.py`) verifies provider-side deduplication separately from database fencing during local testing. It does **not** prove that real AWS SNS, SES, or Polly APIs provide identical idempotency semantics.

### 6. Security, Enabled Channels & Fail-Closed Production Configuration
- `enabled_channels` (`WINTERGUARD_ENABLED_CHANNELS`, default `sms,email,voice`) is enforced both at startup and during actual delivery—disabled channels are skipped/rejected with `channel_disabled`.
- Raw notifier, translator, voice, history, outbox, and reconciliation exception messages are never logged or returned to callers; failures return `error_category` and `correlation_id`.
- Setting `use_mock_services=False` fails closed unless an explicit `ProductionAdapterRegistry` is provided with registered non-mock adapters for every enabled channel, a unified `DurableAlertStore`, and production `ProviderReceiptVerifier` / `OperatorDecisionAuthorizer` implementations. Because real AWS adapters do not exist yet, production mode remains disabled and fails closed.

## Local Concurrency Limitations & Future AWS Requirements
- **Process-local state lost on restart:** `InMemoryAlertHistoryStore`, `InMemoryDeliveryOutbox`, `_recovery_required_keys`, and local evidence registries are process-local only. State is **lost on process restart** and is **not** atomic across separate AWS Lambda instances.
- **Future AWS blockers (not yet implemented):**
  - Unified `DurableAlertStore` backed by DynamoDB conditional transactions (`TransactWriteItems` / `ConditionExpression`) covering claims, delivery state, outbox records, and atomic reconciliation.
  - Real `Notifier`, `Translator`, and `VoiceSynthesizer` adapters for AWS SNS, SES, Translate, and Polly, with verified per-service idempotency behavior.
  - Authenticated operator audit workflow (IAM/OIDC) and live provider receipt lookup for `ProviderReceiptVerifier` / `OperatorDecisionAuthorizer`, plus SQS retries, DLQ, and CloudWatch monitoring.

## Unresolved Data Contract Questions for the AI / Data Team

No unconfirmed upper bounds have been invented in code. Please confirm:

1. **Metric units and scales:**
   - `visibility`: Confirm unit (`km` vs `m`) and valid upper bound (currently validated as finite `>= 0.0`).
   - `aqi`: Confirm scale standard (e.g., CPCB/EPA) and whether values above `500` are valid (currently validated as finite `>= 0.0`).
   - `temperature`: Confirm unit (`°C`) and expected sensor min/max bounds (currently finite floats including negative temperatures).
   - `risk_score`: Confirm scale (`0.0–1.0` vs `0–100`) and whether `risk_score` should ever override `risk_level` (currently validated as finite `>= 0.0`).
2. **Grid cell geometry contract:**
   - Confirm exact AI prediction cell size, shape (grid rectangle vs irregular polygon), and whether provisional limits (`MAX_CELL_EDGE_KM=50.0`, `MAX_CELL_SPAN_KM=100.0`, `MAX_CELL_ASPECT_RATIO=10.0`, `PILOT_MAX_ABS_LATITUDE=75.0`) match target deployment regions.
3. **Freshness & lease defaults:**
   - Confirm `max_prediction_age_minutes=360`, `max_future_skew_minutes=5`, and `claim_timeout_seconds=300`.
4. **Overlapping location language conflict rule:**
   - Confirm whether `user.preferred_language` should take precedence when two matching saved locations configure different languages for the same channel.

## Verification & Local Demonstration

Run from `D:\aws hackathon\backend` (PowerShell):

```powershell
python -m compileall lambdas common tests
python -m pytest -v
python run_demo.py
```
