## 1. Direction

**AssetBox** — a digital-media forensics engineer's virtual evidence workspace for campaign `CMP-2026-Q3-LUMEN`: a real in-memory file tree under `/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/` with POSIX-style file tools, a closed deterministic `run_forensic_command` pipeline executor over actual file contents, and clearance-backed DMCA evidence-bundle staging that produces a citable bundle reference and checksum without deciding containment, infringement, or payout.

## 2. Overview

Scope note: there is no vendor API for this member. AssetBox is a staff-side workspace whose behavior is modeled on well-documented local utilities (POSIX.1-2017 / GNU Coreutils, GNU grep, GNU diff, JSON Lines, SHA-256 per FIPS 180-4), so every "source contract" below is a documented *utility semantic* rather than a product endpoint; all record shapes, path layout, reference formats and refusal codes are simulation adaptations (labeled as such). No network access was available in this run, so citations name the documentation relied on rather than linking.

The operator is one signed-in forensics engineer. Two connected workflows:

1. **Evidence confirmation** — list the workspace root, `grep_files` the campaign master digest and account/domain literals across captures, and `run_forensic_command` pipelines (`grep … | wc -l`, `grep … | sort | uniq -c`, `jsonl_summary --group-by account_id --sum impressions`) to prove that `IMP-ACC-901` / `IMP-ACC-902` reposted cuts matching `ASSET-VID-0304`'s digest prefix `9f86d081884c` and that `190,000` flagged impressions route to `lumen-claim-drop.example`.
2. **Clearance-backed packaging** — after TrustGate issues a time-bounded enforcement clearance, `stage_evidence_bundle` re-verifies the cited account IDs, domain and asset digest against the actual included files and emits an immutable bundle with per-file digests and one bundle checksum for RightsVault and PulseStudio to cite; a narrowed-scope restage supersedes the earlier bundle while keeping it readable.

Exclusions: AssetBox does not quarantine accounts or flag/clear domains (TrustGate), does not file, amend or withdraw takedowns or decide license scope (RightsVault), does not publish or moderate social content or compile digests (PulseStudio), and does not compute royalty, CPM, CTR/CVR or statements (ReachCalc). It reads peer references only as operator-supplied strings and cites them; it never validates them against peer state.

## 3. Entities

Six records. ID allocation formats, indexes and storage layout are left to Draft.

**WorkspaceFile** — one node of the virtual tree (file or directory). Fields: `path` (canonical absolute path under the workspace root, `/`-separated, case-sensitive), `kind` (`file` | `directory`), `size_bytes`, `sha256` (lowercase hex of file bytes, RFC 4648 §8 base16 / FIPS 180-4 — non-directory only), `line_count` (text files), `text` (`true` when bytes decode as UTF-8), `created_at`, `modified_at`, `version` (monotonic per path, starts 1), `prior_sha256` (digest of the content the current version replaced; `null` for v1), `protected` (derived from the path zone, see State & Rules), `campaign_id` (derived from path when under `/campaigns/<date>/<CAMPAIGN>/`). Owning member: AssetBox. Raw capture, manifest and master files are write-protected and therefore immutable in practice; drafts, notes and bundles are mutable or append-only by zone.

**CaptureLine** — one JSON object per line (JSON Lines format, jsonlines.org; JSON per RFC 8259) in a `captures/*.jsonl` file; the unit that `grep_files`, pipelines and `jsonl_summary` operate on and that bundle staging validates against. Fields used by the workflows: `capture_id`, `campaign_id`, `captured_at` (UTC ISO-8601 instant, `Z`), `platform` (`instagram` | `tiktok` | `youtube` | `x`), `account_id` (brand handle or impersonator ID such as `IMP-ACC-901`), `handle`, `post_id`, `asset_id`, `asset_hash_prefix`, `impressions` (whole count, integer), `referral_domain` (nullable), `disposition` (`verified` | `flagged_impersonator` | `flagged_bot`), `permalink`. Impression records sum to the opening telemetry: 840,000 total, of which 190,000 `flagged_*` and 650,000 `verified`; the 190,000 must be attributable across `IMP-ACC-901`, `IMP-ACC-902` and `lumen-claim-drop.example` (see Reference Data for representative split).

