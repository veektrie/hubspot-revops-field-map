"""Conflict resolution for the HubSpot to Salesforce field map. Dummy.

Every conflict rule named in field_map.py is implemented here, so the
spec is executable, not a wiki page two teams interpret differently.
resolve() takes the HubSpot value, the Salesforce value, and context,
and returns (winning_value, rule_applied, explanation).

Universal rules, applied before any field rule:
1. Empty never overwrites non-empty. A blank from a partial sync is
   missing data, not an instruction to delete.
2. Equal values are not a conflict.
3. An opt-out beats everything, including a fresher opted_in. Consent
   is a safety field. Re-subscription needs a new explicit capture,
   not a sync race.
"""

from field_map import FIELD_BY_KEY, STAGE_RANK


def _empty(value):
    return value is None or str(value).strip() == ""


def resolve(field_key, hubspot_value, salesforce_value, context=None):
    """Return (value, rule, explanation) for one field on one record.

    context keys, all optional: lifecycle_stage, hubspot_updated_at,
    salesforce_updated_at (ISO strings, compared lexically), enriched
    dates per side, email verification per side.
    """
    context = context or {}
    spec = FIELD_BY_KEY[field_key]
    hs, sf = hubspot_value, salesforce_value

    if _empty(hs) and _empty(sf):
        return "", "both_empty", "no value on either side"
    if _empty(hs):
        return sf, "empty_never_overwrites", "HubSpot blank, Salesforce value kept"
    if _empty(sf):
        return hs, "empty_never_overwrites", "Salesforce blank, HubSpot value kept"
    if str(hs).strip() == str(sf).strip():
        return hs, "values_agree", "both systems already agree"

    rule = spec.conflict

    if rule == "opt_out_always_wins":
        if "opted_out" in (hs, sf):
            return "opted_out", rule, "suppression beats timestamps and source of truth"
        return hs, rule, "HubSpot owns consent capture"

    if rule == "id_pair_immutable":
        # Two different external ids for one record means a bad merge
        # or a duplicated record. Never auto resolve: surface it.
        return hs, rule, "id mismatch needs human review, keeping HubSpot id, flag record"

    if rule == "verified_email_wins":
        hs_ok = context.get("hubspot_email_verification") == "valid"
        sf_ok = context.get("salesforce_email_verification") == "valid"
        if hs_ok and not sf_ok:
            return hs, rule, "only the HubSpot email is verified valid"
        if sf_ok and not hs_ok:
            return sf, rule, "only the Salesforce email is verified valid"
        return hs, rule, "both or neither verified, HubSpot capture wins, flag for review"

    if rule == "furthest_forward_wins":
        # Lifecycle and lead status: the record is as far along as the
        # furthest system says. A stale sync must not demote an SQL
        # back to MQL in reporting.
        if field_key == "lifecycle_stage":
            winner = hs if STAGE_RANK.get(hs, -1) >= STAGE_RANK.get(sf, -1) else sf
            return winner, rule, "furthest lifecycle stage wins, demotion needs a recycle"
        order = ["new", "working", "nurture", "qualified", "converted", "disqualified"]
        winner = hs if order.index(hs) >= order.index(sf) else sf
        return winner, rule, "furthest sales working status wins"

    if rule == "first_value_wins":
        # Attribution and stage timestamps: first touch is history.
        # Later values are usually a re-import overwriting origin.
        return hs, rule, "first captured value is history, later writes ignored"

    if rule == "derived_field_recompute":
        return hs, rule, "derived in HubSpot from source fields, Salesforce copy is read only"

    if rule == "freshest_enrichment_wins":
        hs_date = context.get("hubspot_enriched_date", "")
        sf_date = context.get("salesforce_enriched_date", "")
        if sf_date > hs_date:
            return sf, rule, "Salesforce side carries fresher enrichment"
        return hs, rule, "HubSpot side carries fresher or equal enrichment"

    if rule == "owner_after_sql_salesforce":
        stage = context.get("lifecycle_stage", "")
        if STAGE_RANK.get(stage, 0) >= STAGE_RANK["sql"]:
            return sf, rule, "sales owns the record from SQL, Salesforce owner wins"
        return hs, rule, "before SQL, HubSpot routing pool owns the record"

    if rule == "salesforce_wins":
        return sf, rule, "Salesforce is source of truth for this field"
    if rule == "hubspot_wins":
        return hs, rule, "HubSpot is source of truth for this field"
    if rule == "non_empty_wins":
        # Both non-empty and different, no stronger rule: last write
        # wins, and the loser is logged by the caller.
        if context.get("salesforce_updated_at", "") > context.get("hubspot_updated_at", ""):
            return sf, "last_write_wins", "both present, Salesforce write is fresher"
        return hs, "last_write_wins", "both present, HubSpot write is fresher or equal"

    return hs, "unhandled_rule", f"rule {rule} not implemented, failing safe to HubSpot"


def sync_plan():
    """Summarise the map by direction, for review before go live.

    A healthy map is mostly one way traffic. If bidirectional is the
    biggest bucket, the design is a conflict generator.
    """
    from field_map import FIELD_MAP
    plan = {}
    for spec in FIELD_MAP:
        plan.setdefault(spec.direction, []).append(spec.key)
    return plan
