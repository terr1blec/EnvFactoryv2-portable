## 1. Direction

**DomainDesk** — the read-only public-registry lookup desk that supplies the `domain-delegation` evidence kind for Blue Heron Web Studio's Copper Kettle Coffee cutover, and confirms the serving network named by the pinned Juniper Hosting documentation in public network-registry records. It fills the gap left by every existing member of this ecosystem: nobody else reads the authoritative public registry (RDAP), so no member can prove the delegation actually changed, or that the network in the guide is really registered to the host.

## 2. Overview

The operator is the studio's technical coordinator. Two connected workflows run through one desk: (a) a **domain delegation read chain** — record a pre-change read of `copperkettlecoffee.com` from the authoritative RDAP service, issue one domain check reference, then record the post-change read on the same reference and state whether the public delegation now matches the nameserver pair named by the pinned documentation version; and (b) a **network registry confirmation** — read the RDAP network object covering the documentation's serving network `198.51.100.0/24` and record the registered organization and address, which the domain check reference binds to the documentation version.

Verified basis: the Registration Data Access Protocol as specified in **RFC 7480** (HTTP usage), **RFC 9082** (query format), **RFC 9083** (JSON responses, which obsoletes RFC 7483), **RFC 9224** (finding the authoritative server via the IANA RDAP bootstrap registry), the **ICANN gTLD RDAP Profile** (v1.0, 26 August 2019) for the `.com` domain object shape, **RFC 5731** (EPP domain mapping and the closed EPP status-code set), and **RFC 8056** (EPP↔RDAP status mapping). Legacy port-43 WHOIS (**RFC 3912**) is not modelled: it has no standardised response format, so no field contract could be verified for it.

Scope and exclusions: DomainDesk *performs and records* reads; it never writes to a registrar or registry, never changes the delegation, never sends DNS queries to the client's nameservers, never checks propagation, and never issues acceptance. It holds no rendered pages, no form submissions and no client decision. All RDAP-derived values are observations stamped with the observer's instant, kept readable forever.

Two fixture caveats to carry into the build, stated once:

- **`198.51.100.0/24` is RFC 5737 documentation space (TEST-NET-2).** In the real registry it is reserved, not registered to a hosting company. The shared facts make it Juniper Hosting's serving network, so the network record is a **simulator-local fixture**, not a verifiable vendor fact. It must be modelled with real RDAP `ip network` field names but not presented as a real ARIN record.
- Registrar identity, registrar IANA ID, registry handles and the old host's nameserver names are not fixed by the brief; they are scenario choices for Draft (illustrative values appear below, marked).

## 3. Entities

**Case reference (mirror of CutoverDesk)** — the handover key DomainDesk files every read against. Fields: `case_reference` (opaque, issued by CutoverDesk), `hostname` (registrable FQDN, compared lowercase), `source_host`, `target_host`, `recorded_at` (UTC). DomainDesk owns only its mirror; it does not mint the case reference. Every registry read, network read and check reference points at this record. A read naming a hostname that differs from the case's recorded hostname is refused (mistaken-identity input).

**Documentation pin (mirror of PlatformDocs)** — the version a plan rests on, as read from PlatformDocs: `doc_version_reference`, `version_number`, `source_url` (`docs.juniperhost.net/migrate`), `published_at`, `state` (current | withdrawn | superseded), `target_nameserver_pair` (two lowercase FQDNs), `serving_network` (CIDR), `ttl_seconds`, `save_ahead_requirement`. DomainDesk stores this read-only and compares against it; it never edits it. Opening fixture: version 4, published 2026-06-30, current; version 3 withdrawn.

**Domain registry read** — one observation of the RDAP domain object for the case hostname. Fields, mapped from RFC 9083 §5.3 / ICANN profile:

