"""Commercial report over the synthetic CRM estate. Synthetic only.

The question this answers is not "is the data clean". It is "how much
of the pipeline number can leadership trust, who owns fixing the rest,
and what leaks while it stays broken".

Definitions, stated once and used everywhere:
- Pipeline at reporting risk: Salesforce amount on distinct open
  opportunities carrying at least one defect, over total open amount.
  Each opportunity counts once however many defects it carries.
- Cross-system variance: HubSpot open total minus Salesforce open
  total, plus gross absolute variance. Net variance alone lies,
  because errors in opposite directions cancel out.
- Unattributed pipeline: open amount with no source, or outbound with
  no campaign. It cannot enter a spend to pipeline join.
- Ownership exposure: open amount and qualified records held by
  inactive owners. Nobody is working them.
- Leakage exposure: counts, not invented lost revenue. Qualified
  records with inactive owners, MQL or later records past SLA
  untouched, opted out contacts still enrolled in sequences. The
  synthetic win rate in this estate is meaningless by construction,
  so no revenue figure is claimed from it.
"""

from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from field_map import STAGE_RANK
from generate_data import AS_OF
from reconcile import run, write_outputs

HERE = Path(__file__).parent


def _money(value):
    return f"${value:,.0f}"


def _pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else 0.0


def compute(result):
    opps, deals = result["opps"], result["deals"]
    contacts, owners = result["contacts"], result["owners"]
    defective = result["defective_opps"]
    inactive = {o["owner_key"] for o in owners if o["active"] == "0"}
    open_opps = [o for o in opps
                 if o["deal_stage_hs"] not in ("closed_won", "closed_lost")]
    won = [o for o in opps if o["deal_stage_hs"] == "closed_won"]
    lost = [o for o in opps if o["deal_stage_hs"] == "closed_lost"]
    sf_open_total = sum(float(o["amount"]) for o in open_opps)
    deal_by_opp = {d["opp_id"]: d for d in deals}
    hs_open_total = sum(float(d["amount"]) for d in deals
                        if d["deal_stage_hs"] not in ("closed_won", "closed_lost"))
    gross_variance = 0.0
    for opp in open_opps:
        deal = deal_by_opp.get(opp["opp_id"])
        mirror = float(deal["amount"]) if deal else 0.0
        gross_variance += abs(float(opp["amount"]) - mirror)
    at_risk = [o for o in open_opps if o["opp_id"] in defective]
    at_risk_amount = sum(float(o["amount"]) for o in at_risk)
    unattributed = [o for o in open_opps
                    if not o["original_source"]
                    or (o["original_source"] == "outbound_sequence"
                        and not o["campaign_id"])]
    inactive_opps = [o for o in open_opps if o["owner"] in inactive]
    past_close = [o for o in open_opps
                  if date.fromisoformat(o["close_date"]) < AS_OF]
    weighted_sf = sum(float(o["weighted_amount"]) for o in open_opps)

    # People side exposure, HubSpot contacts as the capture record.
    # Dedupe by detection, first occurrence wins, same rule the
    # review queue uses. Not by generator id prefix.
    unique_contacts, seen_email, seen_person = [], set(), set()
    for contact in contacts:
        email = contact["email"].lower()
        person = (contact["first_name"].lower(),
                  contact["last_name"].lower(), contact["domain"].lower())
        if email in seen_email or person in seen_person:
            continue
        seen_email.add(email)
        seen_person.add(person)
        unique_contacts.append(contact)
    mql_plus = [c for c in unique_contacts
                if STAGE_RANK.get(c["lifecycle_stage"], 0) >= STAGE_RANK["mql"]]
    sql_plus = [c for c in unique_contacts
                if STAGE_RANK.get(c["lifecycle_stage"], 0) >= STAGE_RANK["sql"]]
    sla_expired = [c for c in mql_plus if c["sla_due"]
                   and date.fromisoformat(c["sla_due"]) < AS_OF]
    sla_breached = [c for c in sla_expired
                    if not c["first_touch_date"]
                    or date.fromisoformat(c["first_touch_date"])
                    > date.fromisoformat(c["sla_due"])]
    sla_untouched = [c for c in sla_breached if not c["first_touch_date"]]
    inactive_sql = [c for c in sql_plus if c["owner"] in inactive]
    # Opted out in sequence comes from reconciliation: consent conflict
    # records where a sequence is still attached on the HubSpot side.
    hs_by_id = {c["contact_id"]: c for c in contacts}
    optout_in_sequence = 0
    for conflict in result["people_conflicts"]:
        if conflict["rule"] == "opt_out_always_wins":
            contact = hs_by_id.get(conflict["record_id"], {})
            if contact.get("sequence_status") == "active":
                optout_in_sequence += 1

    mirror_defects = {"amount_mismatch", "stage_mismatch",
                      "missing_hubspot_mirror"}
    record_defects = {"past_close_date", "missing_attribution",
                      "inactive_opp_owner"}
    mirror_only = [o for o in at_risk
                   if set(defective[o["opp_id"]]) <= mirror_defects]
    record_fault = [o for o in at_risk
                    if set(defective[o["opp_id"]]) & record_defects]
    def _clears(action_defects):
        cleared = [o for o in at_risk
                   if set(defective[o["opp_id"]]) <= action_defects]
        return len(cleared), sum(float(o["amount"]) for o in cleared)
    forecast = {}
    for category in ("commit", "best_case", "pipeline"):
        pool = [o for o in open_opps if o.get("forecast_category", "pipeline") == category]
        risky = [o for o in pool if o["opp_id"] in defective]
        forecast[category] = {
            "opps": len(pool),
            "amount": sum(float(o["amount"]) for o in pool),
            "at_risk_amount": sum(float(o["amount"]) for o in risky),
            "weighted": sum(float(o["weighted_amount"]) for o in pool),
            "weighted_at_risk": sum(float(o["weighted_amount"]) for o in risky),
        }
    pipeline_by_signal = defaultdict(float)
    for opp in open_opps:
        if opp["original_source"] == "outbound_sequence":
            pipeline_by_signal[opp.get("signal_type") or "missing"] += float(opp["amount"])
    unpaired = result.get("unpaired_people", [])
    unpaired_sql = [c for c in unpaired
                    if STAGE_RANK.get(c["lifecycle_stage"], 0) >= STAGE_RANK["sql"]]
    funnel = Counter(c["lifecycle_stage"] for c in unique_contacts)
    pipeline_by_source = defaultdict(float)
    for opp in open_opps:
        pipeline_by_source[opp["original_source"] or "missing"] += float(opp["amount"])
    pipeline_by_segment = defaultdict(float)
    for opp in open_opps:
        pipeline_by_segment[opp["segment"]] += float(opp["amount"])
    review = result["review_queue"]

    return {
        "as_of": AS_OF.isoformat(),
        "open_opps": len(open_opps), "won_opps": len(won),
        "lost_opps": len(lost),
        "sf_open_pipeline": sf_open_total,
        "hs_open_pipeline": hs_open_total,
        "net_variance": hs_open_total - sf_open_total,
        "gross_variance": gross_variance,
        "weighted_pipeline": weighted_sf,
        "at_risk_opps": len(at_risk), "at_risk_amount": at_risk_amount,
        "at_risk_pct": _pct(at_risk_amount, sf_open_total),
        "unattributed_opps": len(unattributed),
        "unattributed_amount": sum(float(o["amount"]) for o in unattributed),
        "unattributed_pct": _pct(sum(float(o["amount"]) for o in unattributed),
                                 sf_open_total),
        "inactive_opp_count": len(inactive_opps),
        "inactive_opp_amount": sum(float(o["amount"]) for o in inactive_opps),
        "past_close_opps": len(past_close),
        "past_close_amount": sum(float(o["amount"]) for o in past_close),
        "defective_opps_total": len(defective),
        "mql_plus": len(mql_plus), "sql_plus": len(sql_plus),
        "sla_expired": len(sla_expired), "sla_breached": len(sla_breached),
        "sla_breach_pct": _pct(len(sla_breached), len(sla_expired)),
        "sla_untouched": len(sla_untouched),
        "inactive_sql_records": len(inactive_sql),
        "optout_in_sequence": optout_in_sequence,
        "funnel": dict(funnel),
        "pipeline_by_source": dict(sorted(pipeline_by_source.items(),
                                          key=lambda kv: -kv[1])),
        "pipeline_by_segment": dict(sorted(pipeline_by_segment.items(),
                                           key=lambda kv: -kv[1])),
        "review_items": len(review),
        "review_by_severity": dict(Counter(r["severity"] for r in review)),
        "conflicts_total": len(result["conflicts"]),
        "conflicts_auto": sum(1 for c in result["conflicts"]
                              if c["status"] == "auto"),
        "conflicts_review": sum(1 for c in result["conflicts"]
                                if c["status"] == "review"),
        "paired_people": result["paired_people"],
        "mirror_only_opps": len(mirror_only),
        "mirror_only_amount": sum(float(o["amount"]) for o in mirror_only),
        "record_fault_opps": len(record_fault),
        "record_fault_amount": sum(float(o["amount"]) for o in record_fault),
        "forecast": forecast,
        "pipeline_by_signal": dict(sorted(pipeline_by_signal.items(),
                                          key=lambda kv: -kv[1])),
        "clears_ownership_hygiene": _clears(
            {"inactive_opp_owner", "past_close_date"}),
        "clears_attribution": _clears({"missing_attribution"}),
        "clears_mirror_resync": _clears(mirror_defects),
        "unpaired_people": len(unpaired),
        "unpaired_sql_plus": len(unpaired_sql),
    }


