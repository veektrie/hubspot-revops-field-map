# HubSpot to Salesforce RevOps field map

A two CRM field map written as code, with a validator that checks a CRM export against the spec and fails closed, a conflict resolver for when HubSpot and Salesforce disagree, and a data quality report. 47 mapped fields, each with an object, a type, a sync direction, a source of truth, a conflict rule, the lifecycle stage from which it becomes required, and the report it feeds.

Spec and validator only. This is not a live HubSpot portal and not a live Salesforce org. No system was accessed and every export row is dummy, on `.invalid` domains. Built as a labelled artefact to show RevOps design judgement: what syncs, which way, who wins, and what breaks when the CRMs drift from the spec.

## The problem

Two CRM syncs fail in predictable ways. Bidirectional sync gets switched on for every field because it sounds complete, so two systems write the same field and the last sync wins by accident. Lifecycle stage means one thing in HubSpot and another in Salesforce Lead Status, so funnel reporting depends on which system the board deck pulled from. An import overwrites original source, and outbound pipeline can no longer be attributed to a campaign or a buying signal. An opted out contact gets re-added by the next enrichment run. None of this errors. It surfaces as a pipeline number nobody trusts.

The fix is a field map treated as a contract with tests, the same way code has tests. If the export disagrees with the spec, the export is wrong until proven otherwise.

## Design positions

1. HubSpot owns demand capture and engagement. Salesforce owns the account, the opportunity, and anything finance will audit.
2. Bidirectional sync is the exception. In this map 13 of 47 fields are bidirectional. Most traffic is one way, because two writers to one field is a conflict queue.
3. Empty never overwrites non-empty. A blank from a partial sync is missing data, not an instruction to delete.
4. An opt-out always wins, in both systems, whatever the timestamps say. Re-subscription needs a new explicit capture, not a sync race.
5. Lifecycle only moves forward, except a documented recycle with a reason. Silent demotion destroys funnel reporting.
6. Derived fields are recomputed, never synced as editable values. Segment derives from employee band. Scores derive from source flags.
7. Attribution is first value wins. Original source, signal, sequence and campaign are history. Later writes are usually a re-import overwriting origin.

## The map, excerpt

Full map in `field_map.py`. Every field carries the same columns.

| Field | HubSpot | Salesforce | Direction | Source of truth | Conflict rule | Required from | Feeds |
|---|---|---|---|---|---|---|---|
| email | email | Email | bidirectional | HubSpot | verified email wins | subscriber | person dedupe key |
| lifecycle_stage | lifecyclestage | Status | bidirectional | HubSpot | furthest forward wins | subscriber | funnel conversion |
| lead_status_sf | hs_lead_status | Status | bidirectional | Salesforce | furthest forward wins | lead | sales working status |
| owner | hubspot_owner_id | OwnerId | bidirectional | Salesforce | pool before SQL, named owner from SQL | mql | SLA reporting |
| segment | segment | Segment__c | HubSpot to Salesforce | HubSpot | derived, recompute | lead | routing and territory |
| signal_type | signal_type | Signal_Type__c | HubSpot to Salesforce | sequencer | first value wins | outbound only | pipeline by buying signal |
| campaign_id | campaign_id | Campaign_Id__c | HubSpot to Salesforce | sequencer | first value wins | outbound only | spend to pipeline join |
| consent_status | consent_status | Consent_Status__c | bidirectional | HubSpot | opt-out always wins | lead | send eligibility |
| mql_date | mql_date | MQL_Date__c | HubSpot to Salesforce | HubSpot | first value wins | mql | MQL velocity |
| sql_date | sql_date | SQL_Date__c | Salesforce to HubSpot | Salesforce | first value wins | sql | MQL to SQL conversion |
| opp_amount | amount | Amount | Salesforce to HubSpot | Salesforce | Salesforce wins | opportunity | pipeline by source |
| deal_stage_hs | dealstage | StageName | Salesforce to HubSpot | Salesforce | Salesforce wins | opportunity | stage conversion |
| enrichment_confidence | enrichment_confidence | none | HubSpot only | enrichment | HubSpot wins | lead | send gating |
| sync_status | sync_status | Sync_Status__c | bidirectional | HubSpot | HubSpot wins | lead | sync error queue |

Lifecycle translation lives in one table, not in workflow branches in two systems: subscriber and lead map to Salesforce new, mql to working, sql to qualified, opportunity and later to converted. Nurture and disqualified are working statuses, not lifecycle stages, and must carry a recycle or disqualified reason.

## Scoring

Lead score is behaviour: demo request, pricing page, positive sequence reply, content, webinar. Account score is fit: ICP industry, core size band, senior title, active signal. MQL requires lead 50 and account 60, both. Behaviour without fit is curiosity. Fit without behaviour is a target account, not a lead. Negative rules subtract: email opt-out minus 50, competitor domain minus 100, student email minus 40. A bad fit signal should bury a score, not merely fail to raise it.

## Routing

Segment plus region routes to an owner pool with a first touch SLA in business hours: enterprise 2 to 4 hours, mid-market 4 to 8, SMB pooled queue 24. Before SQL the pool owns the record and the validator enforces it. From SQL a named Salesforce owner legitimately replaces the pool. An unknown segment and region pair fails closed instead of defaulting to whoever notices first.

## Validation rules

