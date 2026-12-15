## 1. Direction

**ReadingArchive** — the meter-data archive of the MeterLab ecosystem: an operator publishes numbered, immutable extraction versions of one commercial meter's stored interval reads, scoped by meter serial, quantity code and an America/Chicago date window, and hands the version reference to the calibration technician. It fills the "what the meter actually recorded" gap; it makes no accuracy, tolerance or maintenance statement.

## 2. Overview

The operator is a meter data archivist at Larkin Municipal Utilities, Larkin, Iowa (America/Chicago). Two connected workflows: (a) *scoped publication* — the archivist previews a scope (meter serial `M-44871`, quantity `KWH`, window 2026‑07‑06 00:00 through 2026‑07‑19 23:59 local), publishes immutable extraction **version 1** (1,344 fifteen‑minute intervals for `KWH`, plus the available `KW` register), and returns a reference; (b) *reference retrieval* — the calibration technician later reads that exact version and obtains interval values, per‑day totals/peaks and the `VALID`/`ESTIMATED` count, never a re‑computed or edited set. Correction coverage is versioning only: a corrected or re‑scoped extraction publishes as version 2 and version 1 stays byte‑identical.

**Source grounding.** No public vendor API exists for "Larkin Municipal Utilities"; ReadingArchive is a MeterLab‑local service, not a reproduction of a named product's endpoints. Its record semantics are grounded in the electric-industry interval-data model: NAESB REQ.21 **ESPI / Green Button** (`UsagePoint → MeterReading → ReadingType → IntervalBlock → IntervalReading`, interval length in seconds, integer values scaled by a power‑of‑ten multiplier, UTC instants, per‑interval timestamps — Green Button Alliance / NAESB REQ.21 documentation, ESPI 1.x and 2.x); **ANSI C12.19 / IEEE 1377** utility end‑device data tables (interval data tables, unit codes, scaled registers, per‑element data‑flags); and commercial interval‑retrieval / MDMS practice as documented for Itron **MV‑90 / MV‑Web** and Itron Enterprise Edition (channel/unit/multiplier configuration, begin‑ vs end‑labeled intervals) with **VEE** (validation‑estimation‑editing) marking estimated intervals rather than deleting them. Exact numeric enumerations of ESPI/C12.19 are deliberately *not* reproduced — the shared MeterLab code sets (`KWH`, `KW`, `VALID`, `ESTIMATED`, 900 s intervals) are the wire vocabulary (adaptation).

**Scope exclusions (stated once).** No accuracy class, tolerance, test points, certificates, repair orders, rated load, nameplate voltage, TOU/seasonal registers, kVA/kVARh, meter events or outage logs, raw pulse (KYZ) counts, billing determinants, demand resets, customer‑facing portal, or authentication/credential flows beyond the single signed‑in archivist. ReadingArchive never edits collected reads and never withdraws a version.

## 3. Entities