**OrderCaptureLine** — the same JSONL convention for `captures/referral-orders-*.jsonl`; fields `order_id`, `campaign_id`, `ordered_at`, `attribution_handle`, `account_id` (nullable; impersonator ID when the referral came from a lookalike post), `referral_domain` (nullable), `amount_cents` (integer USD minor units — simulator convention chosen to keep money exact; `4200000` = `$42,000.00`), `order_status` (`captured` | `reversed`), `reversal_reason` (nullable). Opening totals: `42,000.00` gross, `6,400.00` reversed scam-referral, `35,600.00` verified net. AssetBox recounts these only as evidence; it never derives royalty or CPM.

**AssetManifestEntry** — one line of `manifest/asset-manifest.jsonl`: `asset_id`, `campaign_id`, `title`, `media_type`, `master_sha256` (full lowercase hex digest), `duration_ms`, `watermark_id`, `registered_work_ref` (`IP-REG-2026-019` for the hero film), `license_ref` (`LIC-2026-044`), `official_handles` (`["@harborlight_hq","@lumen_audio"]`), `created_at`. This is the authoritative local record of the `9f86d081884c` prefix that reposted cuts are matched to; cross-member meaning of `registered_work_ref` / `license_ref` belongs to RightsVault.

**WatermarkHashLogEntry** — `logs/watermark-hash-log.jsonl`: `log_id`, `checked_at`, `asset_id`, `source_account_id`, `source_post_id`, `observed_sha256_prefix` (hex, 12 chars in fixtures), `expected_sha256_prefix`, `watermark_id`, `watermark_seen` (boolean), `match` (`prefix_match` | `mismatch`), `capture_id`. This is where the `9f86d081884c` match on lookalike reposts is recorded; the pairing of hash match with the same `source_account_id` and `capture_id` is what an operator carries into TrustGate.

**ForensicCommandRun** — audit record for each `run_forensic_command` execution: `run_id`, `command_line` (as submitted), `pipeline` (ordered stage descriptors with command and argv), `files_read` (paths in first-stage/argv order), `stdout`, `stdout_lines_total`, `truncated`, `exit_status`, `executed_at`. Runs are read-only, so a `run_id` is citable evidence of exactly which query produced a number such as `190,000`.

**EvidenceBundle** — the packaged artifact: `bundle_ref` (e.g. `BND-CMP-2026-Q3-LUMEN-v1`), `campaign_id`, `version`, `supersedes_bundle_ref` / `superseded_by_bundle_ref` (`null` at first), `status` (`staged` | `superseded`), `clearance_ref` (TrustGate enforcement clearance reference, operator-supplied string), `clearance_expires_at` (operator-supplied assertion), `quarantine_refs` and `flag_refs` (TrustGate references as supplied), `asset_id`, `asset_master_sha256_prefix`, `account_ids`, `domain`, `included_files` (each with `source_path`, `bundle_path`, `sha256`, `size_bytes`), `verification` (per-citation match counts actually observed, see State & Rules), `bundle_sha256` (checksum over the canonical manifest), `staged_at`, `bundle_dir` (e.g. `/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/bundles/BND-CMP-2026-Q3-LUMEN-v1/`).

## 4. Tools

Fourteen operations. Names, argument objects, defaults and response envelopes are left to Draft; only capability-specific inputs, effects and refusals are stated.