def render(m):
    lines = [
        "# Commercial report: synthetic HubSpot and Salesforce estate",
        "",
        f"As of {m['as_of']}. Synthetic data only, generated with a fixed "
        "seed, no live system accessed, no client claim. Defect rates are "
        "planted to stress the rules, so the percentages show what the "
        "maths does, not what any real estate looks like.",
        "",
        "## The headline",
        "",
        f"Salesforce open pipeline is {_money(m['sf_open_pipeline'])} across "
        f"{m['open_opps']} open opportunities. "
        f"{_money(m['at_risk_amount'])} of it, {m['at_risk_pct']} percent, "
        f"sits on {m['at_risk_opps']} opportunities carrying at least one "
        "defect. That count was set by the generator allocation, not "
        "observed in a real estate. Split by where the fault lives: "
        f"{_money(m['mirror_only_amount'])} on {m['mirror_only_opps']} "
        "opportunities is mirror only, amount or stage disagreement or a "
        "missing HubSpot deal, where Salesforce is already the trusted "
        f"side. {_money(m['record_fault_amount'])} on "
        f"{m['record_fault_opps']} opportunities carries a fault on the "
        "Salesforce record itself, past close date, missing attribution "
        "or inactive owner. A CEO needs those separately, because the "
        "first is a sync fix and the second is a sales process fix.",
        "",
        f"HubSpot reports {_money(m['hs_open_pipeline'])} open. Net variance "
        f"against Salesforce is {_money(m['net_variance'])}."
        f" Gross absolute variance is {_money(m['gross_variance'])}. "
        "Net understates the mess, because errors in opposite "
        "directions cancel in the net figure.",
        "",
        "## Where the number cannot be trusted",
        "",
        "| Exposure | Records | Amount | Share of open pipeline |",
        "|---|---:|---:|---:|",
        f"| Pipeline at reporting risk | {m['at_risk_opps']} | "
        f"{_money(m['at_risk_amount'])} | {m['at_risk_pct']}% |",
        f"| Unattributed, no source or campaign | {m['unattributed_opps']} | "
        f"{_money(m['unattributed_amount'])} | {m['unattributed_pct']}% |",
        f"| Inactive owner | {m['inactive_opp_count']} | "
        f"{_money(m['inactive_opp_amount'])} | "
        f"{_pct(m['inactive_opp_amount'], m['sf_open_pipeline'])}% |",
        f"| Past close date, still open | {m['past_close_opps']} | "
        f"{_money(m['past_close_amount'])} | "
        f"{_pct(m['past_close_amount'], m['sf_open_pipeline'])}% |",
        "",
        f"Weighted pipeline on Salesforce stage probability is "
        f"{_money(m['weighted_pipeline'])}. It inherits every defect above, "
        "because probability multiplies a number that may be wrong.",
        "",
        "| Forecast category | Opportunities | Amount | At risk | Weighted | Weighted at risk |",
        "|---|---:|---:|---:|---:|---:|",
        *[f"| {name} | {f['opps']} | {_money(f['amount'])} | "
          f"{_money(f['at_risk_amount'])} | {_money(f['weighted'])} | "
          f"{_money(f['weighted_at_risk'])} |"
          for name, f in m["forecast"].items()],
        "",
        "## Leakage exposure, counted not priced",
        "",
        f"- {m['sla_breached']} of {m['sla_expired']} MQL or later records past their SLA "
        f"date had no first touch in time, a {m['sla_breach_pct']} percent "
        f"breach rate. {m['sla_untouched']} were never touched at all.",
        f"- {m['inactive_sql_records']} SQL or later records sit with "
        "inactive owners. Qualified demand with nobody working it.",
        f"- {m['optout_in_sequence']} opted out contacts were still actively "
        "enrolled in an outbound sequence. Enrolment status is a field, "
        "not an inference from attribution history. Those records are "
        "P1 in the review queue.",
        "",
        "No lost revenue figure is attached to these counts. Pricing "
        "leakage needs a win rate and a cycle length from a real estate. "
        "The synthetic win rate here is meaningless by construction. "
        "Inventing one here would be the exact failure this repo exists "
        "to catch.",
        "",
        "## Reconciliation outcome",
        "",
        f"{m['paired_people']} paired people compared field by field. "
        f"{m['conflicts_total']} field conflicts found, "
        f"{m['conflicts_auto']} auto resolved by rule, "
        f"{m['conflicts_review']} sent to human review with no write. "
        f"The full review queue is {m['review_items']} items "
        f"({m['review_by_severity'].get('P1', 0)} P1 consent, identity and duplicates, "
        f"{m['review_by_severity'].get('P2', 0)} P2 pipeline and ownership, "
        f"{m['review_by_severity'].get('P3', 0)} P3 hygiene), each with a "
        "queue owner and due date in outputs/review_queue.csv.",
        "",
        "## Funnel and pipeline shape",
        "",
        "Contacts by lifecycle stage, duplicates excluded: " +
        ", ".join(f"{k} {m['funnel'].get(k, 0)}" for k in ["subscriber", "lead", "mql", "sql", "opportunity", "customer", "evangelist"]) + ".",
        "",
        "Open pipeline by source: " +
        ", ".join(f"{k} {_money(v)}" for k, v in m["pipeline_by_source"].items()) + ".",
        "",
        "Outbound open pipeline by buying signal: " +
        ", ".join(f"{k} {_money(v)}" for k, v in m["pipeline_by_signal"].items()) + ".",
        "",
        f"Sync coverage: {m['unpaired_people']} HubSpot people have no "
        f"Salesforce record yet, {m['unpaired_sql_plus']} of them SQL or "
        "later. In this estate that is the unmigrated cohort, reported "
        "as coverage exposure, not queued as defects. In a live estate "
        "that number needs an agreed inclusion rule behind it.",
        "",
        "Open pipeline by segment: " +
        ", ".join(f"{k} {_money(v)}" for k, v in m["pipeline_by_segment"].items()) + ".",
        "",
        "## What I would do Monday",
        "",
        "1. RevOps oncall clears the P1 queue first: "
        f"{m['optout_in_sequence']} opt-outs still enrolled in sequences, "
        "duplicate people, wrong account links. Consent and identity "
        "errors compound silently and cannot be fixed by a sync.",
        "2. Fix the mirror sync. Resyncing amount, stage and missing "
        f"deals fully clears {_money(m['clears_mirror_resync'][1])} of "
        f"reporting risk on {m['clears_mirror_resync'][0]} opportunities, "
        "because Salesforce is already trusted there. That is the "
        "largest single reduction available and it needs no sales time.",
        "3. Run a Salesforce record cleanup sprint on the "
        f"{m['record_fault_opps']} record fault opportunities: reassign "
        "inactive owners, re-date or close past close deals, review "
        "missing attribution. Be honest about the maths: defects "
        "cluster, so ownership and close date fixes alone fully clear "
        f"only {m['clears_ownership_hygiene'][0]} opportunities, "
        f"{_money(m['clears_ownership_hygiene'][1])}. The rest need "
        "record by record decisions, and new outbound creation gets "
        "blocked without campaign and signal fields so the queue stops "
        "refilling.",
        "",
        "## Limits",
        "",
        "Synthetic estate, planted defect rates, illustrative scoring "
        "weights, single currency, date level SLA in the export where "
        "production needs business hour clocks per region. The rules and "
        "the maths are the artefact. The percentages are not a benchmark.",
        "",
    ]
    return "\n".join(lines)


def main():
    result = run()
    write_outputs(result)
    metrics = compute(result)
    report = render(metrics)
    (HERE / "REPORT.md").write_text(report, encoding="utf-8")
    print(report)
    print("Wrote REPORT.md, outputs/conflict_log.csv, outputs/review_queue.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
