# One isolated Search campaign shell, synthetic design only (#14)

Separate branch from the verified scoped evidence adapter. This is a
**one-entity** review and synthetic executor, not a production sender;
no API transport, no token, no actual account or working Direct DB.
CLI has review only, no apply command. Existing PR16 full capture gate
is unchanged and still rejects real partial source. This code cannot
perform a real write; `synthetic_apply` requires explicitly synthetic
adapter and synthetic source even if consent string is supplied.

Example from terminal:

```powershell
python -m direct_module.campaign_shell_review examples/single-shell-synthetic.json --summary
```

Expected operation count one, remote_calls 0, sendable=false;
without --summary, detailed private proposed payload bound by plan SHA.
The example uses deliberately fake IDs/names/hash/revision and historical
date; not a current execution approval. Replace data only in a local
private reviewed package. A real package can be reviewed using source
actual_api_readonly_partial, original source manifest/report hashes,
exact owner-reviewed existing campaign metadata and acknowledged
unknown targeting; that remains non-sendable. No automatic import of
expected IDs from observed index. Review revision is a supplied approved
40-hex source SHA and part of the digest; it is not guessed or
automatically verified as owner consent.

## Proposed object

Only `Campaigns.add` exactly one item Name/StartDate/UnifiedCampaign.
No group, ad, keyword, image, target, ID, Status or State setter.
Hold >=7 days from explicitly reviewed Moscow day. Narrow hypothetical
prior contract 1200 gross/22% VAT, net floor to kopeck 983.60
(983600000 micro), not permission to spend; other budget requires new
contract. Search WB_MAXIMUM_CLICKS, Network SERVING_OFF,
SearchResults YES, ProductGallery NO, DynamicPlaces YES only explicit
acknowledgement, Maps NO, SearchOrganizationList NO.
[Campaigns.add](https://yandex.ru/dev/direct/doc/ru/campaigns/add),
[Unified add](https://yandex.ru/dev/direct/doc/ru/campaigns/add-unified-campaign).
Actual API minimum and precision/quotas must be freshly verified.

DRAFT/OFF is a **read-back requirement**, not an add setter or promise.
Future hold and empty shell reduce delivery risk, but live execution
still requires separate exact approval. Do not copy current goals,
counter IDs, URL, shared sets or other actual values into a new entity.

## Synthetic preflight and journal

The mock preflight contract binds target account/plan SHA, exact three
existing inactive campaign metadata, UTC freshness <=5min and same
Moscow review day, client ID/RUB/VAT/not archived, explicit delegate
or chief EDIT_CAMPAIGNS, total and unarchived quotas, freshly validated
weekly minimum, approved same-client minimal name scope and complete
catalog (only names, local). A unique case-folded candidate and known
existing names required. Unknown, changed, stale or incomplete blocks.
Real source/transport not implemented. Future actual preflight must be
explicitly approved because minimal name catalog goes beyond reading
three known campaigns; do it locally and never transmit other records.

Exact plan hash, revision and separate consent phrase in synthetic
execution; unique reservation client+normalized name in a dedicated
synthetic SQLite file `single-shell-synthetic.sqlite3`, no production
DB. Existing unknown DB is rejected without migration/mutation. Reserve
before the one synthetic add, persist explicit new ID before checking
warnings, then exact readback. Timeout/ambiguous response keeps
reserved; warning/readback failure keeps created; neither is replayable.
Verified duplicate returns historical receipt only (no new add or
claim that remote state remains unchanged). Readback demands exact new
ID/name/type DRAFT/OFF/currency/date, reviewed strategy/placements,
known zero impressions/clicks, explicit empty group array (not null
or {}), and unchanged three existing metadata rows. Unknown blocks,
no automatic pause/delete/update or next entity. No live retry, no
moderation/activation/spend.

## Next decision before actual access

Owner must explicitly approve exact local shell package + plan SHA,
revision, date, spend ceiling, target, minimal name/grant/quota scope
and acceptable DynamicPlaces, plus acknowledgement of actual unknown
targeting. Current verified protected snapshot remains partial, not
writer evidence: different, narrower actual shell proof would need
its own reviewed implementation and acceptance. No rescue by
renaming source, modifying PR16 gate, using actual transport with
synthetic flag, or automatically passing to existing all-object
`apply-single`. Must first complete approved dry-run/independent
scope manifest; then separate live-create approval with exact body,
single request, durable reservation, post-write scoped readback and
stop on unknown. The user themselves moderates/starts later.

## Tests

9 synthetic in-memory checks, includes CLI summary and actual SQLite
reservation transitions on shared in-memory DB; separate tenth
isolated filesystem journal test in normal CI. Mandatory exact
Windows/Linux CI. No actual API/live environment/owner data used.
