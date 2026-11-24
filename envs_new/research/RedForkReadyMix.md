1. **Direction**

RedForkReadyMix is the ready-mix supplier’s dispatch and batch-ticket desk for the Crosstown Arena foundation. It fills the supplier-side gap between CrosstownBuilders’ concrete order and SoonerMaterialsLab’s test order: it schedules a truck, issues the versioned delivery ticket that evidences the batch, and corrects or voids that ticket without editing any peer record.

2. **Overview**

The signed-in operator is RedFork’s dispatch supervisor at its Tulsa batch plant. The connected workflows are: (a) receive and version the contractor’s concrete order, then reserve a truck and batch time against the current ACTIVE order; and (b) prepare and export a FINAL delivery ticket to both CrosstownBuilders and SoonerMaterialsLab, with later correction/void versions and complete readback. The source product is simulator-local; no public OpenAPI/SDK for RedFork or a named vendor is reproduced. The business basis is ASTM C94/C94M ready-mixed concrete practice, the fixed ecosystem wire contract, and common U.S. ready-mix dispatch/ticket practice. Commercial ready-mix platforms such as Command Alkon advertise order-and-ticket APIs, but their schemas are not public, so no vendor endpoint is claimed here [Command Alkon APIs](https://apac.commandalkon.com/products/apis/). Scope excludes order ownership, mix-design approval, field sampling, cylinder testing, strength reports, engineer acceptance, city inspection, pricing, invoicing, and payment. Peers enter and leave only through the declared handoffs.

3. **Entities**

**ReceivedConcreteOrder** — peer-owned authorization to supply a quantity of a named mix to the project. RedFork stores every received version verbatim and cannot edit, cancel, reprice, or reissue it.

| Field | Type / unit | Consequence |
|---|---|---|
| `order_id` | string | Peer-owned business ID; RedFork never allocates it. |
| `order_version` | positive integer | Versions are immutable and never reused; current = highest version received. |
| `order_status` | `ACTIVE` \| `CANCELLED` | Current version’s status controls whether new dispatch/tickets are allowed. |
| `project_id` | string | Must match a seeded project reference; `TUL-ARENA-2026`. |
| `permit_id` | string | Carried as order metadata only; RedFork has no permit authority and must not gate dispatch on it. |
| `mix_id` | string | Must match a seeded mix reference; `MD-17-2500`. |
| `pour_location` | string | Carried on the order only; the fixed ticket payload does not contain it. |
| `quantity` | decimal cubic yards | Authorized volume; unit is `yd3`. |
| `unit` | literal `yd3` | Do not convert to cubic metres or another unit. |
| `specified_slump_in` | decimal inches | Contractor-specified slump; not repeated on the ticket. |
| `requested_at` | ISO 8601 UTC timestamp | Contractor’s requested timing; the contract does not define it as arrival, batch, or start, so do not derive a hard scheduling rule from it. |

Opening record: `CO-2026-0042` v1, exactly as supplied in the first shared handoff example. It is the only order, it has not been scheduled or ticketed, and no ticket of any status exists.

**DeliveryTicket** — RedFork-owned batch/delivery record for one physical load and the handoff to the contractor and laboratory.

| Field | Type / unit | Consequence |
|---|---|---|
| `ticket_id` | string | RedFork-allocated business ID identifying the physical load/batch. |
| `ticket_version` | positive integer | Immutable, strictly increasing, never reused. Current = highest exported version. |
| `ticket_status` | `FINAL` \| `VOID` | `VOID` is terminal for that ticket ID; a replacement load needs a new `ticket_id`. |
| `order_id` | string | Exact order reference. |
| `order_version` | positive integer | Exact order version in force for that load; a ticket never silently follows a later order version. |
| `project_id` | string | Must match the referenced order version. |
| `mix_id` | string | Must match the referenced order version. |
| `batch_time` | ISO 8601 UTC timestamp | Actual batching/loading time; not a discharge timestamp and not necessarily the C94 start-of-mixing time. |
| `quantity` | decimal cubic yards | Actual load volume; unit is `yd3`. |
| `unit` | literal `yd3` | Fixed. |
| `slump_in` | decimal inches | Producer-recorded slump for the load; not the laboratory’s independent acceptance test. |
| `concrete_temp_f` | decimal degrees Fahrenheit | Producer-recorded concrete temperature; project limits/laboratory acceptance are outside RedFork. |
| `truck_id` | string | Actual truck carrying the load. |

All ticket fields are required; there are no nullable ticket fields. The fixed payload deliberately omits plant identity, batch weights, water/admixture quantities, discharge time, and the C94 discharge-time limit. Those must not be added to the wire.

**DispatchSchedule** — local operational record reserving a truck and planned batch time for an order version. It is not a peer record. Key attributes are the schedule ID, order ID/version, `truck_id`, `planned_batch_time`, and a Draft-chosen local status. A schedule may produce at most one exported ticket. Cancelling a schedule before ticket export is local only; after export, the ticket must be voided through the ticket handoff.

**Truck** — local fleet reference: `truck_id`, nominal capacity in `yd3`, and serviceability. At least one serviceable transit mixer must be capable of the ordered 10.0 `yd3` load. The future illustrative `TRK-17` is not opening evidence; do not seed a truck or ticket solely because that value appears in a later wire example.

**BatchPlant** — local reference for the plant name/location used on internal ticket rendering. It is not in the fixed wire. A real C94-style batch ticket normally identifies the plant; the reduced RedFork payload does not.

**TicketExport** — local audit record for each ticket version and recipient, holding recipient, sent time, and an exact payload snapshot. It is evidence of what RedFork sent, not proof of peer receipt; no acknowledgment wire is defined.

Relationships: one `order_id` has many received versions; one order version can have many tickets/loads; one ticket has many exported versions; one ticket version has up to two recipient send records (CrosstownBuilders and SoonerMaterialsLab); one schedule has zero or one exported ticket; one truck serves many schedules/tickets over time. No entity owns or mutates another member’s record.

4. **Tools**

No verified public API specification exists for this dispatch console, so the following are workflow capabilities, not vendor endpoints. Draft selects final names, signatures, defaults, and envelopes. All readbacks must retain the exact wire keys and values.

**Order intake and readback**

- **Import concrete order** — accepts the fixed order payload with no defaults and stores an unseen version. Effects: preserve the payload, set current to the highest received version, make the order available to scheduling. Refusals: missing/invalid key, invalid enum, wrong `unit`, non-positive `quantity`, unknown project/mix, exact duplicate (`order_id` + `order_version` + identical payload) as a native duplicate error with no write, and same ID/version with different payload as a version-conflict error with no write. It must not create a schedule or ticket.
- **List/get concrete orders** — lookup by `order_id`, optional `order_version`, `project_id`, `order_status`, and current-only. Returns every received version with exact values, a current marker, and local received time. No writes.

**Dispatch scheduling**

- **List trucks / reference data** — lookup of serviceable trucks, capacities, project, mix, permit metadata, pour location, plant, and the slump-tolerance table.
- **Schedule truck load** — inputs include the order ID/version, `truck_id`, planned batch time, and planned quantity. Effects: local truck/time reservation only. Refusals: order not found, not current, or not ACTIVE; unknown/unserviceable truck; capacity below planned quantity; planned time in the past; overlapping truck booking. It must not change the order or emit a peer record.
- **Update/cancel truck load** — local rescheduling/cancellation. Refuse after a ticket for that load has been exported; use the ticket void path instead.

**Ticket drafting and export**

- **Prepare delivery ticket** — creates an unsent v1 draft for one order version and physical load. Inputs include order ID/version, truck, actual batch time, quantity, slump, and temperature; project/mix are copied from the order, not accepted as independent assertions. Effects: local draft only. Refusals: order not current/ACTIVE; invalid values; truck capacity exceeded; remaining authorized quantity insufficient; invalid batch time.
- **Update delivery ticket draft** — edits an unsent draft without creating a peer version. Refuse if the draft has already been exported.
- **Discard delivery ticket draft** — removes an unsent draft without any wire. Refuse if already exported. A known-wrong draft is discarded, never sent.
- **Export delivery ticket** — commits the current draft as a FINAL version and sends the identical fixed payload to both recipients. Effects: records the version, currentness, and per-recipient send history. Refusals: no valid draft; order version no longer current or no longer ACTIVE; `batch_time` in the future relative to the environment clock; quantity exceeds remaining authorization or truck capacity; version is not the next legal version; same version already sent to that recipient. A retry to only the missing recipient of the same version is allowed; a repeat to an already-sent recipient is a native duplicate error with no write.

**Correction and void**

- **Prepare ticket correction** — creates a draft for the next version of the same `ticket_id`, status FINAL, for a correction of the same physical load. Permitted corrections are recorded attributes such as slump, temperature, quantity, truck transcription, or batch-time transcription. Refusals: ticket not found; current version already VOID; no exported FINAL version; open correction/void draft; attempt to change `order_id`, `order_version`, `project_id`, or `mix_id` in place. Identity/reference errors are wrong-object cases, not field corrections.
- **Prepare ticket void** — creates a draft for the next version of the same `ticket_id`, status VOID, carrying the same fixed keys and last known values. Refuse if already VOID or no exported FINAL version.
- **Export correction/void** — uses the same delivery-ticket export path to send the new version to both recipients. The prior version remains readable and is never deleted.

**Readback**

- **List/get delivery tickets** — lookup by `ticket_id`, optional `ticket_version`, `order_id`, `order_version`, `ticket_status`, `project_id`, and current-only. Returns every version, exact wire values, current marker, and per-recipient send history. Voided versions are not hidden.
- **List/get ticket drafts** — returns unsent drafts separately from exported versions; drafts do not affect currentness.
- **List reference data** — project, mix, permit metadata, pour location, plant, trucks, and the ASTM C94 slump-tolerance lookup.

5. **State & Rules**

**Opening and clock.** At `2026-06-15T13:00:00Z`, RedFork holds only `CO-2026-0042` v1; there is no schedule, ticket draft, exported ticket, or ticket export record. The first test-panel pour is scheduled for 2026-06-16. Local calendar work uses America/Chicago, so `2026-06-16T12:30:00Z` is 07:30 CDT. A FINAL ticket may not be exported before its `batch_time`; the opening instant cannot process the 2026-06-16 pour early, and no clock-skew tolerance may be invented.

**Order currentness.** Current means the highest `order_version` RedFork has actually received, not a version the contractor may hold but has not sent. All received versions are preserved. A later version is accepted even if versions are non-contiguous; an unseen older version may be retained as historical but never becomes current. An exact duplicate import is an error with no write. Same ID/version with different values is a version-reuse conflict and is refused. A later CANCELLED version blocks new ticket exports against that version, but it does not automatically void a FINAL ticket already issued; the dispatcher must determine whether the load was cancelled or already delivered. RedFork cannot assert peer state beyond received versions.

**Dispatch authorization.** A new ticket may reference only the current ACTIVE order version, and its `project_id` and `mix_id` must equal that order version’s values. The order is the authorization; a local schedule is not. `permit_id` is carried for traceability and is never validated or used as a gate. `pour_location` remains on the order and is not added to the ticket. A ticket exported against an earlier order version remains a historical record naming that exact version; it is not rewritten when a later order version arrives. At export time, a draft referencing a superseded order version must be revalidated against the current version; if the reference is stale, refuse and require the operator to discard/reprepare or confirm.

**Ticket issuance and time.** A draft is local and invisible to peers. Export commits a FINAL version. `batch_time` is the actual batching/loading time in UTC; it is not a discharge timestamp. The fixed wire cannot prove the C94 90-minute default from start of mixing to completion of discharge, nor does it carry the required ticket statement of that limit; the dispatcher must schedule conservatively, and no discharge-time field may be invented [ACPA C94-21 summary](https://www.concretepumpers.com/acpa-news/2022/06/21/change-astm-c94-21-time-limit). `slump_in` and `concrete_temp_f` are RedFork’s recorded load values, not the laboratory’s independent acceptance results; do not require them to match the lab’s tests. No hard temperature limit is fixed by the shared contract.

**Slump context, not acceptance.** ASTM C94/C94M is the governing ready-mixed concrete specification; the producer supplies concrete to the purchaser’s order, and the specification does not cover placement or curing [ASTM C94/C94M-26](https://store.astm.org/c0094_c0094m-26.html). NRMCA’s summary gives nominal-slump tolerances of ±½ in below 2 in, ±1 in for 2–4 in, and ±1½ in above 4 in [NRMCA CIP 41](https://www.concreteanswers.org/CIPs/CIP41.htm). If the order’s 4.0 in is nominal, the band is 3.0–5.0 in. The wire does not say whether 4.0 is nominal or a maximum, and RedFork is not the acceptance authority; use the table only for a dispatch/QC warning, not a hard export refusal. The lab and engineer own acceptance.

**Quantity consumption.** `quantity` is a decimal in `yd3`; do not round or convert. For a given order version, sum only current FINAL ticket versions; a correction replaces the prior version for counting, and a current VOID version consumes zero. A ticket draft or unsent version consumes nothing. If a later order version reduces the authorized quantity below what is already ticketed, preserve the later order version, block new tickets against it, and do not retroactively void existing tickets. If concrete was delivered under a ticket later voided for wrong data, a replacement ticket must be issued so the delivered load is represented.

**Corrections.** A correction of the same physical load is a new version of the same `ticket_id`, status FINAL, with a strictly higher version. Correcting a measured slump/temperature/quantity preserves `batch_time`; the load is not re-dated. A batch-time transcription error may be corrected only for the same load, with local audit detail. A ticket opened for the wrong order, wrong project, wrong mix, or a different physical load is a wrong business object: VOID the old ticket by a new version, preserve it for audit, and issue a new `ticket_id` for the correct load. Do not mutate identity fields in place. A VOID version is terminal; it cannot be corrected back to FINAL. A pending correction/void draft does not supersede the last exported version until it is exported and may be discarded.

**Wrong-object replacement.** If a known-wrong ticket was already sent, first export its VOID version to both recipients, then export the replacement ticket with a new ID. If it was never sent, discard the draft; no VOID wire is needed. Never leave a known-wrong FINAL ticket as the current record.

**Handoffs and recipients.** The same ticket payload goes to CrosstownBuilders and SoonerMaterialsLab. Each recipient has an independent send record. If one export fails, retry that recipient with the same version; do not create a new version merely to recover a delivery failure. A repeat to a recipient that already has that version is a duplicate error. A later version becomes current in RedFork’s records, but RedFork cannot assume a peer imported it; there is no acknowledgment wire. A correction or void after a peer has referenced an earlier version does not rewrite the peer’s reference; the peer sees the new version through its own import path. Local schedule changes never update peers.

**Readback and audit.** Readback returns every received order version and every exported ticket version, including superseded and VOID records, with exact wire values and a current marker. A current VOID ticket is the current record; do not fall back to the prior FINAL. Local row IDs may differ, but shared business IDs and versions are preserved. Recipient, sent time, draft status, schedule status, and local reasons stay outside the wire.

**Source, simulator, and unknown.**

| Class | Items |
|---|---|
| Sourced / industry-grounded | ASTM C94/C94M scope and slump tolerances; C94-21 90-minute discharge-time context; batch-ticket practice; cubic-yard sale of fresh concrete. |
| Simulator-local choices | Order-version acceptance/currentness; quantity-consumption rule; truck-capacity and overlap checks; draft/export clock; per-recipient send tracking; local schedule and audit records. |
| Unknown / not fixed | Tulsa’s exact adopted-code text; whether 4.0 in is nominal or maximum; peer receipt/acknowledgment behavior; full C94 batch-ticket fields omitted from the fixed wire. |

6. **Reference Data**

| Code | Value | Workflow use |
|---|---|---|
| `TUL-ARENA-2026` | Crosstown Arena Foundation, Tulsa, Oklahoma | Required `project_id` on every order and ticket. |
| `TUL-BP-2026-0451` | City of Tulsa foundation permit | Carried on the order for traceability; RedFork does not validate or gate on it. |
| `MD-17-2500` | 4000 psi foundation mix; 4000 psi at 28 days | Required `mix_id` on orders and tickets; RedFork does not evaluate strength. |
| `FOUNDATION-ZONE-B-TEST-PANEL` | Arena foundation test panel B | Order `pour_location` only; never added to the ticket wire. |
| `PLANT-TUL-01` | RedFork Ready Mix — Tulsa plant (simulator-local) | Local ticket rendering/audit; not a wire field. |

ASTM C94/C94M nominal-slump tolerance lookup, for dispatch/QC context only [NRMCA CIP 41](https://www.concreteanswers.org/CIPs/CIP41.htm):

| Specified slump | Tolerance |
|---|---|
| Nominal below 2 in | ±½ in |
| Nominal 2–4 in | ±1 in |
| Nominal above 4 in | ±1½ in |
| Maximum below 3 in | +0 to +1½ in |
| Maximum above 3 in | +0 to +2½ in |

Representative local fleet: seed at least two serviceable transit mixers rated for the 10.0 `yd3` load, for example `TRK-11` and `TRK-14`, plus a spare if desired. Fleet capacity and serviceability are local master data, not shared wire values. The illustrative future `TRK-17` in the shared ticket example is not an opening fixture; Draft may use it only if it creates a feasible local truck record in the ordinary workflow.

The shared reference `ASTM-C39` and the 4000 psi acceptance threshold belong to SoonerMaterialsLab and ArkansasRiverEngineering; RedFork neither applies nor imports them.

7. **Response Examples**

No verified public response specification exists for RedForkReadyMix’s internal dispatch console. The authoritative wire shapes are the fixed shared handoff payloads: the opening order is `CO-2026-0042` v1 exactly as supplied, and no delivery ticket exists at opening. Do not copy, extend, or replace those payloads with invented envelopes. Operation-specific differences are limited to: an exported correction or void uses the same ticket keys with a higher `ticket_version` and `ticket_status` `FINAL` or `VOID`; the contractor and laboratory receive the identical ticket payload; and local readback may add current/version-history, per-recipient send status, and pagination metadata outside the wire. Local record/list/error JSON is left to Draft.