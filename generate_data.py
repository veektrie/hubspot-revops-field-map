"""Deterministic synthetic CRM dataset generator. No real people, no real
companies, no live system. Every domain is .invalid.

Why synthetic at this volume: a 32 row export can show that a rule
exists. It cannot show what the rule does to a pipeline number. This
generator builds a paired HubSpot and Salesforce estate at a scale a
RevOps team would recognise, plants a known number of defects, and
writes a manifest of what was planted. Reconciliation then has to find
them without reading the manifest. Catching planted faults does not
prove real world accuracy, and the report says so. It proves the rules
are executable and the commercial maths is wired to the same records.

Estate, fixed seed, as of 2026-12-24:
- 400 HubSpot companies, 420 Salesforce accounts (20 duplicate domains)
- 2,460 HubSpot contacts (2,400 people plus 60 duplicates)
- 1,660 Salesforce people (1,620 paired by crosswalk, 40 Salesforce only)
- 360 Salesforce opportunities (200 open, 70 won, 90 lost)
- 348 HubSpot deals (12 open opportunities have no mirror)
- 24 owners (20 active, 4 inactive)
- 420 planted people conflicts across the 1,620 paired records
- 144 planted opportunity defect instances, clustered on 91 records,
  because bad records cluster in real estates too
"""

import csv
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from field_map import (
    ACCOUNT_SCORE_RULES, COUNTRY_TO_REGION, DEAL_STAGE_TO_SF,
    LEAD_SCORE_RULES, LIFECYCLE_TO_SF_STATUS, ROUTING,
    SEGMENT_BY_EMPLOYEE_BAND, STAGE_PROBABILITY, STAGE_RANK,
)

HERE = Path(__file__).parent
DATA = HERE / "data"
SEED = 20261225
AS_OF = date(2026, 12, 24)

FIRST = ["Maya", "Jordan", "Priya", "Tom", "Aisha", "Lucas", "Nina", "Omar",
         "Elena", "Sam", "Grace", "Felix", "Ivy", "Noah", "Zara", "Ben",
         "Lena", "Kofi", "Ruth", "Hugo"]
LAST = ["Demo", "Sample", "Fixture", "Example", "Placeholder", "Testcase",
        "Synthetic", "Mock", "Fictional", "Illustrative"]
TITLES = [("VP Growth", "vp"), ("Head of Marketing", "director"),
          ("Growth Lead", "manager"), ("CMO", "c_level"),
          ("Founder", "founder"), ("RevOps Manager", "manager"),
          ("VP Sales", "vp"), ("Marketing Director", "director")]
INDUSTRIES = ["saas", "fintech", "payments", "healthcare", "retail",
              "manufacturing", "other"]
BANDS = ["1_10", "11_50", "51_200", "201_1000", "1001_5000", "5000_plus"]
BAND_WEIGHTS = [8, 22, 34, 22, 10, 4]
COUNTRIES = (["United Kingdom"] * 22 + ["Germany"] * 8 + ["France"] * 7 +
             ["Netherlands"] * 5 + ["Nigeria"] * 4 + ["South Africa"] * 3 +
             ["United States"] * 30 + ["Canada"] * 6 + ["Brazil"] * 4 +
             ["Mexico"] * 3 + ["India"] * 8 + ["Singapore"] * 5 +
             ["Australia"] * 4 + ["Japan"] * 3)
SOURCES = (["outbound_sequence"] * 45 + ["content_download"] * 15 +
           ["demo_request"] * 12 + ["webinar"] * 8 +
           ["partner_referral"] * 7 + ["organic_search"] * 6 +
           ["paid_search"] * 5 + ["event"] * 2)
SIGNALS = ["hiring_sdr", "funding", "expansion", "leadership_change",
           "tech_adoption", "intent_surge"]
STAGES = (["subscriber"] * 10 + ["lead"] * 20 + ["mql"] * 28 +
          ["sql"] * 18 + ["opportunity"] * 12 + ["customer"] * 10 +
          ["evangelist"] * 2)
PREVIOUS = {"subscriber": "", "lead": "subscriber", "mql": "lead",
            "sql": "mql", "opportunity": "sql", "customer": "opportunity",
            "evangelist": "customer"}