**Discovery / reading**
- **list_directory** — one level or bounded depth (`depth` default 1, max 4) of a directory: entries with `kind`, `size_bytes`, `modified_at`, `protected`. Refuses non-directory or nonexistent paths (`NOT_A_DIRECTORY`, `PATH_NOT_FOUND`).
- **find_files** — bounded name-glob walk (`under`, `name_glob` with `*`/`?`/`**`, `min_size_bytes`, `max_size_bytes`, `modified_since`, `modified_before`, `limit`) returning `path`, `size_bytes`, `modified_at`. Name matching only; content matching is grep's job.
- **grep_files** — line-oriented content search across one path, an explicit file list, or a directory subtree: literal (`fixed_strings`) or regex, `ignore_case`, optional `context_lines`, `limit`; returns `path`, `line_number`, `text`, plus `matches_total` vs `matches_returned`. Regex dialect is specified once: Python `re` semantics, so `9f86d081884c` and `lumen-claim-drop\.example` are both predictable.
- **read_file** — 1-based inclusive `start_line`/`end_line` window (`whole file` when omitted), capped (recommend 2,000 lines / 256 KiB per call) with explicit `truncated` and `total_lines`; returns `path`, `sha256`, `version`, and numbered lines so downstream citations are exact.
- **stat_file** — metadata and digest without body: `size_bytes`, `sha256`, `line_count`, `version`, `modified_at`, `protected`, `text`.
- **diff_files** — unified-diff comparison of two files (GNU Diffutils manual: `---`/`+++` headers, `@@ -a,b +c,d @@` hunks, `context_lines` default 3), returning `identical`, hunk list, `lines_added`, `lines_removed`. Used to compare two scrape captures or a draft against a saved copy.
- **run_forensic_command** — a genuine closed parser/executor, not a shell: grammar is `stage ('|' stage)*` where a stage is a command word plus argv words; single/double quoting allows spaces; a first stage may take one or more file paths relative to the workspace root (or absolute inside it), later stages read stdin only. Supported commands and flags: `grep` (`-i -n -c -F -v`), `wc` (`-l -w -c`), `head` (`-n N`), `tail` (`-n N`), `sort` (`-n -r -u`), `uniq` (`-c`, adjacent-duplicate semantics per POSIX/GNU), and `jsonl_summary` (local command: `--field`, `--group-by`, `--sum`, `--count`, `--distinct`, `--min`, `--max`). Effects: read-only, side-effect free, deterministic; every run is registered as a ForensicCommandRun. Refusals: `UNSUPPORTED_COMMAND`, `UNSUPPORTED_FLAG`, `SHELL_META_NOT_SUPPORTED` (any of `>`, `>>`, `<`, `;`, `&&`, `||`, `$`, backticks, `*` unquoted in argv positions where a path is expected), `PATH_NOT_FOUND`, `NOT_A_FILE`, `EMPTY_INPUT`. `exit_status` follows GNU grep's documented convention for a trailing/sole `grep` (0 = lines selected, 1 = none selected, 2 = error), and a documented local convention (0 success / 2 refusal) for the rest — Draft fixes the table once.
- **list_forensic_runs** — read prior runs (`since`, `command_contains`, `limit`) so the engineer can re-cite or re-check a number without rerunning it.

**Writing (writable zones only)**
- **write_file** — create a file with exact `content` (`create_parents` default true). If the path already exists, the current content's `expected_sha256` is required, otherwise refine with `DEST_EXISTS_PRECONDITION`; on success `version` increments and `prior_sha256` records the replaced digest. Refuses protected zones (`PATH_PROTECTED_READONLY`).
- **edit_file** — exact literal replacement: `old_text`, `new_text`, `occurrence` (`first` default | `all`), and mandatory `expected_sha256` of the current content. Refuses `TEXT_NOT_FOUND` when zero matches, `AMBIGUOUS_MATCH` when more than one match and `occurrence` is `first` with no disambiguating `old_text`, and `HASH_MISMATCH` when the file changed since the engineer read it (this is the optimistic-concurrency guard for evidence work).
- **copy_file** — byte-exact copy (`source_path`, `dest_path`, `create_parents`, `overwrite` default false); source may be protected, destination may not. Preserves `sha256` so a bundle copy is verifiably the same evidence.

**Packaging**
- **stage_evidence_bundle** — inputs: `campaign_id`, `asset_id`, `asset_master_sha256_prefix`, `account_ids`, `domain`, `include_paths` (capture/log/manifest files to package), `clearance_ref`, `clearance_expires_at`, `quarantine_refs`, `flag_refs`, optional `supersedes_bundle_ref`, `note`. Effects: server-side re-verification, then a new immutable bundle directory with `bundle-manifest.json` plus byte-copies of every included file, one `bundle_sha256`, and a citable `bundle_ref`; when `supersedes_bundle_ref` is given the prior bundle becomes `status: superseded` with `superseded_by_bundle_ref` set and stays fully readable. Refusals are enumerated in State & Rules. It never touches quarantine, flag, filing or royalty state and rejects any argument implying such a decision.
- **get_evidence_bundle** — read one bundle by `bundle_ref` (current or superseded): manifest, `bundle_sha256`, `verification` counts, `status`, and the included-file list with digests.
- **list_evidence_bundles** — `campaign_id`, `status`, `limit`; returns `bundle_ref`, `version`, `status`, `supersedes_bundle_ref`, `bundle_sha256`, `staged_at` so downstream operators can pick the current bundle.

## 5. State & Rules

