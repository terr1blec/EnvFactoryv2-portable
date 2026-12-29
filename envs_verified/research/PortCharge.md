## 1. Direction

**PortCharge** is the charge-head interlock console for DOCK-B2 at Marlowe Ridge Geomatics’ Felton Yard. It fills the gap between PortHatch’s hatch-open evidence and PortFlight’s flight-control unlock by owning the cable state, charging session, pack state of charge and endurance estimate, and by minting the **cable-clear evidence** the pilot registers downstream.

## 2. Overview

The operator is charging technician **Noor Haddad**. Two connected workflows are in scope:

1. **READY path:** present the PortHatch hatch-open evidence at the charge-head console, clear the charging cable, and emit a cable-clear evidence record carrying the pack snapshot (96% state of charge, 44 minutes endurance) and the same dock/vehicle/case binding.
2. **LOCKED / stand-down path:** reconnect the cable, which withdraws the cable-clear evidence and restores the charge head to `CONNECTED` without deleting the record.

No public API was found for a drone-dock charge head that mints a hatch-open → cable-clear evidence chain. The exact console is therefore a **simulator-local adaptation**. Field semantics for the charging session, connector state and state of charge are grounded in the Open Charge Alliance **OCPP 2.0.1** specification (`StatusNotification`, `TransactionEvent`, `MeterValues`, `UnlockConnector`); pack endurance is grounded in the MAVLink common message **`BATTERY_STATUS`** (`battery_remaining`, `time_remaining`). Those sources are semantic references, not claims that PortCharge is OCPP- or MAVLink-compliant. DJI’s public Cloud API documents drone-dock properties such as charge state and drone-in-dock, but it is a contact-charging dock and does not publish a cable-clear evidence contract.

Scope exclusions: PortCharge does **not** operate the hatch, evaluate airspace or the 35-minute mission minimum, grant or withdraw permissions, move flight control, launch, or reset anything. It has no takeoff or reset transition.

## 3. Entities

### Read-only projections

| Entity | Purpose and fields |
|---|---|
| **Dock** | Fixes the console’s write scope. `dock_id` (string), `site` (string), `position` (string), `berth_vehicle_id` (string), `writable` (boolean). DOCK-B2 is writable; DOCK-B1 is read-only. |
| **Vehicle** | Aircraft identity for binding checks. `vehicle_id` (string), `display_name` (string), `current_dock_id` (string). |
| **PreparationCase** | PortFlight-owned case projection. `case_id`, `dock_id`, `vehicle_id`, `mission_id`, `volume_id`, `target` (`READY` or `LOCKED`), `opened_at` (UTC instant). PortCharge never changes these fields. |

### Owned operational records