# People conflict plan: category, count, expected status.
PEOPLE_CONFLICTS = [
    ("opt_out_mismatch", 40, "auto"),
    ("sf_lifecycle_ahead", 40, "auto"),
    ("documented_recycle", 30, "auto"),
    ("undocumented_demotion", 20, "review"),
    ("owner_differs_after_sql", 40, "auto"),
    ("inactive_owner", 20, "review"),
    ("original_source_overwritten", 40, "auto"),
    ("sql_date_differs", 30, "auto"),
    ("enrichment_differs", 50, "auto"),
    ("email_verified_winner", 30, "auto"),
    ("email_no_clear_winner", 10, "review"),
    ("wrong_account_link", 20, "review"),
    ("segment_region_drift", 30, "auto"),
    ("blank_one_side", 20, "auto"),
]
CONFLICT_FIELD = {
    "opt_out_mismatch": "consent_status",
    "sf_lifecycle_ahead": "lifecycle_stage",
    "documented_recycle": "lifecycle_stage",
    "undocumented_demotion": "lifecycle_stage",
    "owner_differs_after_sql": "owner",
    "inactive_owner": "owner",
    "original_source_overwritten": "original_source",
    "sql_date_differs": "sql_date",
    "enrichment_differs": "job_title_or_industry",
    "email_verified_winner": "email",
    "email_no_clear_winner": "email",
    "wrong_account_link": "sf_account_id",
    "segment_region_drift": "segment_or_region",
    "blank_one_side": "job_title",
}


def _d(value):
    return value.isoformat() if value else ""


def build_owners(rng):
    owners = []
    regions = ["EMEA", "AMER", "APAC", "LATAM"]
    for i in range(1, 25):
        owners.append({
            "owner_key": f"owner_{i:02d}",
            "hs_owner_id": f"hsown_{1000 + i}",
            "sf_owner_id": f"005synth{i:03d}",
            "display_name": f"Synthetic Owner {i:02d}",
            "team": "sales" if i % 3 else "revops",
            "region": regions[(i - 1) % 4],
            "active": "1" if i <= 20 else "0",
            "capacity_accounts": str(rng.choice([40, 55, 70, 90])),
        })
    return owners


def build_companies(rng):
    companies, accounts = [], []
    for i in range(1, 401):
        country = rng.choice(COUNTRIES)
        region = COUNTRY_TO_REGION[country]
        band = rng.choices(BANDS, weights=BAND_WEIGHTS)[0]
        segment = SEGMENT_BY_EMPLOYEE_BAND[band]
        domain = f"acct{i:03d}.invalid"
        company = {
            "hs_company_id": f"hsco_{i:04d}",
            "company": f"Synthetic Account {i:03d}",
            "domain": domain,
            "industry": rng.choice(INDUSTRIES),
            "employee_band": band,
            "segment": segment,
            "country": country,
            "region": region,
            "account_tier": ("tier_1" if segment == "enterprise" else
                             "tier_2" if segment == "mid-market" else "tier_3"),
        }
        companies.append(company)
        accounts.append({
            "sf_account_id": f"001synth{i:04d}",
            "hs_company_id": company["hs_company_id"],
            "company": company["company"],
            "domain": domain,
            "industry": company["industry"],
            "employee_band": band,
            "segment": segment,
            "country": country,
            "region": region,
            "territory": f"{region.lower()}_{segment}",
            "parent_sf_account_id": "",
        })
    # 20 duplicate Salesforce accounts: same domain, no crosswalk.
    for j in range(20):
        base = dict(accounts[j * 7])
        base["sf_account_id"] = f"001synthdup{j + 1:02d}"
        base["hs_company_id"] = ""
        base["company"] = base["company"] + " (duplicate)"
        accounts.append(base)
    return companies, accounts


