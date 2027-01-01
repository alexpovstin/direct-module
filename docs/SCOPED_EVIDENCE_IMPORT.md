# Scoped evidence importer — Direct Module, read-first (#14)

Separate offline bridge from exact verified PR19 capture branch. No API,
production DB, secret store, write transport, moderation or activation.
Input is the **two owner-approved exact protected files**; their SHA-256
and lengths must be supplied independently before decode. Do not copy
actual values or files into GitHub/Notion. No raw fields in stdout.

This narrow importer supports the observed transfer class:
`direct-scoped-evidence-v1` + `direct-scoped-review-v1`,
prepared_six_raw, zero redactions, guard login intentionally omitted,
17-entry partial source manifest, six exact raw pages. It checks original
manifest hash, each raw body Base64/length/SHA, request scope, guard proof
client ID and exact absent-vs-empty semantics, normalized original
capture/report canonical byte reconstruction and individual manifest SHA,
exact 3 approved campaign IDs, 5 groups, 37 condition/phrase rows, 5 ads,
2 linked image metadata rows, inactive EPK state, parent links.
Scope/event/hash mismatches stop. An unreviewed/redacted or core-only
package is not this exact reconstruction class and stops rather than
masquerading as original evidence.

Important: the protected package deliberately omits original Clients.get
body (contains Login); its prior verified local guard proof and original
body hash are checked, not reconstructed. Raw metadata/partial-index
files not transmitted are not claimed as individually reverified here.
Six raw body files and original normalized capture/report **are** reverified.

`AudienceTargets` result={} is `not_returned`, not [] or zero.
Linked RetargetingLists unknown; native HOME/map/radius unsupported by
documented group read. Empty sitelinks/callouts/creatives are distinguished
as observed not applicable. Actual source remains
`actual_api_readonly_partial`; writer eligible is always false.

CLI example (replace placeholders locally with reviewed values; don't
publish actual ID or hashes in this repository):

```powershell
python -m direct_module.campaign_evidence_import --raw-package PRIVATE_RAW --report-package PRIVATE_REPORT --raw-sha APPROVED_SHA --report-sha APPROVED_SHA --raw-size APPROVED_BYTES --report-size APPROVED_BYTES --campaign-id APPROVED_ID1 --campaign-id APPROVED_ID2 --campaign-id APPROVED_ID3 --capture-event APPROVED_EVENT --source-manifest-sha APPROVED_MANIFEST_SHA
```

By default no outputs on disk. Optional `--local-output NEW_PRIVATE_DIR`
creates a new directory only, explicit protected Windows owner+ACL using
PR19's helper or POSIX 0700 / 0600 exclusive files, no overwrite:
`capture-raw.json`, `capture-report.json`, `observed-id-index.json`.
Raw/report byte-for-byte match the original accepted local capture.
Observed index is **not independent expected manifest**. For existing
`campaign_snapshot_diff` separate owner-reviewed manifest of exact
campaign/group/ad IDs and parent links remains required; no fabricated
expectations, proposal IDs or field values. Private all output.

## Actual structural finding / one entity proposal (not sendable)

Verified six raw pages and original capture/report hashes on the exact
owner-authorized two protected files in memory: 3 DRAFT/OFF EPK,
5 groups, 37 phrase-or-autotarget rows, 5 ads, 2 image records;
two network-only and one search-only using WB_MAXIMUM_CLICKS.
Core coverage complete; targeting not returned, native HOME unavailable,
retargetinglists null; do not infer empty or absence. CounterIds/Settings/
PriorityGoals/TrackingParams/AttributionModel were requested and not
aggregate missing; that does not prove a specific goal or per-row value.
No actual account identifiers, creative URLs, ad text or payload copied
into source or fixture. No data output written in cloud.

PR16 HEAD 6d65b511a93259ed520a56a17cad1639705af50a exact CI previously failed.
Separate review/issue-14-capture-fixture-bytes HEAD
22d6b61ed56849834743c629c2da7ba8c9be5ac3, CI 53115076678 success fixes
CRLF byte-hash issues in synthetic fixture only, not merged and not a
real writer verification. Existing PR16 `validate_capture` rejects
actual_api_readonly_partial; do NOT normalize it to full or weaken the
gate globally. Existing `apply-single` would create multiple objects
and update a new auto row; it is not the first one-entity test.

Proposal: separately authorized **one new professional Search campaign
shell**, no groups, ads, images, keywords, moderation or start. An offline
review template only:
- method=add, service=campaigns, exactly one Campaigns item,
  new owner-approved distinct campaign name and StartDate at least seven
  days after the actual local approval date; no actual account ID here.
- UnifiedCampaign.BiddingStrategy.Search.BiddingStrategyType =
  WB_MAXIMUM_CLICKS, weekly net micro-units calculated from the approved
  gross VAT-inclusive amount and actual VAT/precision; prior single-draft
  synthetic proposal used 1200 gross at 22%, 983600000 net micro, **not
  permission to spend**. Reconfirm current API minimum/quota/strategy and
  owner amount before a real request. Network BiddingStrategyType=SERVING_OFF.
- Search placements independently review explicit SearchResults=YES,
  DynamicPlaces=YES only if accepted, other placements NO as prior
  synthetic contract. No automatic carryover of existing counter/goal/
  tracking/URL/negative/shared IDs; unknown fields not implicitly zero.
- [Campaigns.add](https://yandex.ru/dev/direct/doc/ru/campaigns/add) and
  [UnifiedCampaign add](https://yandex.ru/dev/direct/doc/ru/campaigns/add-unified-campaign)
  do not offer a DRAFT/OFF setter in add fields. Therefore DRAFT/OFF is a
  strict read-back requirement, not a promise from request. Future hold
  and no child entities additionally limit accidental delivery.
- Before a separate shell executor: explicit owner exact local package/hash
  + target account/identity, fresh Clients.get grants/RUB/VAT/quota and
  approved exact same-client duplicate-name check **local only** (requires
  scope approval beyond read of the three known drafts). Fresh read of
  existing three exact metadata/parent identities; no unknown operation
  replay, independent scope manifest. Any unresolved targeting/coverage
  must be acknowledged explicitly; if a narrow shell-specific proof is
  approved later, implement separate guard only for that isolated new
  campaign. Never reclassify this snapshot full or reuse it directly in
  PR16 apply.
- Persist reservation for exact consented operation before the single
  request, bind returned new ID, read back scoped by ID and check Type
  UNIFIED_CAMPAIGN, Status=DRAFT, State=OFF, future start, reviewed strategy
  and no shown delivery. Verify no existing draft changed. On timeout/
  unexpected/ambiguous state block; do not retry, auto-pause, delete, update
  or continue group/ad creation. Owner handles moderation/start separately.
  The user has not authorized the exact shell package or a live write.
  No executor or API request in this stage.

## Verification

8 synthetic structurally equivalent in-memory tests, actual in-memory CLI
verification of two exact approved files, no private output files written.
Mandatory exact CI on Linux/Windows to verify the branch. Local full suite
unavailable in read-only environment; no merge or deployment.