| # | Check | Failure it catches |
|---|---|---|
| 1 | Required and stage gated fields | Reporting fields empty exactly when they matter, for example no mql_date on an MQL |
| 2 | Picklist legality | Invented values from imports, one funnel becoming three reporting dialects |
| 3 | Lifecycle transitions and recycle reasons | Lead jumping to customer, MQL quietly demoted with no reason |
| 4 | HubSpot lifecycle versus Salesforce status | Two systems telling different funnel stories |
| 5 | Email format, free domains, domain match | Personal addresses routed as accounts, wrong account association |
| 6 | Segment derived from employee band | Hand edits sending leads to the wrong team |
| 7 | Score recomputation, negatives included | Workflow drift, double counted activities, opt-outs still scoring |
| 8 | MQL dual threshold | Behaviour only MQLs sales will reject |
| 9 | Consent and verification gates | Opted out contacts in sequences, invalid emails at MQL |
| 10 | Enrichment freshness and confidence | Sending on 9 month old titles, low confidence data reaching MQL |
| 11 | Ownership, routing pool, SLA date | Unowned leads with no SLA clock |
| 12 | Sequence attribution and signal freshness | Pipeline that cannot be tied to a campaign or signal, stale signals sent late |
| 13 | Stage date order | Backfilled history making velocity reporting lie |
| 14 | Opportunity integrity | Negative amounts, closed lost with no loss reason |
| 15 | Sync status | Records sitting in the sync error queue, invisible |
| 16 | Duplicates, email and person at domain | Split engagement history across duplicate records |

## Conflict resolution, worked examples

`sync.py` implements every conflict rule named in the map, so the spec is executable, not a wiki page two teams interpret differently.

```text
resolve("consent_status", "opted_in", "opted_out")
  -> opted_out, opt_out_always_wins
resolve("lifecycle_stage", "mql", "sql")
  -> sql, furthest_forward_wins
resolve("original_source", "outbound_sequence", "paid_search")
  -> outbound_sequence, first_value_wins
resolve("owner", "emea_mm_pool", "named_owner", stage=mql)
  -> emea_mm_pool, pool owns it before SQL
resolve("owner", "emea_mm_pool", "named_owner", stage=sql)
  -> named_owner, sales owns it from SQL
resolve("job_title", "", "VP Growth")
  -> VP Growth, empty_never_overwrites
```

An external id mismatch is never auto resolved. Two different ids for one record means a bad merge or a duplicate, and the resolver flags it for human review instead of guessing.

## Example run

Input: 32 dummy rows in `dummy_crm_export.csv`, 60 columns, 8 clean and 24 carrying planted failures.

```text
Rows checked: 32  Passed: 8  Failed: 24

P01 ExampleCo Demo: PASS
P06 P06 Demo Co: PASS          (documented recycle, mql to lead with reason)
F01 F01 Demo Co: FAIL
  - MQL below threshold: lead 20 needs 50, account 30 needs 60
F09 F09 Demo Co: FAIL
  - recycle mql to lead without recycle_reason: undocumented demotion
F10 F10 Demo Co: FAIL
  - free email domain: gmail.com, no account to route to
F12 F12 Demo Co: FAIL
  - segment mismatch: stored enterprise, employee band 51_200 derives mid-market
F14 F14 Demo Co: FAIL
  - stale enrichment: 352 days old, limit 180
F16 F16 Demo Co: FAIL
  - opted out contact still in an outbound sequence
F18 F18 Demo Co: FAIL
  - lifecycle mismatch: HubSpot mql maps to Salesforce working, record says new
F21 F21 Demo Co: FAIL
  - closed lost without loss_reason: loss analysis impossible
F24 ExampleCo Demo: FAIL
  - possible duplicate person at same domain: also on P01
```

`data_quality.py` aggregates the same run: pass rate and grade, completeness per reporting field, top failure reasons ranked, duplicate rows, sync error rows, opted out rows. The dummy export grades F at 25 percent, because three quarters of it is planted failures. Full output in `run-log.txt`, generated by running the code.

## Run it

```bash
python3 validate.py              # exit 1, 24 dummy rows fail on purpose
python3 data_quality.py          # aggregate quality report
python3 -m unittest discover -v  # 49 tests
```

Python 3 standard library only. Spec: `field_map.py`. Validator: `validate.py`. Conflict rules: `sync.py`. Quality report: `data_quality.py`. Sample data: `dummy_crm_export.csv`.

## What this proves

RevOps design as an enforceable contract between two CRMs: sync direction and source of truth per field, lifecycle vocabulary translation in one place, stage gated reporting fields, dual scoring with negative rules, routing with an ownership handover at SQL, outbound attribution required at creation, consent as a safety field, and data quality measured instead of asserted. This is the CRM wiring layer of a signal-based outbound engine, where Smartlead or Instantly replies land in HubSpot, become attributable pipeline, and hand over cleanly to Salesforce.

## Limits, and what production would need

- This validates an export, not live systems. Production runs the same checks against the HubSpot and Salesforce APIs on a schedule and posts failures to a data quality queue with owner and age.
- Transitions are checked against a previous stage field. Production reads property history, including who or what changed it, and alerts on workflow actors.
- Scoring weights are illustrative. Production weights get calibrated against MQL to SQL conversion by score band, with decay for old engagement.
- Routing pools are dummy names. Production maps pools to real owners with round robin, capacity and out of office rules, and SLA clocks in business hours per region with holiday calendars.
- Conflict resolution here is per field and deterministic. Production adds a merge policy for duplicates, survivorship rules per object, and an audit log of every overwritten value.
- Production version: version the spec in git, review spec changes like code, run the validator in CI on every workflow or sync change, and block imports that fail validation.