def _scores(rng, stage, source):
    flags = {k: "0" for k in list(LEAD_SCORE_RULES) + list(ACCOUNT_SCORE_RULES)}
    if STAGE_RANK[stage] >= STAGE_RANK["mql"]:
        flags["demo_request"] = rng.choice(["0", "1", "1"])
        flags["pricing_page_view"] = rng.choice(["0", "1"])
        flags["content_download"] = rng.choice(["0", "1"])
        flags["webinar_attended"] = rng.choice(["0", "1"])
        if source == "outbound_sequence":
            flags["sequence_reply_positive"] = rng.choice(["0", "1", "1"])
    elif stage == "lead":
        flags["content_download"] = rng.choice(["0", "1"])
        flags["webinar_attended"] = rng.choice(["0", "1"])
    flags["icp_industry"] = rng.choice(["0", "1", "1", "1"])
    flags["core_size_band"] = rng.choice(["0", "1", "1"])
    flags["senior_title"] = rng.choice(["0", "1", "1"])
    flags["active_signal"] = "1" if source == "outbound_sequence" else rng.choice(["0", "1"])
    if STAGE_RANK[stage] >= STAGE_RANK["mql"]:
        # An MQL that fails the dual threshold is a validator failure,
        # not a funnel stage. Top up flags until both thresholds pass.
        for key in ("demo_request", "pricing_page_view",
                    "sequence_reply_positive", "webinar_attended",
                    "content_download"):
            if sum(p for k, p in LEAD_SCORE_RULES.items()
                   if flags[k] == "1") >= 50:
                break
            flags[key] = "1"
        for key in ("icp_industry", "core_size_band", "senior_title",
                    "active_signal"):
            if sum(p for k, p in ACCOUNT_SCORE_RULES.items()
                   if flags[k] == "1") >= 60:
                break
            flags[key] = "1"
    lead = sum(p for k, p in LEAD_SCORE_RULES.items() if flags[k] == "1")
    account = sum(p for k, p in ACCOUNT_SCORE_RULES.items() if flags[k] == "1")
    return flags, lead, account