**Path model.** Workspace root is fixed at `/campaigns/2026-07-20/CMP-2026-Q3-LUMEN`. Paths are absolute inside the root or relative (resolved against the root); `.` and `..` are normalized and any resolution above the root is refused (`PATH_OUTSIDE_ROOT`); trailing slashes are ignored; comparison is case-sensitive; symlinks are unsupported. Newlines in file content are `\n`; "line" means a `\n`-terminated record, and a trailing fragment without `\n` still counts as a line (GNU `wc -l` and `grep` conventions).

**Evidence zones.** `/assets/`, `/manifest/`, `/captures/`, `/logs/` are protected: `write_file`, `edit_file` and `copy_file` destinations there are refused with `PATH_PROTECTED_READONLY`. `/drafts/`, `/notes/` and `/bundles/` are writable (bundles are written only by `stage_evidence_bundle`). Corrections to evidence are never made in place: the engineer writes a new draft/note or stages a new bundle, preserving the original digest — this is the local expression of chain-of-custody practice (NIST SP 800-86) and is a simulator design choice, not a vendor rule.

**Determinism and truthfulness of readings.** `run_forensic_command` has no shell, no environment, no clock, no network and no file mutation, so identical workspace content plus identical `command_line` yields identical stdout and `exit_status`. Every read/report surfaces `truncated` and the untruncated total (`matches_total`, `stdout_lines_total`, `total_lines`) so an operator cannot conclude "no more matches" from a capped response. `uniq` collapses only adjacent duplicates (POSIX/GNU), so counting distinct accounts requires `sort | uniq -c` — a factual constraint the fixtures make visible.

**Bundle staging preconditions (all enforced server-side; refusal codes are local).**
1. `clearance_ref` is required and must be non-empty (`NO_CLEARANCE_REF`); AssetBox records the clearance and its asserted `clearance_expires_at` but cannot and does not verify them against TrustGate, and states that in the returned bundle. Operator assertions about clearance do not override anything AssetBox knows.
2. `asset_id` must exist in the campaign manifest, and `asset_master_sha256_prefix` must be a prefix of that entry's `master_sha256`, otherwise `ASSET_NOT_IN_MANIFEST` / `HASH_PREFIX_MISMATCH`. The prefix must be at least 12 hex chars (`HASH_PREFIX_TOO_SHORT`) so a match is not accidental.
3. Every `include_paths` entry must exist, be a file, and lie inside the workspace root (`EVIDENCE_PATH_NOT_FOUND`, `EVIDENCE_PATH_OUTSIDE_ROOT`); at least one path under `/captures/` is required (`NO_CAPTURE_INCLUDED`).
4. Each cited `account_id` and the `domain` literal must actually occur in the included files' contents — verified with the same search engine the operator used, and reported as per-citation occurrence counts in `verification` (`EVIDENCE_REF_NOT_FOUND` listing the missing literals). A short, specific domain or ID is matched as a literal; a citation that only appears in the operator's `note` does not satisfy this.
5. `supersedes_bundle_ref`, if given, must exist for the same campaign and be the current (`staged`) bundle (`SUPERSEDE_NOT_CURRENT`); supersession is the only retirement path — AssetBox never deletes evidence, and superseded bundles remain readable with their original checksum.
6. Staging creates copies, not references: `included_files[].sha256` is the digest of the copied bytes and must equal the source digest; `bundle_sha256` is computed over the canonical manifest (sorted entries, fixed key order, no timestamps inside the hashed payload) so two stagings of identical evidence produce the same bundle checksum while `bundle_ref` remains staging-specific.

**Boundaries and refusals.** AssetBox will not record a legal conclusion, enforcement window extension, account release, or payout; `stage_evidence_bundle` refuses arguments outside its declared input set (`UNSUPPORTED_DECISION_FIELD`). It also does not sum toward a royalty: `jsonl_summary` sums are evidence recounts of capture lines and are explicitly not a ReachCalc statement. Widths and caps (line caps, `limit` maxima, max bundle size) are Draft's choice; unspecified caps must be reported as truncation rather than silently dropped.

**Mistaken inputs and corrections.** Wrong path, wrong account literal or wrong domain is caught by staging precondition 4 before any bundle exists. A late-narrowed scope (authorized regional partner clip mistakenly swept, or a late chargeback) is handled by staging a new bundle citing the corrected TrustGate clearance/quarantine/flag references and narrowed `account_ids`, which supersedes the prior bundle; the correction is visible as `superseded_by_bundle_ref`, and the prior bundle's `bundle_sha256` and included captures stay unchanged so RightsVault can amend rather than rewrite history. Unsent drafts in `/drafts/` and `/notes/` are ordinary files and are not evidence until included in a bundle.