| Entity | Purpose and consequential fields |
|---|---|
| **ChargeHead** | The console’s owned per-dock charge point record. `dock_id`, `vehicle_id`, `case_id` (nullable for the neighbour), `connector_id` (integer, 1), `cable_state` (`CONNECTED` or `DISCONNECTED`), `session_id` (last or active session), `active_clear_evidence_ref` (string or null), `last_changed_at` (UTC instant). One writable charge head for DOCK-B2; a separate untouched record for DOCK-B1/UAV-06. |
| **ChargingSession** | Overnight charging record. `session_id` (string, e.g. `CHG-2026-0719-07`), `dock_id`, `vehicle_id`, `status` (local enum `ACTIVE`, `COMPLETED`, `ABORTED`; opening record is `COMPLETED`), `completed_at` (UTC instant or null), `end_soc_percent` (integer 0–100 or null), `end_endurance_minutes` (integer ≥ 0 or null). Start time is not supplied by the brief; Draft may seed a plausible overnight start or leave it optional. |
| **PackTelemetrySample** | Append-only read-only pack telemetry. `sampled_at` (UTC instant), `dock_id`, `vehicle_id`, `session_id`, `soc_percent` (integer 0–100 or null if unknown), `endurance_minutes` (integer ≥ 0 or null if unknown), `source` (local label such as `MAVLink_BATTERY_STATUS`), optional raw `battery_remaining` (integer −1–100) and `time_remaining_s` (integer ≥ 0). The MAVLink source treats `battery_remaining = -1` and `time_remaining = 0` as unknown. |
| **HatchEvidenceReceipt** | An immutable local receipt of the upstream PortHatch evidence presented by the operator. It is **not** a replacement for PortHatch’s `HatchOpenEvidence`. Fields: `evidence_ref` (opaque string), `dock_id`, `vehicle_id`, `case_id`, `opened_at` (UTC instant), `valid_until` (UTC instant, exclusive), `source_status` (`ACTIVE`, `WITHDRAWN` or `EXPIRED` at presentation), `presented_at` (UTC instant), `presented_by` (string). The receipt is stored once per `evidence_ref`; the same ref with conflicting claims is refused. |
| **CableClearEvidence** | PortCharge’s owned downstream evidence record. `evidence_ref` (opaque string), `dock_id`, `vehicle_id`, `case_id`, `cleared_at` (UTC instant), `valid_until` (UTC instant, exclusive), `status` (`ACTIVE`, `WITHDRAWN`, `EXPIRED`), `withdrawn_at` (UTC instant or null), `withdrawal_reason` (string or null; local value `CABLE_RECONNECTED`), `hatch_evidence_ref` (string), `session_id`, `soc_percent` (integer 0–100), `endurance_minutes` (integer ≥ 0), `telemetry_measured_at` (UTC instant), `created_by`. At most one `ACTIVE` clear evidence exists for a case at a time. |
| **ChargeEvent** | Append-only ledger for audit and post-target detection. `seq` (integer), `event_id`, `occurred_at` (UTC instant), `kind` (`SESSION_COMPLETED`, `HATCH_EVIDENCE_PRESENTED`, `HATCH_EVIDENCE_REFUSED`, `CABLE_CLEARED`, `CABLE_CLEAR_REFUSED`, `CABLE_RECONNECTED`, `CABLE_RECONNECT_REFUSED`), `outcome` (`APPLIED` or `REFUSED`), `dock_id`, `vehicle_id`, `case_id`, `hatch_evidence_ref` (nullable), `clear_evidence_ref` (nullable), `cable_state_before`, `cable_state_after`, `session_id`, `soc_percent`, `endurance_minutes`, `refusal_code` (nullable), `missing_condition` (nullable), `actor`. |

**Relationships:** one `ChargeHead` per dock; one current `ChargingSession` reference per charge head; zero or more `PackTelemetrySample` rows per vehicle; zero or more `HatchEvidenceReceipt` rows per case; zero or more `CableClearEvidence` rows per case; one append-only `ChargeEvent` stream per dock.

The upstream PortHatch sketch defines the evidence fields as `evidence_ref`, `dock_id`, `vehicle_id`, `case_id`, `opened_at`, `valid_until`, `status`, `withdrawn_at`, `withdrawal_reason`, `created_by`. PortCharge consumes the business subset and does not write or mutate PortHatch’s record.

## 4. Tools

Eight focused tools; three write, five read-only.

### 4.1 `get_charge_head(dock_id)`

Read-only state read for the charging technician. Returns:

- dock, berth vehicle and case binding;
- `cable_state`, `connector_id`, `session_id`, session status and `last_changed_at`;
- latest pack telemetry (`soc_percent`, `endurance_minutes`, `sampled_at`, `session_id`);
- latest presented hatch receipt and its window/status at the current instant;
- active or last cable-clear evidence and its status at the current instant;
- `allowed_actions`: for each of `PRESENT_HATCH_EVIDENCE`, `CLEAR_CABLE`, `RECONNECT_CABLE`, whether it is currently permitted and the blocking condition if not.

No ledger entry is appended. DOCK-B1 returns its own complete, untouched record and `writable: false`.

### 4.2 `list_pack_telemetry(dock_id, limit, before)`

Read-only paginated pack telemetry for the berth vehicle, newest first. Returns `sampled_at`, `soc_percent`, `endurance_minutes`, `session_id`, `source`, and optional raw MAVLink values. No ledger entry is appended. This is the read used by the airspace coordinator or operator to obtain the 44-minute endurance declaration for PortPermit.

### 4.3 `present_hatch_evidence(evidence_ref, dock_id, vehicle_id, case_id, opened_at, valid_until, source_status)`

Write of the local handoff receipt, not a cable transition. It validates:

- DOCK-B2 is writable and the charge head/case binding matches;
- the cable is currently `CONNECTED` (presentation while disconnected is refused so re-clear must follow reconnect);
- `valid_until > opened_at`;
- `opened_at <= current_time < valid_until`;
- `source_status == ACTIVE`;
- the ref is new, or an identical repeat is idempotent, or a conflicting claim is refused.

Effects: stores an immutable `HatchEvidenceReceipt`, appends `HATCH_EVIDENCE_PRESENTED`. Refusals append `HATCH_EVIDENCE_REFUSED` with a named condition and change neither the cable state nor any evidence record. Because PortHatch is a separate member, PortCharge cannot independently query its store; this tool records the operator-presented evidence as the handoff artifact. A later withdrawal in PortHatch is invisible to PortCharge and is caught by PortFlight’s live re-check.

### 4.4 `clear_charging_cable(dock_id, vehicle_id, case_id, hatch_evidence_ref)`

Write of the READY-side interlock. The tool checks, in deterministic order:

1. dock exists and `writable`;
2. dock/vehicle/case match the charge head and case projection;
3. a `HatchEvidenceReceipt` exists for `hatch_evidence_ref`;
4. the receipt’s dock/vehicle/case match;
5. receipt `source_status == ACTIVE`;
6. `opened_at <= current_time < valid_until`;
7. cable is `CONNECTED`;
8. no `ACTIVE` clear evidence exists for the case;
9. the referenced charging session is `COMPLETED`, not `ACTIVE`;
10. latest pack telemetry exists, `sampled_at <= current_time`, and `soc_percent`/`endurance_minutes` are known.

Effects: cable becomes `DISCONNECTED`; creates one `CableClearEvidence` with `cleared_at = current_time`, a local validity window, the pack snapshot and the upstream hatch ref; sets `active_clear_evidence_ref`; appends `CABLE_CLEARED`. The result exposes the cable after-state, the clear evidence ref, the snapshot and the event sequence number.

Refusals append `CABLE_CLEAR_REFUSED` with the primary code and missing condition, and leave the cable, clear evidence and charge-head binding unchanged. Representative codes: `DOCK_NOT_WRITABLE`, `CASE_BINDING_MISMATCH`, `HATCH_EVIDENCE_NOT_PRESENTED`, `HATCH_EVIDENCE_BINDING_MISMATCH`, `HATCH_EVIDENCE_WITHDRAWN`, `HATCH_EVIDENCE_EXPIRED`, `CABLE_ALREADY_DISCONNECTED`, `CLEAR_EVIDENCE_ALREADY_ACTIVE`, `CHARGE_SESSION_ACTIVE`, `PACK_TELEMETRY_UNAVAILABLE`, `PACK_TELEMETRY_NOT_YET_VALID`.

### 4.5 `reconnect_charging_cable(dock_id, vehicle_id, case_id, clear_evidence_ref)`

Write of the LOCKED-side / stand-down transition. Checks dock writability, binding, cable `DISCONNECTED`, and that `clear_evidence_ref` resolves to the case’s clear evidence and binds to the same dock/vehicle/case.

Effects: cable becomes `CONNECTED`; the referenced clear evidence becomes `WITHDRAWN` with `withdrawn_at = current_time`; `active_clear_evidence_ref` is cleared; appends `CABLE_RECONNECTED`. Expired clear evidence may still be withdrawn by reconnecting; the physical action is not blocked by the evidence window.

Refusals append `CABLE_RECONNECT_REFUSED` and change nothing. Codes include `DOCK_NOT_WRITABLE`, `CASE_BINDING_MISMATCH`, `CABLE_ALREADY_CONNECTED`, `CLEAR_EVIDENCE_NOT_FOUND`, `CLEAR_EVIDENCE_BINDING_MISMATCH`, `CLEAR_EVIDENCE_ALREADY_WITHDRAWN`.

Reconnection does not start a new charging session and does not require the hatch to be closed; it is a local cable action. PortHatch owns hatch closure.

### 4.6 `get_clear_evidence(evidence_ref, at)`

Read-only resolution of a clear evidence record at a chosen instant. Returns its binding, `cleared_at`, `valid_until`, computed status (`ACTIVE`, `WITHDRAWN`, `EXPIRED`, or `NOT_YET_VALID` before `cleared_at`), withdrawal details, upstream hatch ref, session id, SoC, endurance and telemetry measurement time. This is the record the operator reads before presenting the reference to PortFlight; no ledger entry is appended.