def build_people(rng, companies, accounts, owners):
    account_by_company = {a["hs_company_id"]: a for a in accounts
                          if a["hs_company_id"]}
    active_by_region = {}
    for owner in owners:
        if owner["active"] == "1":
            active_by_region.setdefault(owner["region"], []).append(owner["owner_key"])
    contacts = []
    seq = 0
    for company in companies:
        first_names = rng.sample(FIRST, 6)
        for slot in range(6):
            seq += 1
            stage = rng.choice(STAGES)
            source = rng.choice(SOURCES)
            title, seniority = rng.choice(TITLES)
            first, last = first_names[slot], rng.choice(LAST)
            created = AS_OF - timedelta(days=rng.randint(120, 300))
            mql_date = min(created + timedelta(days=rng.randint(5, 60)),
                           AS_OF - timedelta(days=45)) \
                if STAGE_RANK[stage] >= 2 else None
            sql_date = min(mql_date + timedelta(days=rng.randint(2, 30)),
                           AS_OF - timedelta(days=15)) \
                if mql_date and STAGE_RANK[stage] >= 3 else None
            opp_date = min(sql_date + timedelta(days=rng.randint(3, 30)),
                           AS_OF - timedelta(days=2)) \
                if sql_date and STAGE_RANK[stage] >= 4 else None
            # Date level SLA from the routing spec: enterprise same
            # day, mid-market next day, SMB two days. Production uses
            # business hour clocks, the export carries dates.
            sla_days = {"enterprise": 0, "mid-market": 1, "smb": 2}[
                company["segment"]]
            sla_due = mql_date + timedelta(days=sla_days) if mql_date else None
            first_touch = None
            if mql_date:
                roll = rng.random()
                if roll < 0.88:
                    first_touch = mql_date + timedelta(
                        days=rng.randint(0, sla_days))
                elif roll < 0.95:
                    first_touch = sla_due + timedelta(days=rng.randint(2, 9))
                # remaining 5 percent: untouched past SLA
            flags, lead_score, account_score = _scores(rng, stage, source)
            pool = ROUTING[(company["segment"], company["region"])][0]
            owner = ""
            if STAGE_RANK[stage] >= 2:
                owner = pool if STAGE_RANK[stage] < 3 else rng.choice(
                    active_by_region[company["region"]])
            signal = rng.choice(SIGNALS) if source == "outbound_sequence" else ""
            contact = {
                "contact_id": f"HS-{seq:04d}",
                "email": f"{first.lower()}.{last.lower()}{seq}@{company['domain']}",
                "first_name": first, "last_name": last,
                "job_title": title, "seniority": seniority,
                "hs_company_id": company["hs_company_id"],
                "company": company["company"], "domain": company["domain"],
                "industry": company["industry"],
                "employee_band": company["employee_band"],
                "segment": company["segment"], "country": company["country"],
                "region": company["region"],
                "lifecycle_stage": stage, "previous_lifecycle_stage": PREVIOUS[stage],
                "lead_status_sf": LIFECYCLE_TO_SF_STATUS[stage],
                "recycle_reason": "", "disqualified_reason": "",
                "mql_date": _d(mql_date), "sql_date": _d(sql_date),
                "opp_created_date": _d(opp_date),
                "owner": owner, "sla_due": _d(sla_due),
                "first_touch_date": _d(first_touch),
                "lead_score": str(lead_score), "account_score": str(account_score),
                "signal_type": signal,
                "signal_date": _d(created) if signal else "",
                "original_source": source,
                "sequence_name": f"seq_{signal}_synth" if signal else "",
                "sequence_status": ("active" if signal and STAGE_RANK[stage] <= 2 else "completed" if signal else "none"),
                "campaign_id": f"cmp_synth_{rng.randint(1, 40):03d}" if signal else "",
                "consent_status": "legitimate_interest",
                "email_verification": "valid",
                "enrichment_source": "synthetic_waterfall",
                "enrichment_confidence": str(rng.randint(72, 98)),
                "enriched_date": _d(AS_OF - timedelta(days=rng.randint(1, 90))),
                "export_date": _d(AS_OF),
                "sync_status": "synced", "last_synced_at": _d(AS_OF),
                "captured_at": _d(created), "updated_at": _d(AS_OF - timedelta(days=1)),
                "last_activity_date": _d(AS_OF - timedelta(days=rng.randint(0, 45))),
            }
            contact.update(flags)
            contacts.append(contact)

    # Paired cohort: first 270 companies fully migrated to Salesforce.
    paired_companies = {c["hs_company_id"] for c in companies[:270]}
    paired = [c for c in contacts if c["hs_company_id"] in paired_companies]
    assert len(paired) == 1620, len(paired)

    sf_people = []
    for idx, contact in enumerate(paired, start=1):
        account = account_by_company[contact["hs_company_id"]]
        stage = contact["lifecycle_stage"]
        sf_people.append({
            "sf_person_id": f"{'003' if STAGE_RANK[stage] >= 4 else '00Q'}synth{idx:04d}",
            "sf_object_type": "Contact" if STAGE_RANK[stage] >= 4 else "Lead",
            "contact_id": contact["contact_id"],
            "sf_account_id": account["sf_account_id"],
            "email": contact["email"], "first_name": contact["first_name"],
            "last_name": contact["last_name"], "job_title": contact["job_title"],
            "seniority": contact["seniority"], "company": contact["company"],
            "domain": contact["domain"], "industry": contact["industry"],
            "employee_band": contact["employee_band"],
            "segment": contact["segment"], "country": contact["country"],
            "region": contact["region"], "lifecycle_stage": stage,
            "lead_status_sf": contact["lead_status_sf"],
            "recycle_reason": "", "disqualified_reason": "",
            "mql_date": contact["mql_date"], "sql_date": contact["sql_date"],
            "owner": contact["owner"], "original_source": contact["original_source"],
            "sequence_name": contact["sequence_name"],
            "sequence_status": contact["sequence_status"],
            "campaign_id": contact["campaign_id"],
            "signal_type": contact["signal_type"],
            "consent_status": contact["consent_status"],
            "email_verification": contact["email_verification"],
            "enriched_date": contact["enriched_date"],
            "captured_at": contact["captured_at"],
            "updated_at": contact["updated_at"],
            "converted_date": contact["opp_created_date"],
        })
    manifest = _plant_people_conflicts(rng, paired, sf_people, accounts, owners)

    # 40 Salesforce only people: created in Salesforce, no HubSpot capture.
    for j in range(40):
        account = accounts[rng.randrange(270)]
        stage = rng.choice(["sql", "opportunity"])
        sf_people.append({
            "sf_person_id": f"00Qsynthonly{j + 1:02d}",
            "sf_object_type": "Lead", "contact_id": "",
            "sf_account_id": account["sf_account_id"],
            "email": f"sf.only{j + 1}@{account['domain']}",
            "first_name": "Sfonly", "last_name": "Synthetic",
            "job_title": "VP Sales", "seniority": "vp",
            "company": account["company"], "domain": account["domain"],
            "industry": account["industry"],
            "employee_band": account["employee_band"],
            "segment": account["segment"], "country": account["country"],
            "region": account["region"], "lifecycle_stage": stage,
            "lead_status_sf": LIFECYCLE_TO_SF_STATUS[stage],
            "recycle_reason": "", "disqualified_reason": "",
            "mql_date": "", "sql_date": _d(AS_OF - timedelta(days=20)),
            "owner": rng.choice(active_by_region[account["region"]]),
            "original_source": rng.choice(["partner_referral", "event"]),
            "sequence_name": "", "sequence_status": "none",
            "campaign_id": "", "signal_type": "",
            "consent_status": "unknown", "email_verification": "unknown",
            "enriched_date": "", "captured_at": _d(AS_OF - timedelta(days=25)),
            "updated_at": _d(AS_OF - timedelta(days=2)), "converted_date": "",
        })
        manifest.append(_manifest("salesforce_people", f"00Qsynthonly{j + 1:02d}",
                                  "sf_only_no_hubspot_capture", "contact_id",
                                  "review", "none", "P2",
                                  "Salesforce record with no HubSpot crosswalk"))
    # 60 HubSpot duplicates: 30 same email, 30 same person new email.
    for j in range(60):
        base = dict(contacts[j * 11])
        base["contact_id"] = f"HS-DUP{j + 1:02d}"
        if j >= 30:
            base["email"] = base["email"].replace("@", ".alt@")
        contacts.append(base)
        manifest.append(_manifest(
            "hubspot_contacts", base["contact_id"],
            "duplicate_email" if j < 30 else "duplicate_person",
            "email", "review", "none", "P1",
            "duplicate splits engagement history and inflates MQL counts"))
    for j in range(20):
        manifest.append(_manifest(
            "salesforce_accounts", f"001synthdup{j + 1:02d}",
            "duplicate_account_domain", "domain", "review", "none", "P2",
            "second Salesforce account on a domain that already has one"))
    return contacts, sf_people, manifest


