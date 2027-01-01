# Fresh native Direct read-only capture (#14 / PR19)

Previous verified source: PR19 153dd600e2c28d62df6048f3c7dd49e65c94eaff,
CI 53056876882 Linux/Windows. Historical diagnostics 3 inactive EPK
campaigns / 5 groups / 37 keyword-or-auto / 5 ads; `AudienceTargets` result
without collection key is not zero. Prior full run UNKNOWN is not replayed.
A new explicitly authorized read-only invocation is a new snapshot.

This wrapper reuses the exact reviewed capture traversal and scope:
IDs 718237232, 718238255, 718240593 only; unique local Ecositi organization and
account, existing SQLite readonly, existing DPAPI (no token copied or output),
local get_spending permission and exact Clients.get remote login, client ID
and nonarchived. The approved capture checks draft/off, parent links, counts
5/37/5. If changes are observed, stop and preserve raw before accepting a new
baseline; no extra campaigns or wider account selections. No new API writes.

[Keywords.get](https://yandex.ru/dev/direct/doc/ru/keywords/get),
[UnifiedCampaign.get](https://yandex.ru/dev/direct/doc/ru/campaigns/get-unified-campaign),
[RetargetingLists.get](https://yandex.ru/dev/direct/doc/ru/retargetinglists/get).
All RPCs use v501 method=get. A numeric LimitedBy equal to previous Offset +
returned count is a documented continuation, including on a short page: the
existing paged() continues (no repeated page). Malformed/repeated offset or
absent collection block, never guessed empty. RetargetingLists only exact
linked IDs, no whole-account enumeration and no assumption about EPK
compatibility. Missing/empty/unknown fields retained separately. The complete
field-coverage request set is unchanged from PR19. Native HOME map is not
inferred from RegionIds; no asset/URL downloads. A fresh raw capture can still
be partial because API responses/fields may be unsupported or absent.

## One reviewed trusted-v1 job

The coordinator builds a deterministic ZIP of the following **15 exact
UTF-8 sources** from the new branch commit and substitutes only the three
placeholders in [scripts/direct_fresh_native.ps1](../scripts/direct_fresh_native.ps1):
`__RUNTIME_B64__` (Base64 ZIP), `__RUNTIME_SHA256__` (lowercase hex), and
`__NOT_AFTER_UTC__` (short approved delivery expiry in ISO UTC). Sign this
rendered source once under the production trusted-v1 contract; do not
dispatch the template. Never replay a previous or uncertain job.

```text
direct_module/__init__.py
direct_module/campaign_draft.py
direct_module/campaign_readonly_capture.py
direct_module/campaign_fresh_capture.py
direct_module/capture_private_files.py
direct_module/campaign_write.py
direct_module/catalog.py
direct_module/config.py
direct_module/db.py
direct_module/errors.py
direct_module/models.py
direct_module/schemas.py
direct_module/secrets.py
direct_module/yandex_common.py
direct_module/yandex_v5.py
```

Source archive is checked for exact names, no traversal or extra entries,
bounded file sizes and exact ZIP SHA. Native wrapper supports the observed UAC-off/elevated process without changing
UAC or privileges; it refuses reparse paths and non-owner-only ACL; uses exact
`F:\projects\Direct Modul\.venv\Scripts\python.exe` and
`F:\projects\Direct Modul\data\direct-module.sqlite3`, no install,
repo pull or dependency sync. Unique
`F:\projects\_test-runs\ecositi-direct-fresh-<GUID>\evidence` folder is created with explicit current SID owner + protected
CurrentUser-only ACL. Each evidence file and api-raw directory is independently
created with native CREATE_NEW/CreateDirectoryW and explicit current SID/protected
one-user ACL; validates exact owner and DACL on handle. Never repairs existing owners; separate runtime/diagnostic remain **outside**
the evidence export. Source archive is code only. Windows PowerShell
execution not tested here; coordinator validates parser/native contract
before dispatch, especially placeholder rendering and parser regex. Core
command (the wrapper sets cwd/DB and private output):

```powershell
python -m direct_module.campaign_fresh_capture --out <fresh-private-empty-dir>
```

20 RPC attempts max, no automatic retry or redirect, raw body storage <=10 MB
per response, <=30 MB total. Bounded streaming may observe one additional
chunk to detect an over-cap answer; only allowed bytes retained. Transport
or encoding uncertainty saves received byte prefix + metadata and blocks;
full raw bodies and metadata are fsynced before core parser. HTTP error
bytes saved, no response represented as incomplete, not successful empty.
No credential material or headers in metadata; raw API responses contain
private account information. No arbitrary URLs.
On unknown collection/core failure preserve local diagnostic index (known
shapes, counts, API code) and original raw; not normalized writer evidence.
Only if original strict capture completes, normalized raw/report generated.
Fresh result complete/partial/blocked; report must not be used for writes
without owner review. Unknown counts outside successful core remain -1.

## Evidence and restricted transfer

Only current run's evidence allowlist:
`api-raw/001-<service>.response.bin`, matching `.meta.json` through 020;
`partial-index.json` always when possible; `capture-raw.json` and
`capture-report.json` only when strict core succeeds. `manifest.json`
contains exact relative names, sizes, SHA-256, result, raw response count,
transfer_authorized=false; no header, login, token, absolute paths.
Manifest excludes itself from list; separate manifest hash is computed
locally if later needed. Max manifest 43 listed files and total package
bounded 52MB (raw 30MB, two 10MB parsed outputs, metadata allowance).

No transport/upload/archive grant here. If and only if owner separately
consents exact evidence scope, recipient and short TTL, coordinator reviews
manifest, verifies every file's current hash and ACL, includes manifest and
its hash with those exact files only in a restricted package; no runtime
archive, DB, token, diagnostic stderr, other project files, or unrestricted
cloud upload. Respect actual protected-transfer size cap or stop and request
approved split; close one-time gate and verify expiry after delivery.
Current production agent 03765aa3; no replay of unknown jobs.

## Testing

6 targeted synthetic in-memory tests on exact source: bounded get only,
size/time encoding block, no replay, allowed manifest and no grant, safe
fixed diagnostics. No live API request or native Local Agent dispatch.
Exact CI mandatory Linux+Windows for revision. PowerShell syntax/ACL and
actual snapshot not yet exercised; no claim of native acceptance.
