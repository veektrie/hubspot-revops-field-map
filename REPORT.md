# Commercial report: synthetic HubSpot and Salesforce estate

As of 2026-12-24. Synthetic data only, generated with a fixed seed, no live system accessed, no client claim. Defect rates are planted to stress the rules, so the percentages show what the maths does, not what any real estate looks like.

## The headline

Salesforce open pipeline is $21,606,322 across 200 open opportunities. $8,051,350 of it, 37.3 percent, sits on 82 opportunities carrying at least one defect. That count was set by the generator allocation, not observed in a real estate. Split by where the fault lives: $4,555,131 on 42 opportunities is mirror only, amount or stage disagreement or a missing HubSpot deal, where Salesforce is already the trusted side. $3,496,219 on 40 opportunities carries a fault on the Salesforce record itself, past close date, missing attribution or inactive owner. A CEO needs those separately, because the first is a sync fix and the second is a sales process fix.

HubSpot reports $19,944,628 open. Net variance against Salesforce is $-1,661,694. Gross absolute variance is $2,387,598. Net understates the mess, because errors in opposite directions cancel in the net figure.

## Where the number cannot be trusted

| Exposure | Records | Amount | Share of open pipeline |
|---|---:|---:|---:|
| Pipeline at reporting risk | 82 | $8,051,350 | 37.3% |
| Unattributed, no source or campaign | 30 | $2,653,501 | 12.3% |
| Inactive owner | 15 | $1,441,925 | 6.7% |
| Past close date, still open | 24 | $2,041,922 | 9.5% |

Weighted pipeline on Salesforce stage probability is $7,822,195. It inherits every defect above, because probability multiplies a number that may be wrong.

| Forecast category | Opportunities | Amount | At risk | Weighted | Weighted at risk |
|---|---:|---:|---:|---:|---:|
| commit | 35 | $4,257,412 | $1,564,005 | $3,193,059 | $1,173,004 |
| best_case | 45 | $5,054,466 | $1,806,180 | $2,527,233 | $903,090 |
| pipeline | 120 | $12,294,444 | $4,681,165 | $2,101,903 | $804,073 |

## Leakage exposure, counted not priced

- 212 of 1633 MQL or later records past their SLA date had no first touch in time, a 13.0 percent breach rate. 91 were never touched at all.
- 20 SQL or later records sit with inactive owners. Qualified demand with nobody working it.
- 25 opted out contacts were still actively enrolled in an outbound sequence. Enrolment status is a field, not an inference from attribution history. Those records are P1 in the review queue.

No lost revenue figure is attached to these counts. Pricing leakage needs a win rate and a cycle length from a real estate. The synthetic win rate here is meaningless by construction. Inventing one here would be the exact failure this repo exists to catch.

## Reconciliation outcome

1620 paired people compared field by field. 474 field conflicts found, 404 auto resolved by rule, 70 sent to human review with no write. The full review queue is 305 items (115 P1 consent, identity and duplicates, 181 P2 pipeline and ownership, 9 P3 hygiene), each with a queue owner and due date in outputs/review_queue.csv.

## Funnel and pipeline shape

Contacts by lifecycle stage, duplicates excluded: subscriber 235, lead 497, mql 653, sql 491, opportunity 254, customer 228, evangelist 42.

Open pipeline by source: outbound_sequence $11,275,284, demo_request $2,000,735, content_download $1,800,050, partner_referral $1,563,810, paid_search $1,550,319, missing $1,161,638, webinar $1,024,475, organic_search $951,181, event $278,830.

Outbound open pipeline by buying signal: expansion $2,264,934, intent_surge $2,108,246, hiring_sdr $2,104,557, tech_adoption $2,032,183, leadership_change $1,419,210, funding $1,346,154.

Sync coverage: 780 HubSpot people have no Salesforce record yet, 326 of them SQL or later. In this estate that is the unmigrated cohort, reported as coverage exposure, not queued as defects. In a live estate that number needs an agreed inclusion rule behind it.

Open pipeline by segment: enterprise $11,664,686, mid-market $8,991,205, smb $950,431.

## What I would do Monday

1. RevOps oncall clears the P1 queue first: 25 opt-outs still enrolled in sequences, duplicate people, wrong account links. Consent and identity errors compound silently and cannot be fixed by a sync.
2. Fix the mirror sync. Resyncing amount, stage and missing deals fully clears $4,555,131 of reporting risk on 42 opportunities, because Salesforce is already trusted there. That is the largest single reduction available and it needs no sales time.
3. Run a Salesforce record cleanup sprint on the 40 record fault opportunities: reassign inactive owners, re-date or close past close deals, review missing attribution. Be honest about the maths: defects cluster, so ownership and close date fixes alone fully clear only 2 opportunities, $114,572. The rest need record by record decisions, and new outbound creation gets blocked without campaign and signal fields so the queue stops refilling.

## Limits

Synthetic estate, planted defect rates, illustrative scoring weights, single currency, date level SLA in the export where production needs business hour clocks per region. The rules and the maths are the artefact. The percentages are not a benchmark.