def _manifest(dataset, record_id, category, field, status, winner,
              severity, detail):
    return {"dataset": dataset, "record_id": record_id, "category": category,
            "field": field, "expected_status": status,
            "expected_winner": winner, "severity": severity, "detail": detail}


def _plant_people_conflicts(rng, paired, sf_people, accounts, owners):
    """Mutate one field per selected paired record. 420 conflicts."""
    manifest = []
    order = list(range(len(paired)))
    rng.shuffle(order)
    cursor = 0
    inactive = [o["owner_key"] for o in owners if o["active"] == "0"]
    active = [o["owner_key"] for o in owners if o["active"] == "1"]
    optout_variants = ["Opted_Out", "opted_out ", "UNSUBSCRIBED",
                       "do-not-email", "optout"]
    for category, count, status in PEOPLE_CONFLICTS:
        for n in range(count):
            idx = order[cursor]
            cursor += 1
            hs, sf = paired[idx], sf_people[idx]
            winner = "none"
            severity = "P3"
            if category == "opt_out_mismatch":
                hs["consent_status"] = "legitimate_interest"
                sf["consent_status"] = optout_variants[n] if n < 5 else "opted_out"
                hs["sequence_name"] = hs["sequence_name"] or "seq_hiring_sdr_synth"
                sf["sequence_name"] = hs["sequence_name"]
                hs["sequence_status"] = sf["sequence_status"] = \
                    "active" if n < 25 else "completed"
                winner, severity = "opted_out", "P1"
            elif category == "sf_lifecycle_ahead":
                hs["lifecycle_stage"], sf["lifecycle_stage"] = "mql", "sql"
                hs["lead_status_sf"] = sf["lead_status_sf"] = "qualified"
                hs["sql_date"] = sf["sql_date"] = _d(AS_OF - timedelta(days=10))
                hs["mql_date"] = sf["mql_date"] = _d(AS_OF - timedelta(days=25))
                hs.update({"demo_request": "1", "pricing_page_view": "1",
                           "content_download": "1", "webinar_attended": "0",
                           "sequence_reply_positive": "0",
                           "icp_industry": "1", "core_size_band": "1",
                           "senior_title": "1", "active_signal": "0",
                           "lead_score": "70", "account_score": "90"})
                winner = "sql"
            elif category in ("documented_recycle", "undocumented_demotion"):
                hs["lifecycle_stage"], sf["lifecycle_stage"] = "lead", "sql"
                hs["lead_status_sf"] = sf["lead_status_sf"] = "nurture"
                hs["updated_at"] = _d(AS_OF - timedelta(days=1))
                sf["updated_at"] = _d(AS_OF - timedelta(days=20))
                if category == "documented_recycle":
                    hs["recycle_reason"] = sf["recycle_reason"] = "bad_timing"
                    winner = "lead"
                severity = "P2"
            elif category == "owner_differs_after_sql":
                hs["lifecycle_stage"] = sf["lifecycle_stage"] = "sql"
                hs["owner"] = ROUTING[(hs["segment"], hs["region"])][0]
                sf["owner"] = active[n % len(active)]
                winner, severity = sf["owner"], "P2"
            elif category == "inactive_owner":
                hs["lifecycle_stage"] = sf["lifecycle_stage"] = "sql"
                hs["owner"] = sf["owner"] = inactive[n % len(inactive)]
                severity = "P2"
            elif category == "original_source_overwritten":
                hs["original_source"] = "outbound_sequence"
                sf["original_source"] = "paid_search"
                hs["captured_at"] = _d(AS_OF - timedelta(days=90))
                sf["captured_at"] = _d(AS_OF - timedelta(days=5))
                winner, severity = "outbound_sequence", "P2"
            elif category == "sql_date_differs":
                hs["lifecycle_stage"] = sf["lifecycle_stage"] = "sql"
                sf["sql_date"] = _d(AS_OF - timedelta(days=30))
                hs["sql_date"] = _d(AS_OF - timedelta(days=12))
                winner, severity = sf["sql_date"], "P2"
            elif category == "enrichment_differs":
                field = "job_title" if n < 25 else "industry"
                fresh_side = "hubspot" if n % 2 == 0 else "salesforce"
                stale = {"job_title": "Growth Manager", "industry": "other"}[field]
                fresh = {"job_title": "VP Growth", "industry": "fintech"}[field]
                if fresh_side == "hubspot":
                    hs[field], sf[field] = fresh, stale
                    hs["enriched_date"] = _d(AS_OF - timedelta(days=3))
                    sf["enriched_date"] = _d(AS_OF - timedelta(days=120))
                else:
                    hs[field], sf[field] = stale, fresh
                    hs["enriched_date"] = _d(AS_OF - timedelta(days=120))
                    sf["enriched_date"] = _d(AS_OF - timedelta(days=3))
                winner = fresh
                manifest.append(_manifest(
                    "paired_people", hs["contact_id"], category, field,
                    status, winner, severity,
                    "vendor freshness decides, manual edits lose"))
                continue
            elif category == "email_verified_winner":
                sf["email"] = f"old.address{n}@{hs['domain']}"
                hs["email_verification"] = "valid"
                sf["email_verification"] = "risky"
                winner, severity = hs["email"], "P1"
            elif category == "email_no_clear_winner":
                sf["email"] = f"alternate{n}@{hs['domain']}"
                hs["email_verification"] = sf["email_verification"] = "valid"
                severity = "P1"
            elif category == "wrong_account_link":
                other = accounts[(idx * 13 + 50) % 270]
                sf["sf_account_id"] = other["sf_account_id"]
                severity = "P1"
            elif category == "segment_region_drift":
                if n < 15:
                    hs["segment"] = "enterprise" if sf["segment"] != "enterprise" else "smb"
                    field, winner = "segment", sf["segment"]
                else:
                    hs["region"] = "APAC" if sf["region"] != "APAC" else "EMEA"
                    field, winner = "region", sf["region"]
                manifest.append(_manifest(
                    "paired_people", hs["contact_id"], category, field,
                    status, winner, severity,
                    "derived field recomputed from source, stored copy ignored"))
                continue
            elif category == "blank_one_side":
                if n % 2 == 0:
                    sf["job_title"] = ""
                else:
                    hs["job_title"] = ""
                winner = sf["job_title"] or hs["job_title"]
            manifest.append(_manifest(
                "paired_people", hs["contact_id"], category,
                CONFLICT_FIELD[category], status, winner, severity,
                "planted conflict, one per record"))
            if category == "opt_out_mismatch" and n < 25:
                manifest.append(_manifest(
                    "paired_people", hs["contact_id"],
                    "opt_out_still_enrolled", "sequence_status",
                    "review", "none", "P1",
                    "opted out contact still actively enrolled in a sequence"))
    assert cursor == 420, cursor
    return manifest


