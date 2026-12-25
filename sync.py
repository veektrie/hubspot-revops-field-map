"""Conflict resolution for the HubSpot to Salesforce field map. Synthetic.

Every conflict rule named in field_map.py is implemented here, so the
spec is executable, not a wiki page two teams interpret differently.

resolve_detailed() returns a Resolution: the canonical value, a status
(auto or review), the rule applied, a plain explanation, which system
gets written, and a severity for the review queue. resolve() keeps the
original (value, rule, explanation) tuple for simple callers.

Design positions, in the order they are applied:
1. Consent is a safety field. An opt-out beats everything, in any
   spelling either system produces. Unknown consent values go to
   review, never to a guess.
2. Identity is never auto resolved. Two different external ids for one
   record means a bad merge or a duplicate. Status review, no write.
3. Direction is a guard rail. A blank or stale mirror never writes
   against the field direction into the source of truth.
4. Empty never overwrites non-empty, inside the direction guard.
5. A documented recycle is a real demotion. Furthest forward wins only
   when there is no recycle reason with a newer timestamp. An
   undocumented demotion goes to review instead of being silently
   reversed or silently accepted.
6. First value wins means earliest capture, not whichever system the
   code happened to read first. Dates compare as dates. Attribution
   compares capture timestamps, then source of truth.
7. Derived fields are recomputed from source fields when the context
   carries them. Returning the HubSpot copy is not recomputation.
8. Unknown rules and unknown picklist values fail closed to review.
   Defaulting to HubSpot is how a spec bug becomes silent data loss.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone

from field_map import (
    COUNTRY_TO_REGION, FIELD_BY_KEY, RECYCLE_TRANSITIONS,
    SEGMENT_BY_EMPLOYEE_BAND, STAGE_PROBABILITY, STAGE_RANK,
)

CONSENT_ALIASES = {
    "opted_out": "opted_out", "optout": "opted_out", "opt_out": "opted_out",
    "unsubscribed": "opted_out", "do_not_email": "opted_out",
    "opted_in": "opted_in", "optin": "opted_in", "opt_in": "opted_in",
    "subscribed": "opted_in",
    "legitimate_interest": "legitimate_interest",
    "unknown": "unknown",
}
SF_STATUS_ORDER = ["new", "working", "nurture", "qualified", "converted"]
DATE_FIELDS = {
    "mql_date", "sql_date", "opp_created_date", "first_touch_date",
    "signal_date", "converted_date", "close_date", "sla_due",
    "enriched_date", "last_synced_at", "last_activity_date",
    "next_step_date",
}


@dataclass(frozen=True)
class Resolution:
    value: str
    status: str          # auto or review
    rule: str
    explanation: str
    write_target: str    # hubspot, salesforce, both, none
    severity: str = "P3"  # queue severity when status is review


def _empty(value):
    return value is None or str(value).strip() == ""


def _norm(value):
    return "" if value is None else str(value).strip()


def _parse_moment(value):
    """Parse an ISO date or datetime to an aware datetime, or None."""
    text = _norm(value)
    if not text:
        return None
    try:
        return datetime.combine(date.fromisoformat(text), datetime.min.time(),
                                tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def normalise_consent(value):
    key = _norm(value).lower().replace(" ", "_").replace("-", "_")
    return CONSENT_ALIASES.get(key)


def _write_target(spec, winner_side):
    """Which system receives the write, respecting field direction."""
    if spec.direction == "hs_only":
        return "none" if winner_side == "salesforce" else "hubspot"
    if spec.direction == "sf_only":
        return "none" if winner_side == "hubspot" else "salesforce"
    return "salesforce" if winner_side == "hubspot" else "hubspot"


def _auto(spec, value, rule, explanation, winner_side):
    return Resolution(str(value), "auto", rule, explanation,
                      _write_target(spec, winner_side))


def _review(rule, explanation, severity="P2", value=""):
    return Resolution(value, "review", rule, explanation, "none", severity)


def resolve_detailed(field_key, hubspot_value, salesforce_value, context=None):
    """Resolve one field conflict. Context keys are all optional.

    lifecycle_stage, recycle_reason, disqualified_reason,
    hubspot_updated_at, salesforce_updated_at, hubspot_captured_at,
    salesforce_captured_at, hubspot_enriched_date,
    salesforce_enriched_date, hubspot_email_verification,
    salesforce_email_verification, employee_band, country, opp_amount,
    probability, deal_stage_hs, recomputed_score.
    """
    context = context or {}
    spec = FIELD_BY_KEY[field_key]
    hs, sf = _norm(hubspot_value), _norm(salesforce_value)
    rule = spec.conflict

    # Consent first, before blank and equality shortcuts, because a
    # blank on one side must not erase an opt-out on the other.
    if rule == "opt_out_always_wins":
        hs_c, sf_c = normalise_consent(hs), normalise_consent(sf)
        if (hs and hs_c is None) or (sf and sf_c is None):
            return _review(rule, "unknown consent value, human review, "
                           "no send eligibility change", "P1")
        if "opted_out" in (hs_c, sf_c):
            return Resolution("opted_out", "auto", rule,
                              "suppression beats timestamps and source of truth",
                              "both", "P1")
        if hs_c and sf_c and hs_c != sf_c:
            if hs_c == "unknown" or sf_c == "unknown":
                known, side = (sf_c, "salesforce") if hs_c == "unknown" \
                    else (hs_c, "hubspot")
                return _auto(spec, known, rule,
                             "unknown is absence of a consent basis, not a "
                             "value that overwrites a known basis", side)
            return _auto(spec, hs_c, rule,
                         "HubSpot owns consent capture", "hubspot")
        winner = hs_c or sf_c or ""
        return Resolution(winner, "auto", rule,
                          "consent values agree or one side blank",
                          "both" if winner else "none")

    if _empty(hs) and _empty(sf):
        return Resolution("", "auto", "both_empty",
                          "no value on either side", "none")
    if _empty(hs) or _empty(sf):
        present, side = (sf, "salesforce") if _empty(hs) else (hs, "hubspot")
        # Direction guard: a mirror value must not be written back into
        # an empty source of truth. That is a missing master record,
        # not a sync. Enrichment owned fields are the stated exception:
        # the vendor stamp, not the system, is the authority.
        if spec.source_of_truth != "enrichment":
            if spec.direction == "sf_to_hs" and side == "hubspot":
                return _review("direction_guard",
                               "Salesforce source of truth is blank, HubSpot mirror "
                               "must not write back, review the master record")
            if spec.direction == "hs_to_sf" and side == "salesforce":
                return _review("direction_guard",
                               "HubSpot source of truth is blank, Salesforce mirror "
                               "must not write back, review the master record")
        return _auto(spec, present, "empty_never_overwrites",
                     f"{'HubSpot' if _empty(hs) else 'Salesforce'} blank, "
                     "present value kept", side)
    if hs == sf:
        return Resolution(hs, "auto", "values_agree",
                          "both systems already agree", "none")

    if rule == "id_pair_immutable":
        return _review(rule, "id mismatch needs human review, no write, "
                       "flag record for merge audit", "P1")

    if rule == "verified_email_wins":
        hs_ok = context.get("hubspot_email_verification") == "valid"
        sf_ok = context.get("salesforce_email_verification") == "valid"
        if hs_ok and not sf_ok:
            return _auto(spec, hs, rule,
                         "only the HubSpot email is verified valid", "hubspot")
        if sf_ok and not hs_ok:
            return _auto(spec, sf, rule,
                         "only the Salesforce email is verified valid", "salesforce")
        return _review(rule, "both or neither email verified, human review, "
                       "a wrong pick splits engagement history", "P1")

    if rule == "furthest_forward_wins":
        if field_key == "lifecycle_stage":
            if hs not in STAGE_RANK or sf not in STAGE_RANK:
                return _review(rule, "unknown lifecycle stage value, human review")
            lower, higher = (hs, sf) if STAGE_RANK[hs] < STAGE_RANK[sf] else (sf, hs)
            lower_side = "hubspot" if lower == hs else "salesforce"
            higher_side = "salesforce" if lower_side == "hubspot" else "hubspot"
            lower_at = _parse_moment(context.get(f"{lower_side}_updated_at"))
            higher_at = _parse_moment(context.get(f"{higher_side}_updated_at"))
            if lower_at and higher_at and lower_at > higher_at:
                if (higher, lower) in RECYCLE_TRANSITIONS and \
                        context.get("recycle_reason"):
                    return _auto(spec, lower, "documented_recycle",
                                 "recycle with reason and newer timestamp, "
                                 "demotion is the truth", lower_side)
                return _review("undocumented_demotion",
                               "newer record demotes the lifecycle outside a "
                               "documented recycle, human review before "
                               "reporting moves")
            winner, side = (hs, "hubspot") if STAGE_RANK[hs] >= STAGE_RANK[sf] \
                else (sf, "salesforce")
            return _auto(spec, winner, rule,
                         "furthest lifecycle stage wins, stale sync must not demote",
                         side)
        # Salesforce working status. Disqualified and nurture are
        # terminal or paused states, not ranks above converted.
        for value in (hs, sf):
            if value not in SF_STATUS_ORDER and value != "disqualified":
                return _review(rule, f"unknown Salesforce status {value!r}, human review")
        if "disqualified" in (hs, sf):
            other = sf if hs == "disqualified" else hs
            if other == "converted":
                return _review(rule, "disqualified against converted, human review, "
                               "one system closed a record the other converted")
            if context.get("disqualified_reason"):
                side = "hubspot" if hs == "disqualified" else "salesforce"
                return _auto(spec, "disqualified", rule,
                             "disqualified with reason wins over working states", side)
            return _review(rule, "disqualified without reason, human review")
        if set((hs, sf)) == {"nurture", "working"}:
            hs_at = _parse_moment(context.get("hubspot_updated_at"))
            sf_at = _parse_moment(context.get("salesforce_updated_at"))
            if hs_at and sf_at and hs_at != sf_at:
                side = "hubspot" if hs_at > sf_at else "salesforce"
                return _auto(spec, hs if side == "hubspot" else sf, rule,
                             "nurture versus working is a timing question, "
                             "newer status wins", side)
            return _review(rule, "nurture versus working with no usable "
                           "timestamps, review")
        winner, side = (hs, "hubspot") if SF_STATUS_ORDER.index(hs) >= \
            SF_STATUS_ORDER.index(sf) else (sf, "salesforce")
        return _auto(spec, winner, rule,
                     "furthest sales working status wins", side)

    if rule == "first_value_wins":
        if field_key in DATE_FIELDS:
            hs_d, sf_d = _parse_moment(hs), _parse_moment(sf)
            if hs_d is None or sf_d is None:
                return _review(rule, "unparseable date in a first value field, "
                               "human review, velocity reporting is at stake")
            if hs_d == sf_d:
                return Resolution(hs, "auto", rule, "same date both sides", "none")
            side = "hubspot" if hs_d < sf_d else "salesforce"
            if (spec.direction == "sf_to_hs" and side == "hubspot") or \
                    (spec.direction == "hs_to_sf" and side == "salesforce"):
                return _review("direction_guard",
                               "earliest value sits in the mirror system, "
                               "master record discrepancy, review instead of "
                               "writing against field direction")
            return _auto(spec, hs if side == "hubspot" else sf, rule,
                         "earliest stage date is history, later value is a "
                         "backfill or re-import", side)
        hs_at = _parse_moment(context.get("hubspot_captured_at"))
        sf_at = _parse_moment(context.get("salesforce_captured_at"))
        if hs_at and sf_at and hs_at != sf_at:
            side = "hubspot" if hs_at < sf_at else "salesforce"
            return _auto(spec, hs if side == "hubspot" else sf, rule,
                         "earliest capture is the original, later write is "
                         "usually a re-import overwriting origin", side)
        if spec.source_of_truth == "salesforce":
            return _auto(spec, sf, rule,
                         "no capture stamps, source of truth holds the first value",
                         "salesforce")
        if spec.source_of_truth in ("hubspot", "sequencer"):
            return _auto(spec, hs, rule,
                         "no capture stamps, capture system holds the first value",
                         "hubspot")
        return _review(rule, "first value field with no capture stamps and no "
                       "clear source of truth, human review")

    if rule == "derived_field_recompute":
        derived = None
        if field_key == "segment" and context.get("employee_band") in SEGMENT_BY_EMPLOYEE_BAND:
            derived = SEGMENT_BY_EMPLOYEE_BAND[context["employee_band"]]
        elif field_key == "region" and context.get("country") in COUNTRY_TO_REGION:
            derived = COUNTRY_TO_REGION[context["country"]]
        elif field_key == "weighted_amount":
            try:
                derived = str(round(float(context["opp_amount"]) *
                                    float(context["probability"]) / 100.0, 2))
            except (KeyError, TypeError, ValueError):
                derived = None
        elif field_key in ("lead_score", "account_score") and "recomputed_score" in context:
            derived = str(context["recomputed_score"])
        elif field_key == "probability" and context.get("deal_stage_hs"):
            prob = STAGE_PROBABILITY.get(context["deal_stage_hs"])
            derived = str(prob) if prob is not None else None
        if derived is None:
            return _review(rule, "derived field with no source values in context, "
                           "recompute at source, do not copy either side")
        target = {"segment": "both", "region": "both",
                  "lead_score": "hubspot", "account_score": "hubspot",
                  "probability": "salesforce",
                  "weighted_amount": "salesforce"}.get(field_key, "both")
        return Resolution(str(derived), "auto", rule,
                          "recomputed from source fields at the owning "
                          "system, stored copies are read only mirrors",
                          target)

    if rule == "freshest_enrichment_wins":
        hs_at = _parse_moment(context.get("hubspot_enriched_date"))
        sf_at = _parse_moment(context.get("salesforce_enriched_date"))
        if hs_at is None and sf_at is None:
            return _review(rule, "enrichment conflict with no vendor stamps, "
                           "human review, freshness is the whole rule")
        if sf_at and (hs_at is None or sf_at > hs_at):
            return _auto(spec, sf, rule,
                         "Salesforce side carries fresher vendor enrichment",
                         "salesforce")
        return _auto(spec, hs, rule,
                     "HubSpot side carries fresher or equal vendor enrichment",
                     "hubspot")

    if rule == "owner_after_sql_salesforce":
        stage = context.get("lifecycle_stage", "")
        if STAGE_RANK.get(stage, 0) >= STAGE_RANK["sql"]:
            return _auto(spec, sf, rule,
                         "sales owns the record from SQL, Salesforce owner wins",
                         "salesforce")
        return _auto(spec, hs, rule,
                     "before SQL, HubSpot routing pool owns the record", "hubspot")

    if rule == "latest_activity_wins":
        hs_at, sf_at = _parse_moment(hs), _parse_moment(sf)
        if hs_at is None or sf_at is None:
            return _review(rule, "unparseable activity date, human review")
        side = "hubspot" if hs_at > sf_at else "salesforce"
        return _auto(spec, hs if side == "hubspot" else sf, rule,
                     "latest activity wins, stalled detection needs the "
                     "freshest touch", side)

    if rule == "salesforce_wins":
        return _auto(spec, sf, rule,
                     "Salesforce is source of truth for this field", "salesforce")
    if rule == "hubspot_wins":
        return _auto(spec, hs, rule,
                     "HubSpot is source of truth for this field", "hubspot")
    if rule == "non_empty_wins":
        hs_at = _parse_moment(context.get("hubspot_updated_at"))
        sf_at = _parse_moment(context.get("salesforce_updated_at"))
        if hs_at and sf_at and hs_at != sf_at:
            side = "hubspot" if hs_at > sf_at else "salesforce"
            return _auto(spec, hs if side == "hubspot" else sf, "last_write_wins",
                         "both present, fresher write wins, loser logged by caller",
                         side)
        return _review(rule, "both present and different with no usable "
                       "timestamps, human review instead of a coin flip")

    return _review("unhandled_rule",
                   f"rule {rule} not implemented, failing closed to review, "
                   "no write in either direction", "P1")


def resolve(field_key, hubspot_value, salesforce_value, context=None):
    """Backward compatible tuple: (value, rule, explanation)."""
    result = resolve_detailed(field_key, hubspot_value, salesforce_value, context)
    return result.value, result.rule, result.explanation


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