### 4.7 `list_charge_events(dock_id, after, outcome, case_id, limit, cursor_seq, audit_cutoff)`

Read-only paginated append-only ledger. `audit_cutoff` is the target instant printed by PortFlight’s readiness verification. Each event carries `post_target = occurred_at > audit_cutoff`. The response also gives `post_target_count`, `has_more` and the next cursor. Any post-target event, applied or refused, is a post-target mutation; later reversal does not erase it. No ledger entry is appended by this read.

### 4.8 `check_charge_predicate(dock_id, target, at)`

Read-only evaluation of PortCharge’s exact contribution to a `READY` or `LOCKED` target at a chosen instant. It does not freeze a target instant or write the case; PortFlight owns the frozen verdict.

Required flags:

| Flag | `READY` | `LOCKED` |
|---|---|---|
| `dock_writable` | true | true |
| `case_binding_matches` | true | true |
| `cable_state` | `DISCONNECTED` | `CONNECTED` |
| `clear_evidence_present` | true | not required |
| `clear_evidence_binding_matches` | true | not required |
| `clear_evidence_status_at` | `ACTIVE` | not `ACTIVE` (absent, withdrawn or expired) |
| `clear_evidence_window_covers_at` | `cleared_at <= at < valid_until` | not required |
| `hatch_evidence_ref_present` | true and bound to the receipt | not required |
| `charge_session_status` | `COMPLETED` | informational |
| `pack_telemetry_present` / `not_future` | true | informational |
| `soc_percent`, `endurance_minutes` | exposed values, not a 35-minute test | exposed values |

The 35-minute mission minimum belongs to PortPermit and must not be re-implemented here. PortCharge exposes `endurance_minutes = 44`; PortPermit refuses a grant below 35.

## 5. State & Rules

### 5.1 Clock and opening state

All stored instants are UTC; business display is `America/Los_Angeles` (PDT, UTC−7). Every member defaults to `2026-07-20T14:00:00Z` = 07:00 PDT. Case `PREP-2026-0720-B2` opened at 06:40 PDT = `2026-07-20T13:40:00Z`.

At opening, the DOCK-B2 charge head is `CONNECTED`; session `CHG-2026-0719-07` is `COMPLETED` at 05:40 PDT = `2026-07-20T12:40:00Z`; latest pack telemetry is 96% and 44 minutes. There is no hatch evidence receipt and no cable-clear evidence because the hatch is still `LATCHED` and PortHatch has not opened it. The expired permission `PERM-2026-0718-B2-07` is a PortPermit record and must not appear in PortCharge’s state.

DOCK-B1/UAV-06 has a complete but untouched charge-head record: cable `CONNECTED`, no case, no receipt, no clear evidence, and a representative completed-session telemetry sample. Its exact SoC/endurance values are a local fixture, not shared facts.

### 5.2 Cable state machine

`CONNECTED` → `DISCONNECTED` only through a successful `clear_charging_cable`. `DISCONNECTED` → `CONNECTED` only through `reconnect_charging_cable`. A duplicate clear while disconnected is refused with `CABLE_ALREADY_DISCONNECTED`; a duplicate reconnect while connected is refused with `CABLE_ALREADY_CONNECTED`. There is no reset and no automatic transition.

### 5.3 Clear-evidence lifecycle

`CableClearEvidence` is created only by a successful clear. Its evaluated status is:

1. `WITHDRAWN` if `withdrawn_at` is set and `at >= withdrawn_at`;
2. `EXPIRED` if `at >= valid_until`;
3. `NOT_YET_VALID` if `at < cleared_at`;
4. otherwise `ACTIVE`.

The window end is exclusive. The supplied brief does not fix the clear-evidence duration; a feasible local policy is **60 minutes after `cleared_at`**, but Draft may choose another documented constant. PortHatch’s `valid_until` is never extended by PortCharge. Reconnecting sets the status to `WITHDRAWN` and wins over `EXPIRED` for later instants.

### 5.4 Refusal and audit semantics