def build_opportunities(rng, companies, accounts, owners):
    account_by_company = {a["hs_company_id"]: a for a in accounts
                          if a["hs_company_id"]}
    active = [o["owner_key"] for o in owners if o["active"] == "1"]
    inactive = [o["owner_key"] for o in owners if o["active"] == "0"]
    open_stages = (["qualification"] * 60 + ["discovery"] * 60 +
                   ["proposal"] * 45 + ["negotiation"] * 35)
    stages = open_stages + ["closed_won"] * 70 + ["closed_lost"] * 90
    rng.shuffle(open_stages)
    stages = open_stages + ["closed_won"] * 70 + ["closed_lost"] * 90
    amount_range = {"smb": (8000, 35000), "mid-market": (35000, 120000),
                    "enterprise": (120000, 450000)}
    opps, deals, manifest = [], [], []
    open_index = -1
    lost_index = -1
    for i, stage in enumerate(stages, start=1):
        company = companies[rng.randrange(270)]
        account = account_by_company[company["hs_company_id"]]
        is_open = stage not in ("closed_won", "closed_lost")
        if is_open:
            open_index += 1
            oi = open_index
        else:
            oi = None
        if stage == "closed_lost":
            lost_index += 1
        low, high = amount_range[company["segment"]]
        amount = rng.randint(low, high)
        source = rng.choice(SOURCES)
        signal = rng.choice(SIGNALS) if source == "outbound_sequence" else ""
        campaign = f"cmp_synth_{rng.randint(1, 40):03d}" if source == "outbound_sequence" else ""
        created = AS_OF - timedelta(days=rng.randint(20, 200))
        close = AS_OF + timedelta(days=rng.randint(15, 180)) if is_open \
            else AS_OF - timedelta(days=rng.randint(1, 120))
        owner = rng.choice(active)
        loss_reason = ""
        if stage == "closed_lost":
            loss_reason = rng.choice(["price", "timing", "competitor",
                                      "no_decision", "champion_left"])
        defects = []
        if is_open:
            if oi < 36:
                defects.append("amount_mismatch")
            if 20 <= oi < 38:
                defects.append("stage_mismatch")
            if 30 <= oi < 54:
                defects.append("past_close_date")
                close = AS_OF - timedelta(days=rng.randint(1, 45))
            if 40 <= oi < 70:
                defects.append("missing_attribution")
                if oi % 2 == 0:
                    source, campaign = "outbound_sequence", ""
                    signal = signal or rng.choice(SIGNALS)
                else:
                    source, signal, campaign = "", "", ""
            if 55 <= oi < 70:
                defects.append("inactive_opp_owner")
                owner = inactive[oi % len(inactive)]
            if 70 <= oi < 82:
                defects.append("missing_hubspot_mirror")
        if stage == "closed_lost" and lost_index < 9:
            defects.append("lost_without_reason")
            loss_reason = ""
        probability = STAGE_PROBABILITY[stage]
        opp = {
            "opp_id": f"SF-OPP-{i:03d}", "hs_deal_id": f"HS-DEAL-{i:03d}",
            "sf_account_id": account["sf_account_id"],
            "hs_company_id": company["hs_company_id"],
            "company": company["company"], "domain": company["domain"],
            "segment": company["segment"], "region": company["region"],
            "owner": owner, "deal_stage_hs": stage,
            "stage_sf": DEAL_STAGE_TO_SF[stage], "amount": str(amount),
            "currency": "USD", "close_date": _d(close),
            "created_date": _d(created), "original_source": source,
            "campaign_id": campaign, "signal_type": signal,
            "loss_reason": loss_reason,
            "forecast_category": ("closed" if not is_open else
                                  "commit" if stage == "negotiation" else
                                  "best_case" if stage == "proposal" else "pipeline"),
            "probability": str(probability),
            "weighted_amount": str(round(amount * probability / 100, 2)),
            "next_step": "discovery call booked" if is_open else "",
            "next_step_date": _d(AS_OF + timedelta(days=rng.randint(1, 21))) if is_open else "",
            "contact_role": rng.choice(["champion", "economic_buyer", "user"]),
        }
        opps.append(opp)
        for defect in defects:
            field = {"amount_mismatch": "opp_amount",
                     "stage_mismatch": "deal_stage_hs",
                     "past_close_date": "close_date",
                     "missing_attribution": "campaign_id_or_source",
                     "inactive_opp_owner": "opp_owner",
                     "missing_hubspot_mirror": "hs_deal_id",
                     "lost_without_reason": "loss_reason"}[defect]
            status = "auto" if defect in ("amount_mismatch", "stage_mismatch") else "review"
            manifest.append(_manifest(
                "salesforce_opportunities", opp["opp_id"], defect, field,
                status, "salesforce" if status == "auto" else "none",
                "P2", "planted opportunity defect, clustered on purpose"))
        if "missing_hubspot_mirror" in defects:
            continue
        deal_amount, deal_stage = amount, stage
        if "amount_mismatch" in defects:
            deal_amount = int(amount * rng.choice([0.7, 0.85, 1.15, 1.3]))
        if "stage_mismatch" in defects:
            order = ["qualification", "discovery", "proposal", "negotiation"]
            pos = order.index(stage)
            deal_stage = order[max(0, pos - 1)] if pos else "discovery"
        deals.append({
            "hs_deal_id": opp["hs_deal_id"], "opp_id": opp["opp_id"],
            "hs_company_id": company["hs_company_id"],
            "company": company["company"], "owner": owner,
            "deal_stage_hs": deal_stage, "amount": str(deal_amount),
            "currency": "USD", "close_date": opp["close_date"],
            "original_source": source, "campaign_id": campaign,
            "signal_type": signal,
        })
    return opps, deals, manifest