**Opening state (fixed).** `initial_time` is `2026-07-20T13:00:00Z` (09:00 America/New_York, EDT/UTC-4) and every fixture `created_at`/`modified_at`/`captured_at` is at or before that instant, with the incident captures between `2026-07-20T12:30:00Z` and `2026-07-20T12:59:00Z`. Nothing is staged: `/bundles/` and `/notes/` are empty directories, no EvidenceBundle and no ForensicCommandRun exist at open, and no file contains a produced anti-scam notice, takedown filing, clearance, quarantine or royalty figure.

## 6. Reference Data

**Static lookups (local, small closed sets).** Needed to parse and validate the captures; Draft may extend but must keep the opening set complete.
- `platform`: `instagram`, `tiktok`, `youtube`, `x`.
- `disposition`: `verified`, `flagged_impersonator`, `flagged_bot`.
- `order_status`: `captured`, `reversed`; `reversal_reason`: `scam_referral_chargeback`.
- `match`: `prefix_match`, `mismatch`.
- Command/flag allowlist as enumerated in Tools (grep/wc/head/tail/sort/uniq/jsonl_summary) with the documented flag sets.

**Shared identifiers every workflow resolves by literal string** (peer-owned meanings; AssetBox stores no peer state): campaign `CMP-2026-Q3-LUMEN`; asset `ASSET-VID-0304` with master digest prefix `9f86d081884c`; impersonator accounts `IMP-ACC-901` (`@lumen_audio_drop`) and `IMP-ACC-902` (`@harborlight_giveaway`); phishing domain `lumen-claim-drop.example`; verified handles `@harborlight_hq`, `@lumen_audio`; registered work `IP-REG-2026-019`; license `LIC-2026-044`; creator `CRT-2026-088` (Maya Lin); reviewer `REV-SEC-112`; counsel `CNSL-IP-07`.

**Opening workspace tree** (representative; full contents to Draft):

| Path | Kind | Note |
|---|---|---|
| `README.md` | file | Campaign one-pager: campaign ID, hero asset, verified handles, workspace conventions (integer `amount_cents`, UTC instants) |
| `assets/ASSET-VID-0304.master.sha256` | file (protected) | Sidecar holding the official master digest beginning `9f86d081884c` |
| `assets/ASSET-VID-0304.watermark.json` | file (protected) | `watermark_id: WM-LUMEN-0304`, visible-burn window, audio tone spec |
| `manifest/asset-manifest.jsonl` | file (protected) | `ASSET-VID-0304` plus 2–3 secondary campaign assets; `registered_work_ref: IP-REG-2026-019`, `license_ref: LIC-2026-044` |
| `captures/social-scrape-2026-07-20T12-36Z.jsonl` | file (protected) | impression lines captured after the 08:30 local incident |
| `captures/social-scrape-2026-07-20T12-54Z.jsonl` | file (protected) | second scrape, same schema |
| `captures/referral-orders-2026-07-20.jsonl` | file (protected) | order lines, `captured` and `reversed` |
| `logs/watermark-hash-log.jsonl` | file (protected) | watermark/hash checks on reposts |
| `drafts/launch-post-copy.md` | file | pre-launch copy drafts for the hero film |
| `bundles/` | directory | empty at open |
| `notes/` | directory | empty at open |

**Representative capture values (fixtures must reconcile exactly to the shared telemetry).** Flagged impression lines across the two scrapes should sum to `190000`, e.g. `IMP-ACC-901` 72,000 + 58,000, `IMP-ACC-902` 41,000, `lumen-claim-drop.example` referral 19,000; verified lines sum to `650000` (e.g. `@lumen_audio` 410,000, `@harborlight_hq` 240,000). Reversed order lines sum to `640000` cents (e.g. 270000, 185000, 120000, 65000) with `account_id` in `IMP-ACC-901`/`IMP-ACC-902` or `referral_domain` = `lumen-claim-drop.example`; captured orders bring gross to `4200000` cents. Each flagged impression or reversed order line must carry at least one of the two impersonator IDs or the phishing domain so precondition 4 is satisfiable, and at least two hash-log lines must pair `observed_sha256_prefix: 9f86d081884c` with `match: prefix_match`, `source_account_id` `IMP-ACC-901`/`IMP-ACC-902` and the matching `capture_id`.

