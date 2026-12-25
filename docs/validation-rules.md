# Validation and conflict reference

Synthetic artefact. The executable spec is `field_map.py`, the
validator is `validate.py`, conflict resolution is `sync.py`.

## Validation checks

| # | Check | Failure it catches | Severity |
|---|---|---|---|
| 1 | Required and stage gated fields | Reporting fields empty exactly when they matter, no mql_date on an MQL | P2 |
| 2 | Picklist legality | Invented values from imports, one funnel becoming three dialects | P2 |
| 3 | Lifecycle transitions and recycle reasons | Lead jumping to customer, MQL quietly demoted | P2 |
| 4 | HubSpot lifecycle versus Salesforce status | Two systems telling different funnel stories | P2 |
| 5 | Email format, free domains, domain match | Personal addresses routed as accounts | P2 |
| 6 | Segment derived from employee band, region from country | Hand edits sending leads to the wrong team | P2 |
| 7 | Score recomputation, negatives included | Workflow drift, opt-outs still scoring | P3 |
| 8 | MQL dual threshold, lead and account | Behaviour only MQLs sales will reject | P3 |
| 9 | Consent and verification gates | Opted out contacts in sequences or at MQL, invalid emails at MQL | P1 |
| 10 | Enrichment freshness and confidence | Sending on stale titles, low confidence data at MQL | P3 |
| 11 | Ownership, routing pool, SLA date and breach | Unowned leads, untouched MQLs past SLA | P2 |
| 12 | Sequence attribution and signal freshness | Pipeline tied to no campaign or signal, stale signals | P2 |
| 13 | Stage date order and ISO date legality | Backfilled history, velocity reporting that lies | P2 |
| 14 | Opportunity integrity | Non positive or NaN amounts, closed lost with no reason, customer with a lost deal, weighted amount drift | P2 |
| 15 | Sync status | Records sitting in the sync error queue, invisible | P2 |
| 16 | Duplicates, email, person at domain, contact id | Split engagement history, a clean duplicate masking a failure | P1 |
| 17 | Export shape | Empty export or missing headers passing green | P2 |

Failure reasons carry stable codes in the data quality report, for
example CONSENT_001 and OWNERSHIP_001, with distinct row counts next
to reason counts. Completeness denominators follow the stage gate:
sql_date completeness is measured over SQL and later records, not over
every row.

## Conflict rules

| Rule | Fields | Behaviour |
|---|---|---|
| opt_out_always_wins | consent_status | Normalised opt-out beats everything, unknown values review |
| id_pair_immutable | crosswalk ids | Mismatch reviews, no write, P1 |
| verified_email_wins | email | One verified side wins, both or neither reviews |
| furthest_forward_wins | lifecycle, lead status | Furthest wins, documented recycle demotes, undocumented demotion reviews, disqualified never beats converted |
| first_value_wins | attribution, stage dates | Earliest capture or earliest date, not whichever system read first |
| derived_field_recompute | segment, region, scores, probability, weighted amount | Recomputed from source fields, stored copies ignored, no source means review |
| freshest_enrichment_wins | title, industry, band, verification | Vendor stamp decides, no stamps review |
| owner_after_sql_salesforce | owner | Routing pool before SQL, named Salesforce owner from SQL |
| latest_activity_wins | last_activity_date | Freshest touch wins |
| salesforce_wins / hubspot_wins | owned fields | Source of truth wins |
| non_empty_wins | company domain and similar | Fresher timestamp wins, no timestamps review |
| direction_guard | any one way field | Mirror value never writes back into a blank source of truth |

Universal order: consent first, then identity, then the direction
guard, then empty never overwrites, then the field rule. Unknown rules
and unknown picklist values fail closed to review with no write.

## Object model notes

Salesforce Lead and Contact are different objects. Conversion creates a
Contact and an account link, so the map carries sf_lead_id,
sf_contact_id, sf_object_type and converted_date separately, and the
HubSpot contact id travels as an external id crosswalk field, not as
Salesforce Id. Lifecycle stage maps to a custom Salesforce field, not
to Lead Status, because lead_status_sf already writes Status and two
writers to one field is the failure this repo exists to prevent.
Canonical values translate to vendor native values at the boundary:
HubSpot marketingqualifiedlead for canonical mql, Salesforce
Proposal/Quote for canonical proposal. Translation tables live in
field_map.py.
