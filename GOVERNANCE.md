# Governance decisions

Six decisions that decide whether a HubSpot and Salesforce sync helps
or quietly corrupts reporting. Each one states the option chosen here,
what it costs, who owns it, and what would reverse it. Synthetic
artefact, no live system, no client claim.

## 1. Block or quarantine on validation failure

Chosen: quarantine with severity, block only consent and identity.
A record that fails a P1 check, consent or identity, does not sync and
does not send. P2 pipeline and ownership failures sync into a review
queue with an owner and due date. P3 hygiene failures sync and trend.
The validator in this repo exits 1 on any failure because it is the CI
gate for imports and spec changes. Production sync behaviour is the
quarantine above, driven by the same severity classification.

Cost: the queue needs staffing. In this estate it is 305 items, 115 of
them P1. An unstaffed queue is a slower way of losing the same data.

Owner: RevOps oncall for P1, RevOps lead for P2, data quality queue
for P3.

Reverse it if: queue age passes the due date two cycles running. Then
blocking imports at source is cheaper than cleaning after the fact.

## 2. Consent beats every other rule

Chosen: an opt-out in either system, in any spelling either system
produces, wins over timestamps, source of truth and enrichment.
Unknown consent values go to review and change nothing. Re-subscription
needs a new explicit capture event, never a sync race.

Cost: a stale opt-out can suppress a contact who later re-engaged
through a channel that did not write consent back. That is a lost send,
accepted against the alternative, which is mailing someone who opted
out.

Owner: marketing ops, with RevOps oncall clearing breaches.

Reverse it if: never for the opt-out direction. The capture path can
improve, the suppression rule does not soften.

## 3. Ownership hands over at SQL, not at MQL

Chosen: before SQL the HubSpot routing pool owns the record and the
validator enforces the pool. From SQL the named Salesforce owner wins.
Owner identity travels through a crosswalk table, because HubSpot owner
ids and Salesforce owner ids are different id systems.

Cost: two ownership regimes to explain to sales, and a handover moment
that needs an SLA clock on both sides.

Owner: RevOps lead with sales leadership.

Reverse it if: the business moves to account based ownership before
MQL. Then named owners win earlier and routing becomes territory
assignment, a different map.

## 4. Attribution is first capture, locked at creation

Chosen: original source, signal, sequence and campaign are first value
wins, compared by capture timestamp. Outbound records cannot be created
without sequence, campaign, signal type and signal date. The sequencer
enforces it, not a cleanup report.

Cost: genuine corrections need a reviewed override path, and imports
that used to overwrite origin now fail validation loudly.

Owner: marketing ops for capture, RevOps for override approvals.

Reverse it if: the attribution model moves to multi-touch as the
reporting standard. First touch stays as a field, it stops being the
only join key.

## 5. Salesforce owns money, HubSpot mirrors it

Chosen: opportunity amount, stage, close date, forecast category and
weighted amount are Salesforce owned and flow one way. A blank
Salesforce amount with a HubSpot mirror value is a review item, not a
write back. Weighted amount is recomputed, never hand edited.

Cost: marketing reporting is only as fresh as the sync, and HubSpot
deal edits by well meaning reps get overwritten.

Owner: sales ops for the forecast, RevOps for the mirror.

Reverse it if: HubSpot becomes the system reps actually work deals in.
Then ownership flips field by field, with the same one writer rule.

## 6. Map changes are code changes

Chosen: the field map lives in git as code with tests. A new field, a
direction change or a conflict rule change goes through review, the
validator runs in CI, and the synthetic estate regenerates
deterministically so output changes show up in the diff.

Cost: slower than editing a workflow in the UI. That is the point.
Workflow edits in two systems are how lifecycle vocabulary drifts.

Owner: RevOps lead approves map changes. Anyone can propose one with a
failing test that shows the reporting break.

Reverse it if: the estate outgrows a code spec and needs a metadata
service. The rules move, the review discipline stays.

## Tradeoffs not taken

- Bidirectional everything. Rejected. Sixteen of sixty five fields are
  bidirectional here, each with a named conflict rule. The rest flow
  one way because two writers to one field is a conflict queue.
- Fuzzy identity matching. Rejected. Matching is crosswalk first, then
  exact email for duplicate detection. Anything fuzzier merges two
  people's histories and cannot be undone cleanly.
- Pricing leakage. Rejected in the report. Exposure is counted,
  revenue is not invented. A win rate from a real estate prices it.
- Live API connectors in this repo. Rejected. The artefact is the
  contract and the maths. Production runs the same checks against the
  HubSpot and Salesforce APIs on a schedule.