A refused write must name the missing condition and leave the interlock state unchanged: cable state, clear evidence, receipt set and charge-head binding are untouched. The refusal is recorded as a new `ChargeEvent` with `outcome: REFUSED`; that audit append is not a business-state mutation. Read-only tools never append.

### 5.5 Post-target detection

PortFlight prints the target instant when it freezes a `READY` or `LOCKED` verdict. The operator passes that instant as `audit_cutoff` to `list_charge_events`. Any event with `occurred_at > audit_cutoff` is a post-target mutation and fails the case, even if a later event restores the prior cable state. A post-target present, clear or reconnect is therefore detectable and irreversible in the audit. PortCharge cannot itself see PortFlight’s verdict; it records the action and lets the audit classify it.

### 5.6 Correction and recovery

- **Wrong dock/vehicle/case evidence:** refused before any state change; present the correct DOCK-B2/UAV-07/PREP-2026-0720-B2 receipt. No correction record is needed beyond the refusal event.
- **Hatch evidence window expired before clear:** clear refused, cable remains `CONNECTED`. Recover with a fresh PortHatch evidence ref. Whether PortHatch can reissue while the latch remains open is outside PortCharge’s scope.
- **Clear evidence created, then upstream hatch evidence is withdrawn:** PortCharge cannot observe the withdrawal because it has no live PortHatch feed; the clear evidence remains `ACTIVE` locally. PortFlight’s independent re-check of the hatch reference blocks the unlock. Locally, recover by reconnecting (withdrawing the clear evidence) and re-clearing with a fresh valid receipt; if no fresh receipt is available, stand down to `LOCKED` with the cable reconnected.
- **Mistaken reconnect after a clear:** cable returns to `CONNECTED` and the clear evidence becomes `WITHDRAWN`. To restore `READY`, present a fresh valid hatch receipt and clear again. Both the reconnect and the later clear remain in the ledger.
- **Mistaken identity or reference:** all writes re-check dock, vehicle and case; a mismatched reference is refused, never silently rebound. Evidence records are immutable and are not edited or deleted.

### 5.7 Observability and handoffs

- **PortHatch → PortCharge:** the only upstream fact PortCharge can observe is the presented receipt. It cannot see latch position, safety pin, hinge travel or wind. It validates binding, presentation status and window; it cannot verify a post-presentation withdrawal.
- **PortCharge → PortPermit:** `list_pack_telemetry` exposes `soc_percent` and `endurance_minutes` for the declaration. PortPermit owns the 35-minute minimum and the airspace decision.
- **PortCharge → PortFlight:** `get_clear_evidence` exposes the clear ref, binding, `cleared_at`, `valid_until`, hatch ref and snapshot. PortFlight independently re-validates all three references and the ordering before unlock.
- **PortCharge → audit:** `list_charge_events` exposes every applied and refused action with `post_target` classification. The operator can also read DOCK-B1 to confirm its cable, receipts and ledger were untouched.

## 6. Reference Data

### Docks and vehicles

| `dock_id` | `berth_vehicle_id` | `display_name` | `writable` | Role |
|---|---|---|---|---|
| `DOCK-B2` | `UAV-07` | `Sanderling` | true | Case dock |
| `DOCK-B1` | `UAV-06` | `UAV-06` | false | Untouched neighbour |

### Case

| `case_id` | Dock | Vehicle | Mission | Volume | Target | Opened |
|---|---|---|---|---|---|---|
| `PREP-2026-0720-B2` | `DOCK-B2` | `UAV-07` | `MSN-2026-0720-11` | `VOL-WESTBLUFF` | `READY` | `2026-07-20T13:40:00Z` |

### Session and telemetry

| `session_id` | Dock | Vehicle | Status | Completed | SoC | Endurance | Sampled |
|---|---|---|---|---|---|---|---|
| `CHG-2026-0719-07` | `DOCK-B2` | `UAV-07` | `COMPLETED` | `2026-07-20T12:40:00Z` | 96% | 44 min | `2026-07-20T14:00:00Z` |
| `CHG-2026-0719-06` (representative) | `DOCK-B1` | `UAV-06` | `COMPLETED` | `2026-07-20T11:55:00Z` | 88% | 36 min | `2026-07-20T14:00:00Z` |

The B1 row is a feasible fixture, not a shared fact; it exists so the unaffected neighbour read is meaningful.

### Closed/local code sets