| local field | RDAP source | type / notes |
|---|---|---|
| `read_reference` | — | local opaque id |
| `case_reference`, `hostname` | — | the case the read was filed against |
| `rdap_source_url` | `links[rel=self].href` | e.g. `https://rdap.verisign.com/com/v1/domain/copperkettlecoffee.com` |
| `checked_as_of` | — | UTC instant the response was received; **not** an RDAP field |
| `read_outcome` | HTTP status | `found` \| `not_found` \| `error` |
| `registry_handle` | `handle` | registry-assigned, e.g. `2138514_DOMAIN_COM-VRSN` |
| `ldh_name` | `ldhName` | returned uppercase by gTLD registries; store as returned, compare lowercase |
| `registrar_name`, `registrar_iana_id` | `entities[role=registrar].vcardArray fn`, `publicIds[type="IANA Registrar ID"].identifier` | registrar is an `entity` with role `registrar`, not a top-level field |
| `created_at` | `events[eventAction=registration].eventDate` | UTC instant |
| `expires_at` | `events[eventAction=expiration].eventDate` | UTC instant |
| `last_changed_at` | `events[eventAction="last changed"].eventDate` | UTC instant |
| `registry_database_updated_at` | `events[eventAction="last update of RDAP database"].eventDate` | UTC instant; registry-side, distinct from `checked_as_of` |
| `status_codes` | `status[]` | closed RDAP/EPP vocabulary (see Reference Data) |
| `delegation_nameservers` | `nameservers[].ldhName` | set of lowercase FQDNs, order not significant |
| `delegation_signed` | `secureDNS.delegationSigned` | boolean, may be absent |
| `rdap_conformance` | `rdapConformance[]` | e.g. `["rdap_level_0","icann_rdap_00","icann_rdap_response_profile_0"]` |

**Network registry read** — one observation of the RDAP `ip network` object covering the documented serving network. Fields from RFC 9083 §5.4: `network_read_reference` (local), `cidr_queried`, `handle`, `start_address`, `end_address`, `ip_version` (`v4`/`v6`), `name` (network name), `type` (allocation/assignment value), `parent_handle`, `country`, `registered_organization` (registrant entity `fn`), `registered_address` (registrant `vcardArray` `adr` component/`label`), `registration_event_at`, `last_changed_at`, `status_codes`, `checked_as_of`, `rdap_source_url`. Consequential rule: RDAP is queried **by address**, not by CIDR block (RFC 9082 `/ip/{ip}`), so a CIDR confirmation means the returned `startAddress`/`endAddress` span exactly the documented CIDR; a returned block that does not span it is a mismatch and the read is unusable for that CIDR.

**Domain check reference** — the citable object DomainDesk issues, holding both reads side by side: `check_reference`, `case_reference`, `hostname`, `documentation_version_reference`, `documented_nameserver_pair`, `documented_network`, `network_read_reference`, `pre_change_read_reference`, `post_change_read_reference` (nullable until read), `completeness` (`awaiting_post_change_read` | `complete`), `delegation_verdict` (`pending` | `match` | `mismatch`), `post_change_checked_as_of` (nullable; the instant RenderCheck/AcceptanceDesk cite as "the domain check instant"), `issued_at`, `superseded_by` (nullable). The reference is issued *before* the change and becomes `complete` only when a live post-change read exists on it.

## 4. Tools

Each capability below wraps a verified RDAP operation (RFC 9082 query path + RFC 9083 response); local names/signatures are Draft's.