def build_all():
    rng = random.Random(SEED)
    owners = build_owners(rng)
    companies, accounts = build_companies(rng)
    contacts, sf_people, manifest = build_people(rng, companies, accounts, owners)
    opps, deals, opp_manifest = build_opportunities(rng, companies, accounts, owners)
    manifest.extend(opp_manifest)
    for i, row in enumerate(manifest, start=1):
        row_ordered = {"defect_id": f"D{i:04d}"}
        row_ordered.update(row)
        manifest[i - 1] = row_ordered
    return {
        "owners.csv": owners,
        "hubspot_companies.csv": companies,
        "salesforce_accounts.csv": accounts,
        "hubspot_contacts.csv": contacts,
        "salesforce_people.csv": sf_people,
        "salesforce_opportunities.csv": opps,
        "hubspot_deals.csv": deals,
        "planted_defects.csv": manifest,
    }


def write_data(out_dir=DATA):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    datasets = build_all()
    for name, rows in datasets.items():
        with open(out_dir / name, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    return {name: len(rows) for name, rows in datasets.items()}


def main():
    counts = write_data()
    print("Synthetic dataset generated. No real people or companies.")
    total = 0
    for name, count in counts.items():
        print(f"  data/{name}: {count} rows")
        if name != "planted_defects.csv":
            total += count
    print(f"  CRM records total: {total}")
    manifest = build_all()["planted_defects.csv"]
    print("  Planted defects by category:")
    for category, count in sorted(Counter(r["category"] for r in manifest).items()):
        print(f"    {category}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