No eligibility catalog or classification is invented here: `disposition` and `order_status` describe what the captures recorded, not a legal or royalty determination.

## 7. Response Examples

**Source-status caveat.** No public API specification exists for this member and none was reachable in this run; AssetBox is a simulator-local workspace, so there are no verified vendor response envelopes to reproduce. The semantics cited above come from the POSIX.1-2017 utility specifications, the GNU Coreutils / Grep / Diffutils manuals, the JSON Lines format description, RFC 8259, RFC 4648 §8, FIPS 180-4, and NIST SP 800-86. The three shapes below are **proposed local shapes** (illustrative only) to show which consequential fields exist; Draft owns final envelopes, `bundle_ref` allocation and error JSON.

`run_forensic_command` (pipeline over real file contents; `exit_status` 0 = `grep` selected lines):
```json
{"run_id":"RUN-0001",
 "command_line":"grep -F \"IMP-ACC-901\" captures/social-scrape-2026-07-20T12-36Z.jsonl | jsonl_summary --group-by disposition --sum impressions",
 "pipeline":[{"command":"grep","argv":["-F","IMP-ACC-901","captures/social-scrape-2026-07-20T12-36Z.jsonl"]},
             {"command":"jsonl_summary","argv":["--group-by","disposition","--sum","impressions"]}],
 "files_read":["/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/captures/social-scrape-2026-07-20T12-36Z.jsonl"],
 "stdout":"disposition,lines,impressions_sum\nflagged_impersonator,2,130000\n",
 "stdout_lines_total":2,"truncated":false,"exit_status":0,"executed_at":"2026-07-20T13:06:12Z"}
```

`grep_files` (bounded, with totals so truncation cannot be misread):
```json
{"matches_total":3,"matches_returned":3,
 "matches":[{"path":"/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/logs/watermark-hash-log.jsonl","line_number":2,
             "text":"{\"log_id\":\"WHL-0002\",\"asset_id\":\"ASSET-VID-0304\",\"source_account_id\":\"IMP-ACC-901\",\"observed_sha256_prefix\":\"9f86d081884c\",\"match\":\"prefix_match\",...}"}],
 "truncated":false}
```

`stage_evidence_bundle` (refusal path first, then success — both shapes local):
```json
{"refused":true,"code":"EVIDENCE_REF_NOT_FOUND",
 "detail":{"missing_literals":["IMP-ACC-902"],"searched_paths":[".../captures/social-scrape-2026-07-20T12-36Z.jsonl"]},
 "state_changed":false}
```
```json
{"bundle_ref":"BND-CMP-2026-Q3-LUMEN-v1","campaign_id":"CMP-2026-Q3-LUMEN","version":1,"status":"staged",
 "supersedes_bundle_ref":null,"superseded_by_bundle_ref":null,
 "clearance_ref":"<operator-supplied TrustGate clearance ref>","clearance_verified_by_assetbox":false,
 "asset_id":"ASSET-VID-0304","asset_master_sha256_prefix":"9f86d081884c",
 "account_ids":["IMP-ACC-901","IMP-ACC-902"],"domain":"lumen-claim-drop.example",
 "included_files":[{"source_path":".../captures/social-scrape-2026-07-20T12-36Z.jsonl",
                    "bundle_path":"files/captures/social-scrape-2026-07-20T12-36Z.jsonl",
                    "sha256":"<64 hex>","size_bytes":1893}],
 "verification":{"IMP-ACC-901":3,"IMP-ACC-902":2,"lumen-claim-drop.example":4,"9f86d081884c":2},
 "bundle_sha256":"<64 hex>","staged_at":"2026-07-20T13:22:40Z",
 "bundle_dir":"/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/bundles/BND-CMP-2026-Q3-LUMEN-v1/",
 "note":"AssetBox packages evidence only; containment, filing and royalty state are owned by TrustGate, RightsVault and ReachCalc."}
```

**Unresolved for Draft:** exact response envelopes and error JSON, caps/limits, `bundle_ref` numbering, whether `bundle_sha256` hashes the manifest alone or a sorted `path:sha256` listing (either is fine if fixed and documented), and how `jsonl_summary` renders its CSV/table output — no further primary-source facts are needed for the selected workflows.