- **Mirror the case handover** — record `case_reference`, `hostname`, `source_host`, `target_host`. Idempotent per case reference; refuses a second case for the same hostname while one is open, and refuses a read for a hostname not equal (lowercased) to the mirrored one. Wraps no registry call.
- **Mirror the documentation pin** — record the PlatformDocs version read (fields in Entities). Refuses to pin a version whose state is `withdrawn` or `superseded`; superseding a pin is a new pin record, earlier pins stay readable.
- **Record a pre-change domain registry read** — performs `GET {rdap base}/domain/{hostname}` with `Accept: application/rdap+json` (RFC 7480), the base resolved from the IANA bootstrap for the TLD (RFC 9224; for `.com` the authoritative service is Verisign's `https://rdap.verisign.com/com/v1/`). Records the mapped fields plus `checked_as_of`. A 404 with an RDAP error body records `read_outcome=not_found` (RFC 9083 error body) rather than failing silently; a non-RDAP failure (429 rate limit, 5xx) records `error` and produces no usable read.
- **Record a network registry read** — performs `GET {rdap base}/ip/{address}` for an address inside the pinned `serving_network`, and records the returned block. Refuses when the returned block does not span the pinned CIDR, and refuses when the registrant organization does not match the pinned documentation's named host (that refusal is the "version names a different network" signal).
- **Issue the domain check reference** — preconditions: mirrored case, a current pinned documentation version, a network read matching that pin, and a live pre-change read for the same hostname. Returns `check_reference` carrying the documented pair and network, the two read references (post-change empty), `completeness=awaiting_post_change_read`. Refuses if the pin is withdrawn/superseded at issue time, if the network read belongs to a different CIDR, or if the pre-change read is void.
- **Record the post-change delegation read** — performs a fresh domain registry read and attaches it to an existing `check_reference`; sets `post_change_checked_as_of`, `completeness=complete`, and computes `delegation_verdict` by comparing the documented pair with the read's nameserver set as **lowercase FQDN set equality** (order-insensitive; gTLD registries return uppercase `ldhName`, so normalisation is mandatory). A mismatch is recorded, not rejected — the reference must be able to say the old nameservers are still published. Refuses a read for a different hostname, a void check, or a superseded check.
- **Read back the check** — returns the reference with both reads side by side, the verdict, both `checked_as_of` instants and completeness; this is what the editor and the acceptance desk consume.
- **List reads / checks for a case** — discovery of earlier and void reads for the same hostname, so a second cutover window can reuse nothing accidentally.
- **Void a read** — correction path for a mis-keyed read (wrong hostname, wrong instant, or a read taken against the old host's page rather than the registry). The voided read stays readable, is excluded from completeness and from the verdict, and must be replaced by a fresh read. Observed RDAP values are never edited in place: a correction is a new observation, because the registry record itself is immutable from this desk's point of view.
- **Re-issue the check reference** — when the pin is withdrawn/superseded or the network changes, a new check reference is issued against the newer version; the earlier one becomes `superseded_by` the new one and is no longer citable, and its network read is unusable for the case (still readable).

Not modelled: RDAP search (`/domains?name=`, RFC 7482), entity and nameserver lookups, autnum objects, bootstrap-file mirroring, WHOIS.

## 5. State & Rules

- **Read-only, always.** No tool writes to a registrar, registry, DNS zone or the client's systems. Every observation is a local record with its own reference and `checked_as_of`; the registry's own `last changed` and `last update of RDAP database` events are *reported*, never substituted for the observer's instant. *(Source: RFC 7480/9082/9083 — RDAP is a read protocol; RFC 9224 — server discovery.)*
- **Ordering that DomainDesk owns.** A pre-change read must be recorded before the change and never overwritten; a post-change read is a separate, later record on the same check reference. DomainDesk records the instants; it does **not** adjudicate the cutover-window or save-ahead ordering — AcceptanceDesk does that from the exposed instants.
- **Completeness ≠ acceptance.** A check reference is complete with both reads present, even when `delegation_verdict=mismatch`. The mismatch is the evidence the acceptance desk refuses on.
- **Documented-pair comparison.** Set equality on lowercase FQDNs; duplicates collapse; extra or missing nameservers, or the same names in different case/order, are respectively a mismatch or a match. *(Source: RFC 9083 `nameservers[].ldhName` is an ldhName string with no defined ordering; real gTLD responses return it uppercase.)*
- **Re-pin rule (from the brief).** If PlatformDocs withdraws or supersedes the pinned version before the change is saved, the plan must be re-pinned and the check re-issued; a version naming a different network makes the earlier network read unusable and requires a fresh one. The earlier check and read stay readable and are marked superseded/unusable, never deleted.
- **Status-code consequences worth surfacing on the pre-change read** *(source: RFC 5731 §3.2.3, RFC 8056 mapping)*: `client update prohibited` / `server update prohibited` mean the registrar will refuse the nameserver save, so a pre-change read carrying either is a finding the coordinator must resolve before the window; `client hold` / `server hold` mean the name is not published in the zone, which is the expected cause when a later render resolves to the old host; `pending delete` / `redemption period` mean the domain is on a deletion path and no cutover should proceed; `active` is the RDAP rendering of EPP `ok` and normally appears only when no other status is set. Opening fixture guidance: do **not** set `client update prohibited` on `copperkettlecoffee.com`, or the primary workflow's save is blocked; `client delete prohibited` + `client transfer prohibited` are realistic and harmless.
- **Not-found / error path.** A 404 (RDAP error body) or a 429/5xx is an observation of failure, recorded with `read_outcome`, not a silent empty. A case whose pre-change read is `not_found` cannot get a check reference.
- **Time.** All instants UTC ISO-8601 with `Z`. Registry event dates are UTC. The cutover window is stated in America/Los_Angeles (PDT, UTC−7) in the case mirror only; DomainDesk records no window logic. Opening instant is `2026-07-20T16:00:00Z`.
- **Identity of the check.** One check reference per case per documentation version. A second cutover window produces a new post-change read (via void + fresh read) or a new check reference; an earlier post-change read that is void no longer counts toward completeness.
- **Unknowns left to Draft.** Whether DomainDesk refuses a post-change read taken before the case's change instant (CutoverDesk hands over only case + hostname, so DomainDesk has no change instant to compare against); the exact local error codes for refusals; whether the network read's registrant address is stored as the vCard `label` string or as parsed `adr` components.

## 6. Reference Data

**RDAP/EPP status codes** (closed catalogue, RFC 5731 §3.2.3 as mapped by RFC 8056; RDAP renders them lowercase with spaces — representative entries, full set of 17 required): `active` (EPP `ok`), `client delete prohibited`, `client transfer prohibited`, `client update prohibited`, `client hold`, `server delete prohibited`, `server transfer prohibited`, `server update prohibited`, `server hold`, `pending create`, `pending delete`, `pending renew`, `pending transfer`, `pending update`, `redemption period` *(registry-only status, not an EPP client status)*, `inactive`, `ok`→`active`. Needed by every domain read and by the pre-change finding rules.

**RDAP event actions** (RFC 7483 §10.2.4 base registry, carried into RFC 9083; ICANN gTLD profile additionally requires the database-update event): `registration`, `reregistration`, `last changed`, `expiration`, `deletion`, `reinstantiation`, `transfer`, `locked`, `unlocked`, plus `last update of RDAP database` as seen in gTLD responses. Needed to map `created_at` / `expires_at` / `last_changed_at` / `registry_database_updated_at`.

**RDAP object class names** (RFC 9083 §5): `domain`, `nameserver`, `entity`, `ip network`, `autnum`. Only `domain`, `nameserver`, `entity` and `ip network` are used.

**IP network type values**: RFC base registry uses `ALLOCATION` / `ASSIGNMENT`; RIR responses (ARIN) use `DIRECT ALLOCATION`, `DIRECT ASSIGNMENT`, `REALLOCATION`, `REASSIGNMENT`. Store the returned string verbatim; do not normalise. *(Lower confidence on the exact ARIN value list — mark as returned-value passthrough rather than a closed local catalogue.)*

**RDAP bootstrap sources** (RFC 9224, IANA): `https://data.iana.org/rdap/dns.json`, `ipv4.json`, `ipv6.json`; the `.com`/`.net` authoritative service is Verisign's `https://rdap.verisign.com/com/v1/`.

**Prerequisite fixture data (scenario choices, not source facts):** case `copperkettlecoffee.com` with registrar "Example Registrar, Inc." (IANA ID 376) *(illustrative)*; old-host nameservers `ns1.oldhost.example`, `ns2.oldhost.example` *(illustrative)*; documented target pair and `198.51.100.0/24` from PlatformDocs v4; network registrant "Juniper Hosting LLC" with a Bellingham, WA address *(simulator-local, see §2 caveat)*.

## 7. Response Examples

Verified source shapes (RDAP, not DomainDesk's own JSON — local record/list/pagination/error envelopes are Draft's). Values shown are illustrative for this case; field names, nesting and types are the documented contract.

**Domain object — `GET https://rdap.verisign.com/com/v1/domain/copperkettlecoffee.com`, `Accept: application/rdap+json`, 200** (RFC 9083 §5.3, ICANN gTLD RDAP Profile):

```json
{
  "rdapConformance": ["rdap_level_0", "icann_rdap_00", "icann_rdap_response_profile_0"],
  "objectClassName": "domain",
  "handle": "2138514_DOMAIN_COM-VRSN",
  "ldhName": "COPPERKETTLECOFFEE.COM",
  "unicodeName": "copperkettlecoffee.com",
  "status": ["client delete prohibited", "client transfer prohibited"],
  "events": [
    {"eventAction": "registration", "eventDate": "2019-03-14T00:00:00Z"},
    {"eventAction": "expiration", "eventDate": "2027-03-14T00:00:00Z"},
    {"eventAction": "last changed", "eventDate": "2025-02-11T18:22:07Z"},
    {"eventAction": "last update of RDAP database", "eventDate": "2026-07-20T15:58:41Z"}
  ],
  "nameservers": [
    {"objectClassName": "nameserver", "ldhName": "NS1.OLDHOST.EXAMPLE"},
    {"objectClassName": "nameserver", "ldhName": "NS2.OLDHOST.EXAMPLE"}
  ],
  "secureDNS": {"delegationSigned": false},
  "entities": [
    {
      "objectClassName": "entity",
      "handle": "376",
      "roles": ["registrar"],
      "vcardArray": ["vcard", [
        ["version", {}, "text", "4.0"],
        ["fn", {}, "text", "Example Registrar, Inc."]
      ]],
      "publicIds": [{"type": "IANA Registrar ID", "identifier": "376"}]
    }
  ],
  "notices": [
    {"title": "Terms of Use", "description": ["Service subject to Terms of Use."],
     "links": [{"value": "https://rdap.verisign.com/com/v1/domain/COPPERKETTLECOFFEE.COM",
                "rel": "alternate", "href": "https://www.verisign.com/terms", "type": "text/html"}]}
  ],
  "links": [
    {"value": "https://rdap.verisign.com/com/v1/domain/COPPERKETTLECOFFEE.COM",
     "rel": "self",
     "href": "https://rdap.verisign.com/com/v1/domain/COPPERKETTLECOFFEE.COM",
     "type": "application/rdap+json"}
  ]
}
```

Consequential details: `nameservers` may be absent or empty for a non-delegated domain; `status` is an array that may be empty; `secureDNS` is optional; the registrar is an `entity` with `roles: ["registrar"]`, never a top-level field. The post-change read differs only in `nameservers[].ldhName`, `last changed` and `last update of RDAP database` — a mismatch verdict therefore compares only the nameserver set.

**IP network object — `GET {rdap base}/ip/198.51.100.10`, 200** (RFC 9083 §5.4; ARIN-style values):

```json
{
  "rdapConformance": ["rdap_level_0", "nro_rdap_profile_0"],
  "objectClassName": "ip network",
  "handle": "NET-198-51-100-0-1",
  "startAddress": "198.51.100.0",
  "endAddress": "198.51.100.255",
  "ipVersion": "v4",
  "name": "JUNIPER-HOSTING",
  "type": "DIRECT ALLOCATION",
  "country": "US",
  "parentHandle": "NET-198-51-100-0-0",
  "status": ["active"],
  "events": [
    {"eventAction": "registration", "eventDate": "2024-01-09T00:00:00Z"},
    {"eventAction": "last changed", "eventDate": "2024-01-09T00:00:00Z"}
  ],
  "entities": [
    {
      "objectClassName": "entity",
      "handle": "JH-123",
      "roles": ["registrant"],
      "vcardArray": ["vcard", [
        ["version", {}, "text", "4.0"],
        ["fn", {}, "text", "Juniper Hosting LLC"],
        ["adr", {"label": "1200 Cornwall Ave\nSuite 200\nBellingham, WA 98225\nUnited States"},
                 "text", ["", "", "1200 Cornwall Ave", "Bellingham", "WA", "98225", "US"]]
      ]]
    }
  ]
}
```

`startAddress`/`endAddress` are the span check for the documented CIDR; `name` is the network name (not the organization); the registered organization and address live in the registrant entity's vCard.

**Error — domain not found, 404** (RFC 9083 error response body):

```json
{"errorCode": 404, "title": "Not Found", "description": ["The requested domain could not be found."]}
```

Unverified/limited: the exact ICANN-profile `rdapConformance` token spellings and the full ARIN `type` value list are reported from observed responses rather than an OpenAPI schema I could open in this run; treat them as passthrough strings, not closed local enums. No OpenAPI/Swagger document exists for RDAP; RFC 9083 plus the ICANN profile are the contract. DomainDesk's own record, check and error JSON shapes are Draft's to design.