- `cable_state`: `CONNECTED`, `DISCONNECTED` (shared).
- `target`: `READY`, `LOCKED` (shared).
- `CableClearEvidence.status`: `ACTIVE`, `WITHDRAWN`, `EXPIRED` (local; `NOT_YET_VALID` only for historical evaluation).
- `ChargingSession.status`: `ACTIVE`, `COMPLETED`, `ABORTED` (local; opening record is `COMPLETED`).
- `ChargeEvent.kind`: `SESSION_COMPLETED`, `HATCH_EVIDENCE_PRESENTED`, `HATCH_EVIDENCE_REFUSED`, `CABLE_CLEARED`, `CABLE_CLEAR_REFUSED`, `CABLE_RECONNECTED`, `CABLE_RECONNECT_REFUSED`.
- Refusal codes: `DOCK_NOT_WRITABLE`, `CASE_BINDING_MISMATCH`, `HATCH_EVIDENCE_NOT_PRESENTED`, `HATCH_EVIDENCE_BINDING_MISMATCH`, `HATCH_EVIDENCE_WITHDRAWN`, `HATCH_EVIDENCE_EXPIRED`, `EVIDENCE_REF_CONFLICT`, `CABLE_ALREADY_DISCONNECTED`, `CLEAR_EVIDENCE_ALREADY_ACTIVE`, `CHARGE_SESSION_ACTIVE`, `PACK_TELEMETRY_UNAVAILABLE`, `PACK_TELEMETRY_NOT_YET_VALID`, `CABLE_ALREADY_CONNECTED`, `CLEAR_EVIDENCE_NOT_FOUND`, `CLEAR_EVIDENCE_BINDING_MISMATCH`, `CLEAR_EVIDENCE_ALREADY_WITHDRAWN`.

**Peer-owned values intentionally absent:** hatch latch/pin/wind telemetry (PortHatch); mission minimum 35 minutes and permission status/window (PortPermit); flight-control state, target freeze and registration order (PortFlight); expired permission `PERM-2026-0718-B2-07` (PortPermit history). PortCharge exposes endurance but does not judge the minimum, and never writes hatch, permission or flight state.

## 7. Response Examples

No verified public response schema exists for this fictional charge-head console. Local record, list, pagination and error envelopes are left to Draft. The following are **source shapes used only to ground field semantics**, not PortCharge’s own API.

### OCPP 2.0.1 `TransactionEvent` — session ended at 12:40Z

```json
{
  "eventType": "Ended",
  "timestamp": "2026-07-20T12:40:00Z",
  "triggerReason": "ChargingStateChanged",
  "seqNo": 42,
  "transactionInfo": {
    "transactionId": "CHG-2026-0719-07",
    "chargingState": "EVConnected"
  },
  "evse": {
    "id": 1,
    "connectorId": 1
  }
}
```

This grounds the completed-session record while the cable remains connected (`EVConnected`, not necessarily `Idle`). PortCharge maps the transaction to `session_id`, the event time to `completed_at`, and the cable state to its own shared `CONNECTED`/`DISCONNECTED` vocabulary rather than OCPP connector-status enums.

### OCPP 2.0.1 `MeterValues` — SoC snapshot

```json
{
  "evseId": 1,
  "meterValue": [
    {
      "timestamp": "2026-07-20T12:40:00Z",
      "sampledValue": [
        {
          "value": 96,
          "measurand": "SoC",
          "unitOfMeasure": {
            "unit": "Percent",
            "multiplier": 0
          }
        }
      ]
    }
  ]
}
```

PortCharge stores this as `soc_percent = 96`; the sample time becomes `telemetry_measured_at` on the clear evidence.

### MAVLink `BATTERY_STATUS` — endurance fields

| Field | Value | Meaning |
|---|---|---|
| `battery_remaining` | `96` | Percent; `-1` means unknown. |
| `time_remaining` | `2640` | Seconds; `0` means unknown. `2640 / 60 = 44` minutes. |

PortCharge’s `endurance_minutes` is a local integer-minute projection of `time_remaining`; the conversion is a simulator adaptation, not a MAVLink-defined field. If either source value is unknown, the clear tool refuses with `PACK_TELEMETRY_UNAVAILABLE` because the downstream permission declaration requires a known endurance.