**MeterArchiveRecord** (archive's reference record for a metered service; read‑only to the operator).
- `meter_serial`: string, unique — fixed `M-44871`.
- `account_id`: string — fixed `SVC-20418`; authoritative in the archive's own record, not supplied by a caller.
- `customer_name` / `service_address`: display label — `Prairie Mills Bakery` (Larkin, IA service address; exact street line is a local fixture choice).
- `phase`: `THREE_PHASE` (shared fact).
- `commodity`: electricity only (ESPI `UsagePoint` analogue).
- `registers[]`: one entry per channel, each with `channel_id`, `quantity_code` ∈ {`KWH`, `KW`}, `unit` (`kWh` / `kW`), `value_decimals` = 3, `unit_multiplier` (> 0; the pulse‑to‑engineering‑unit factor of the C12.19/MV‑90 register — a per‑register constant, e.g. a 3‑phase commercial register with multiplier 40 is a plausible scenario value), `interval_length_seconds` = 900, `coverage_start_local`, `coverage_end_local`.
- Deliberately absent: rated load, accuracy class, tolerance, test points, certificate or repair state.

**IntervalReading** (the reading fact the archive owns; append‑only, collected upstream).
- Keys: `meter_serial` + `channel_id` + `interval_start_utc`.
- `interval_start_utc`: ISO‑8601 UTC instant; `interval_end_utc` = start + 900 s. Storage in UTC follows ESPI/Green Button; local `America/Chicago` offset is a presentation attribute.
- `interval_start_local`: wall clock with explicit offset, e.g. `2026-07-06T00:00:00-05:00` (CDT in July).
- **Interval labeling (adaptation, must be fixed):** intervals are labeled by their **start**, so local days group cleanly: a local day is `00:00 … 23:45` start‑labeled; the last interval of 19 July starts `2026-07-19T23:45:00-05:00` and ends `2026-07-20T00:00:00-05:00`. Source recorders differ (MV‑90 supports begin‑ or end‑labeled intervals); this choice is local and must never be mixed within a meter.
- `value`: non‑negative decimal, 3 decimals, engineering units **after** the register multiplier (kWh for `KWH`, kW for `KW`). No nulls in a publishable window.
- `quality`: closed set `VALID` | `ESTIMATED`. `ESTIMATED` = an interval whose pulses were not received and which VEE replaced from a documented estimation method upstream; the archive records the flag, it does not estimate. (Shared code set; ESPI/C12.19 quality encodings differ — mapping is an adaptation.)
- Consistency fact for `KW`: a 15‑minute average demand equals interval energy ÷ 0.25 h, i.e. ≈ 4 × the same interval's `KWH` value within rounding. Used as a sanity note, not a hard gate.

**ExtractionScope** (the caller's request; not a persisted business record if the preview/publish design is used).
- `meter_serial` (required), `quantity_code` (required, closed set), `window_start_local` and `window_end_local` (required, America/Chicago wall clock with offset, both endpoints inclusive), `interval_length_seconds` (optional; default and only accepted value 900 — must equal the register's), `reason_code` (shared: `BILLING_DISPUTE`), `external_reference` (free text; the archivist records `BD-2026-0719` here **as an unverified caller claim**, not as archive‑validated truth), `requested_by`.
- Resolved `window_start_utc` / `window_end_utc` are derived, never caller‑supplied.

**ExtractionVersion** (the immutable, numbered snapshot — the archive's observable output).
- `extraction_reference` (string, unique; local format chosen by Draft, e.g. `EX-2026-0719-01`) + `version_number` (integer ≥ 1, monotonic within the `meter_serial` + `quantity_code` lineage). Version **1** is the first publication for `M-44871` / `KWH`.
- Frozen copy of the scope, `published_at_utc` and `published_at_local`, `published_by`.
- `interval_count`, `valid_count`, `estimated_count`, `window_total` (for `KWH`: sum of interval kWh; for `KW`: window peak kW with its interval start/end), `daily_totals[]`, and a content digest over the canonical row set (optional local integrity field; ESPI has no such field).
- Rows themselves are immutable and are read back only through the version reference.
- **No supersession links.** ESPI/utility archive practice aside, MeterLab's extraction versions are independent standalone snapshots; downstream certificate supersession (CalibrationBench) is *not* mirrored here.

**DailyTotal** (derived, part of a version; the archivist and technician both read it).
- `local_date` (YYYY‑MM‑DD, America/Chicago), `quantity_code`.
- For `KWH`: `total_kwh` (sum of all intervals of that local day, **including** estimated ones), 3 decimals, plus `valid_count` / `estimated_count` for the day.
- For `KW`: `peak_kw` (maximum interval value of the day) with `peak_interval_start_local` / `peak_interval_end_local`, plus counts. `total_kw` is meaningless and must not be emitted.
- Never assume 96 intervals per day: DST transition days carry 92 or 100 quarter‑hour intervals (ESPI interval‑block semantics); the shared window (6–19 July 2026) contains no transition.

## 4. Tools

Recommended shape: a read‑only preview, one atomic publish, and version‑scoped reads — **no persisted draft records** (avoids orphan/unsent artifacts and keeps "exactly version 1" unambiguous).

1. **Meter/register lookup** — input `meter_serial`; optional `account_id` claim. Returns account, phase, per‑register quantity, unit, multiplier, decimals, interval length and `coverage_start_local` / `coverage_end_local`. Refuses unknown serial (not found) and refuses when a supplied account id contradicts the archive's record (claim vs. known fact) — the archive's own record wins; nothing is written.
2. **Preview extraction** (read‑only, writes nothing) — inputs as `ExtractionScope`. Validates scope, resolves local→UTC bounds, counts intervals, reports `interval_count`, `valid_count`, `estimated_count`, gap ranges if any, and the first/last interval instants. Enables the archivist to confirm 1,344 intervals before committing.
3. **Publish extraction** (the consequential write) — takes the same scope + `reason_code` + `external_reference` claim, re‑validates everything from scratch, and atomically creates version N+1 with its frozen rows, counts, totals and `published_at`. All refusals below are atomic: no version, no partial rows, no numbering gap.
4. **Get extraction version** — input `extraction_reference`; returns metadata + `daily_totals` + counts + window total. Optional `include_intervals=false` default. This is the reference the calibration technician stores and later reads.
5. **List intervals of a version** — input version reference **plus** a required narrow selector (`local_date`, or an interval range ≤ 1 local day) and `limit`/cursor; returns at most 96 rows per page for 900 s data. Unscoped row access (all rows of a version with no date selector, or any access to the raw reading store by meter only) is refused.
6. **List versions for a meter + quantity** (optional discovery) — input `meter_serial` + `quantity_code` (+ optional window); returns references, version numbers, `published_at`, counts. Scoped by meter and quantity; no "all meters" listing.

Not built: update/delete of a version, edit of a reading, manual estimation, accuracy/tolerance evaluation, certificate or repair fields, cross‑member lookups.

## 5. State & Rules

**Lifecycle.**
- *Readings*: collected upstream (VEE) → stored append‑only → readable only through published versions (plus the lookup/preview path, which returns counts and instants, not bulk values). No tool changes a collected reading; a bad upstream reading is fixed by a corrected upstream read plus a **new** extraction version.
- *Extraction*: scope → preview (no state) → published version (terminal, immutable) → optional later versions for the same or overlapping scope, each independent and readable forever. No withdrawal, no deleting version 1, no in‑place edit.
- *Publish time* is server‑assigned; a caller may not backdate or forward‑date it.

**Scope and filter rules (required inputs).** `meter_serial`, `quantity_code`, `window_start_local`, `window_end_local` are all mandatory — there is no default window and no unscoped list. `window_end` must be ≥ `window_start`; both endpoints inclusive; the maximum span is 31 local days (local cap; the shared window is 14 days). `quantity_code` must be one of the meter's programmed registers (`KWH`, `KW`); an unprogrammed quantity is refused rather than synthesised.

**Time rules.** Local wall clock + `America/Chicago` offset → UTC instants; in July 2026 the offset is −05:00 (CDT). Windows that span a DST transition must still resolve to exactly the instants present in storage (92/100‑interval days) and must not be re‑normalised to 96 intervals per day. Ambiguous or nonexistent local times (fall‑back 01:00–01:59, spring‑forward 02:00–02:59) must be rejected unless the caller qualifies the offset; no such instant occurs in the shared window.

**Availability/temporal boundary.** At the opening instant (2026‑07‑20T14:00:00Z = 09:00 local) the stored data ends with the interval ending `2026-07-20T00:00:00-05:00` (last start `2026-07-19T23:45:00-05:00`). A window reaching past available coverage is refused — the archive never fabricates or extrapolates future reads, and refuses reads of intervals that have not yet occurred.

**Completeness.** A publishable window must be fully covered by readings. Missing intervals (no record at all) cause an atomic refusal naming the gap ranges so the archivist can narrow or re‑scope the window. `ESTIMATED` intervals are **not** gaps: they are published, counted and included in totals, with `estimated_count` disclosed per version and per day. The archive never silently drops, replaces or re‑estimates them, and it never draws an accuracy conclusion from either flag — quality is a provenance fact, not a verdict.

**Immutability and correction.** `version_number` = highest existing number for that `meter_serial` + `quantity_code` + 1; references and content are write‑once. Publishing the same scope and identical content again is refused (dedupe) so version numbers stay meaningful; any real change (different window, corrected source reading, different quantity) yields version 2 and leaves version 1 unchanged and retrievable. Peers must be able to hold `extraction_reference` + `version_number` verbatim and re‑resolve them later; nothing in the archive re‑points an existing reference.

**Claims vs. facts.** `account_id` is authoritative in the archive and validated against the caller's claim; `external_reference` (`BD-2026-0719`) and `reason_code` are stored as recorded claims. The archive asserts no linkage to any certificate, repair order or dispute state, and refuses/ignores nothing downstream on their basis.

**Units and precision.** All energies kWh, demands kW, 3 decimals after the fixed per‑register multiplier; totals summed from stored values and rounded once to 3 decimals (half‑up); no unit conversion, no scaling at read time, no re‑multiplying by the multiplier on retrieval.

**Boundary.** ReadingArchive holds no `CL-0.5` tolerance, test‑point or accuracy logic; a caller asking it to grade accuracy gets no such capability.

*(Sourced: interval/UTC/scaling/interval‑length semantics — ESPI; register multiplier, per‑element flags, interval tables — ANSI C12.19/IEEE 1377; estimated‑interval flagging in VEE and begin/end interval labeling — MV‑90/IEE MDMS practice. Simulation choices: start‑labeled intervals, 31‑day cap, gap‑refusal, dedupe refusal, digest field, three‑decimal rounding.)*

## 6. Reference Data

| Code set | Values | Used by |
|---|---|---|
| Quantity code | `KWH` → kWh real energy, 3 dp, aggregated by **sum**; `KW` → kW demand, 3 dp, aggregated by **peak** | register lookup, scope validation, daily totals, interval rows |
| Quality flag | `VALID` (pulses received, no substitution); `ESTIMATED` (upstream VEE substitution for missing pulses) | interval rows, per‑day and per‑version counts |
| Interval length | 900 s (15 minutes) for both registers of `M-44871` | scope validation, pagination size, totals |
| Time zone | `America/Chicago`; July = UTC−05:00 | window resolution, daily grouping, display |
| Case reason | `BILLING_DISPUTE` (recorded claim) | extraction metadata |

**Prerequisite meter record (fixed by brief):** `meter_serial` `M-44871`, `account_id` `SVC-20418`, `Prairie Mills Bakery`, `THREE_PHASE`, registers `KWH` and `KW` (channel ids local, e.g. 1 and 2), interval length 900 s, multiplier a plausible commercial value (e.g. 40), coverage at least `2026-07-06T00:00:00-05:00` … `2026-07-20T00:00:00-05:00` (14 days = 1,344 intervals per quantity). A longer stored history (e.g. back to 1 June) is permitted; do not seed beyond the opening instant.

**Representative values (illustrative scenario magnitudes for a mid‑size bakery, to be regenerated by Draft, not a fixed fixture):** quarter‑hour `KWH` in the 6–10 kWh range (≈24–40 kW); daily `KWH` total 800–950 kWh; daily `KW` peak 55–65 kW; one communication gap on 2026‑07‑11 local 02:00–02:45 (4 intervals, `ESTIMATED`, values smoothed ≈ 6.4–7.1 kWh) and one on 2026‑07‑17 13:15–13:30 (1 interval) so that both versions of counts are non‑trivial; window total ≈ 12,000 kWh. `external_reference` `BD-2026-0719` carried on the version 1 publication.

No accuracy class, test‑point, tolerance or repair‑status catalog exists in this member; those shared code sets belong to CalibrationBench and RepairDesk.

## 7. Response Examples

**Limitation stated:** ReadingArchive is a simulator‑local service; no vendor endpoint, OpenAPI schema or SDK model is being reproduced, and no public spec exists for the fictional utility. Therefore no source response JSON is asserted here — the local version/list/pagination/error envelopes, field names and status codes are left to Draft, constrained by Entities (field types, nullability: `external_reference` may be null; `peak_*` fields present only for `KW`; `total_kwh` only for `KWH`; `daily_totals` always present) and by the State & Rules refusal set (unknown meter, account‑claim mismatch, invalid quantity, inverted/oversized/out‑of‑coverage window, gap‑incomplete window, unknown reference, unscoped interval list, duplicate content, unqualified DST‑ambiguous window).

**Semantic anchors only (documented structure, not a wire format to copy):** ESPI/Green Button represents this data as `IntervalBlock` → `IntervalReading` with a `timePeriod` (`start` instant + `duration` = 900 s), an integer value interpreted through `ReadingType`'s unit‑of‑measure and power‑of‑ten multiplier, and meter/usage‑point metadata above it; ANSI C12.19 interval tables supply the per‑register scalar and per‑element validity flags. The two‑value `VALID`/`ESTIMATED` set, the `KWH`/`KW` codes and the three‑decimal engineering values are MeterLab's shared contract, so any mapping from those standards is an adaptation, not a vendor fact.

**Handoff contract to preserve (no payload design here):** the published version must expose, at minimum, `extraction_reference`, `version_number`, `meter_serial` `M-44871`, `account_id` `SVC-20418`, `quantity_code`, `window_start_local`/`window_end_local`, `interval_length_seconds`, `published_at`, `interval_count`/`valid_count`/`estimated_count`, `daily_totals[]` and interval rows with `interval_start_utc`/`interval_start_local`, `value`, `quality` — enough for the calibration technician to mirror version 1 as case evidence and to key CalibrationBench's case by the same meter serial, account and window.

**Minor brief/source notes (no conflict):** (1) ESPI represents instants in UTC while the shared contract specifies America/Chicago windows — resolved by storing UTC and resolving local windows explicitly, as above. (2) Real MDMS deployments usually also expose interval begin/end labeling options and TOU registers; both are intentionally excluded here. (3) Unresolved local detail left to Draft: extraction reference format, page size beyond the 96‑row daily cap, and error code naming.