"""HubSpot to Salesforce RevOps field map, as code. Synthetic spec.

Specification and validator only. Not a live HubSpot portal, not a live
Salesforce org, no client data. It encodes the contract two CRMs need
before anyone turns on a sync: every field has an object, a type, a sync
direction, a source of truth, a conflict rule, the lifecycle stage from
which it becomes required, and the report it feeds. If a field cannot
answer those questions, it does not sync.

Design positions taken here, on purpose:
- HubSpot owns demand capture and engagement. Salesforce owns the
  account, the opportunity and anything finance will audit.
- Bidirectional sync is the exception, not the default. Most fields
  flow one way, because two writers to one field is a conflict queue.
- Empty never overwrites non-empty. An opt-out always wins, in both
  systems, immediately, whatever the timestamps say.
- Lifecycle only moves forward, except a documented recycle with a
  reason. Silent demotion destroys funnel reporting.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FieldSpec:
    """One row of the field map."""

    key: str
    hubspot: str
    salesforce: str
    object: str
    type: str
    direction: str
    source_of_truth: str
    conflict: str
    required_from: str
    reporting: str
    values: tuple = ()


FIELD_MAP = [
    FieldSpec("contact_id", "hs_object_id", "HubSpot_Contact_Id__c",
              "contact_or_lead", "string", "hs_to_sf", "hubspot",
              "id_pair_immutable", "subscriber",
              "crosswalk join key, dedupe audit"),
    FieldSpec("sf_lead_id", "salesforceleadid", "Id", "contact_or_lead", "string",
              "sf_to_hs", "salesforce", "id_pair_immutable", "sql",
              "converted lead traceability"),
    FieldSpec("sf_account_id", "salesforceaccountid", "AccountId",
              "contact_or_lead", "string", "sf_to_hs", "salesforce",
              "id_pair_immutable", "sql",
              "contact to account link, account based reporting"),
    FieldSpec("email", "email", "Email", "contact_or_lead", "email",
              "bidirectional", "hubspot", "verified_email_wins", "subscriber",
              "person dedupe key"),
    FieldSpec("first_name", "firstname", "FirstName", "contact_or_lead", "string",
              "bidirectional", "enrichment", "non_empty_wins", "lead",
              "personalisation quality"),
    FieldSpec("last_name", "lastname", "LastName", "contact_or_lead", "string",
              "bidirectional", "enrichment", "non_empty_wins", "lead",
              "personalisation quality"),
    FieldSpec("job_title", "jobtitle", "Title", "contact_or_lead", "string",
              "bidirectional", "enrichment", "freshest_enrichment_wins", "lead",
              "seniority mix by campaign"),
    FieldSpec("seniority", "seniority", "Seniority__c", "contact_or_lead", "picklist",
              "bidirectional", "enrichment", "freshest_enrichment_wins", "lead",
              "ICP coverage", ("ic", "manager", "director", "vp", "c_level", "founder")),
    FieldSpec("company", "company", "Company", "company_or_account", "string",
              "sf_to_hs", "salesforce", "salesforce_wins", "lead",
              "account name in every report"),
    FieldSpec("domain", "domain", "Website", "company_or_account", "string",
              "hs_to_sf", "hubspot", "non_empty_wins", "lead",
              "account dedupe key"),
    FieldSpec("industry", "industry", "Industry", "company_or_account", "picklist",
              "bidirectional", "enrichment", "freshest_enrichment_wins", "lead",
              "ICP segment performance",
              ("saas", "fintech", "payments", "healthcare", "retail", "manufacturing", "other")),
    FieldSpec("employee_band", "employee_band", "Employee_Band__c", "company_or_account",
              "picklist", "bidirectional", "enrichment", "freshest_enrichment_wins", "lead",
              "segment assignment",
              ("1_10", "11_50", "51_200", "201_1000", "1001_5000", "5000_plus")),
    FieldSpec("segment", "segment", "Segment__c", "company_or_account", "picklist",
              "hs_to_sf", "hubspot", "derived_field_recompute", "lead",
              "routing, quota and territory reporting",
              ("smb", "mid-market", "enterprise")),
    FieldSpec("country", "country", "BillingCountry", "company_or_account", "string",
              "sf_to_hs", "salesforce", "salesforce_wins", "lead",
              "territory assignment"),
    FieldSpec("region", "region", "Region__c", "company_or_account", "picklist",
              "hs_to_sf", "hubspot", "derived_field_recompute", "lead",
              "routing and SLA reporting", ("EMEA", "AMER", "APAC", "LATAM")),
    FieldSpec("lifecycle_stage", "lifecyclestage", "Lifecycle_Stage__c",
              "contact_or_lead", "picklist",
              "bidirectional", "hubspot", "furthest_forward_wins", "subscriber",
              "funnel conversion by stage",
              ("subscriber", "lead", "mql", "sql", "opportunity", "customer", "evangelist")),
    FieldSpec("lead_status_sf", "hs_lead_status", "Status", "contact_or_lead", "picklist",
              "bidirectional", "salesforce", "furthest_forward_wins", "lead",
              "sales working status",
              ("new", "working", "nurture", "qualified", "disqualified", "converted")),
    FieldSpec("previous_lifecycle_stage", "previous_lifecycle_stage", "", "contact_or_lead",
              "picklist", "hs_only", "hubspot", "hubspot_wins", "lead",
              "transition audit",
              ("subscriber", "lead", "mql", "sql", "opportunity", "customer", "evangelist")),
    FieldSpec("recycle_reason", "recycle_reason", "Recycle_Reason__c", "contact_or_lead",
              "picklist", "bidirectional", "salesforce", "salesforce_wins", "never",
              "recycle rate and MQL quality",
              ("bad_timing", "no_budget", "no_response", "wrong_persona", "competitor")),
    FieldSpec("disqualified_reason", "disqualified_reason", "Disqualified_Reason__c",
              "contact_or_lead", "picklist", "bidirectional", "salesforce",
              "salesforce_wins", "never", "MQL rejection analysis",
              ("not_icp", "student", "competitor", "invalid_email", "duplicate", "other")),
    FieldSpec("mql_date", "mql_date", "MQL_Date__c", "contact_or_lead", "date",
              "hs_to_sf", "hubspot", "first_value_wins", "mql",
              "MQL volume and velocity"),
    FieldSpec("sql_date", "sql_date", "SQL_Date__c", "contact_or_lead", "date",
              "sf_to_hs", "salesforce", "first_value_wins", "sql",
              "MQL to SQL conversion and SLA"),
    FieldSpec("opp_created_date", "opp_created_date", "CreatedDate", "deal_or_opportunity",
              "date", "sf_to_hs", "salesforce", "first_value_wins", "opportunity",
              "pipeline created by source"),
    FieldSpec("owner", "hubspot_owner_id", "OwnerId", "contact_or_lead", "string",
              "bidirectional", "salesforce", "owner_after_sql_salesforce", "mql",
              "SLA and activity reporting"),
    FieldSpec("sla_due", "sla_due", "SLA_Due__c", "contact_or_lead", "date",
              "hs_to_sf", "hubspot", "hubspot_wins", "mql",
              "first touch SLA attainment"),
    FieldSpec("first_touch_date", "first_touch_date", "First_Touch_Date__c",
              "contact_or_lead", "date", "sf_to_hs", "salesforce", "first_value_wins",
              "never", "speed to lead"),
    FieldSpec("lead_score", "lead_score", "Lead_Score__c", "contact_or_lead", "number",
              "hs_to_sf", "hubspot", "derived_field_recompute", "lead",
              "MQL threshold and score band conversion"),
    FieldSpec("account_score", "account_score", "Account_Score__c", "company_or_account",
              "number", "hs_to_sf", "hubspot", "derived_field_recompute", "lead",
              "ICP fit distribution"),
    FieldSpec("signal_type", "signal_type", "Signal_Type__c", "contact_or_lead", "picklist",
              "hs_to_sf", "sequencer", "first_value_wins", "never",
              "pipeline by buying signal",
              ("hiring_sdr", "funding", "expansion", "leadership_change",
               "tech_adoption", "intent_surge", "none")),
    FieldSpec("signal_date", "signal_date", "Signal_Date__c", "contact_or_lead", "date",
              "hs_to_sf", "sequencer", "first_value_wins", "never",
              "signal freshness at send"),
    FieldSpec("original_source", "hs_analytics_source", "LeadSource", "contact_or_lead",
              "picklist", "hs_to_sf", "hubspot", "first_value_wins", "lead",
              "pipeline by source",
              ("outbound_sequence", "content_download", "demo_request", "webinar",
               "partner_referral", "organic_search", "paid_search", "event")),
    FieldSpec("sequence_name", "sequence_name", "Sequence_Name__c", "contact_or_lead",
              "string", "hs_to_sf", "sequencer", "first_value_wins", "never",
              "pipeline by campaign"),
    FieldSpec("campaign_id", "campaign_id", "Campaign_Id__c", "contact_or_lead", "string",
              "hs_to_sf", "sequencer", "first_value_wins", "never",
              "spend to pipeline join"),
    FieldSpec("utm_source", "utm_source", "UTM_Source__c", "contact_or_lead", "string",
              "hs_to_sf", "hubspot", "first_value_wins", "never",
              "paid and content attribution"),
    FieldSpec("utm_medium", "utm_medium", "UTM_Medium__c", "contact_or_lead", "string",
              "hs_to_sf", "hubspot", "first_value_wins", "never",
              "paid and content attribution"),
    FieldSpec("utm_campaign", "utm_campaign", "UTM_Campaign__c", "contact_or_lead", "string",
              "hs_to_sf", "hubspot", "first_value_wins", "never",
              "paid and content attribution"),
    FieldSpec("consent_status", "consent_status", "Consent_Status__c", "contact_or_lead",
              "picklist", "bidirectional", "hubspot", "opt_out_always_wins", "lead",
              "send eligibility and compliance",
              ("opted_in", "legitimate_interest", "unknown", "opted_out")),
    FieldSpec("email_verification", "email_verification", "Email_Verification__c",
              "contact_or_lead", "picklist", "bidirectional", "enrichment",
              "freshest_enrichment_wins", "lead", "bounce risk by list source",
              ("valid", "risky", "invalid", "unknown")),
    FieldSpec("enrichment_source", "enrichment_source", "", "contact_or_lead", "string",
              "hs_only", "enrichment", "hubspot_wins", "lead",
              "enrichment vendor quality"),
    FieldSpec("enrichment_confidence", "enrichment_confidence", "", "contact_or_lead",
              "number", "hs_only", "enrichment", "hubspot_wins", "lead",
              "send gating by confidence"),
    FieldSpec("enriched_date", "enriched_date", "", "contact_or_lead", "date",
              "hs_only", "enrichment", "hubspot_wins", "lead",
              "data staleness"),
    FieldSpec("opp_amount", "amount", "Amount", "deal_or_opportunity", "number",
              "sf_to_hs", "salesforce", "salesforce_wins", "opportunity",
              "pipeline value by source and signal"),
    FieldSpec("deal_stage_hs", "dealstage", "StageName", "deal_or_opportunity", "picklist",
              "sf_to_hs", "salesforce", "salesforce_wins", "opportunity",
              "stage conversion",
              ("qualification", "discovery", "proposal", "negotiation",
               "closed_won", "closed_lost")),
    FieldSpec("close_date", "closedate", "CloseDate", "deal_or_opportunity", "date",
              "sf_to_hs", "salesforce", "salesforce_wins", "opportunity",
              "forecast and cycle length"),
    FieldSpec("loss_reason", "loss_reason", "Loss_Reason__c", "deal_or_opportunity",
              "picklist", "sf_to_hs", "salesforce", "salesforce_wins", "never",
              "loss analysis",
              ("price", "timing", "competitor", "no_decision", "champion_left", "other")),
    FieldSpec("sync_status", "sync_status", "Sync_Status__c", "contact_or_lead", "picklist",
              "hs_to_sf", "hubspot", "hubspot_wins", "lead",
              "sync error queue", ("synced", "pending", "error", "excluded")),
    FieldSpec("last_synced_at", "last_synced_at", "Last_Synced_At__c", "contact_or_lead",
              "date", "hs_to_sf", "hubspot", "hubspot_wins", "lead",
              "sync lag reporting"),
    # Conversion and crosswalk. Salesforce Lead and Contact are different
    # objects. Conversion creates a Contact and an Account link, and the
    # crosswalk must survive it or engagement history splits in two.
    FieldSpec("sf_contact_id", "salesforcecontactid", "Id", "contact_or_lead",
              "string", "sf_to_hs", "salesforce", "id_pair_immutable", "opportunity",
              "converted contact traceability"),
    FieldSpec("sf_object_type", "sf_object_type", "ObjectType", "contact_or_lead",
              "picklist", "sf_to_hs", "salesforce", "salesforce_wins", "sql",
              "lead versus contact counts", ("Lead", "Contact")),
    FieldSpec("converted_date", "converted_date", "ConvertedDate", "contact_or_lead",
              "date", "sf_to_hs", "salesforce", "first_value_wins", "opportunity",
              "lead conversion velocity"),
    FieldSpec("hs_company_id", "hs_object_id", "HubSpot_Company_Id__c",
              "company_or_account", "string", "hs_to_sf", "hubspot",
              "id_pair_immutable", "lead", "company crosswalk join key"),
    FieldSpec("parent_sf_account_id", "parent_salesforceaccountid", "ParentId",
              "company_or_account", "string", "sf_to_hs", "salesforce",
              "salesforce_wins", "never", "account hierarchy rollup"),
    FieldSpec("account_tier", "account_tier", "Account_Tier__c",
              "company_or_account", "picklist", "hs_to_sf", "hubspot",
              "hubspot_wins", "lead", "target account coverage",
              ("tier_1", "tier_2", "tier_3", "not_target")),
    FieldSpec("territory", "territory", "Territory__c", "company_or_account",
              "string", "sf_to_hs", "salesforce", "salesforce_wins", "sql",
              "quota and territory attainment"),
    FieldSpec("buying_role", "buying_role", "Buying_Role__c", "contact_or_lead",
              "picklist", "bidirectional", "salesforce", "salesforce_wins", "sql",
              "multi threading coverage",
              ("champion", "economic_buyer", "user", "blocker", "unknown")),
    FieldSpec("last_activity_date", "notes_last_contacted", "LastActivityDate",
              "contact_or_lead", "date", "bidirectional", "salesforce",
              "latest_activity_wins", "mql", "SLA and stalled deal detection"),
    FieldSpec("next_step", "next_step", "NextStep", "deal_or_opportunity",
              "string", "sf_to_hs", "salesforce", "salesforce_wins", "opportunity",
              "forecast inspection quality"),
    FieldSpec("next_step_date", "next_step_date", "Next_Step_Date__c",
              "deal_or_opportunity", "date", "sf_to_hs", "salesforce",
              "salesforce_wins", "opportunity", "stalled pipeline detection"),
    FieldSpec("opp_owner", "hubspot_owner_id", "OwnerId", "deal_or_opportunity",
              "string", "sf_to_hs", "salesforce", "salesforce_wins", "opportunity",
              "pipeline by owner, forecast rollup"),
    FieldSpec("currency", "deal_currency_code", "CurrencyIsoCode",
              "deal_or_opportunity", "picklist", "sf_to_hs", "salesforce",
              "salesforce_wins", "opportunity", "pipeline by currency, FX audit",
              ("USD", "GBP", "EUR")),
    FieldSpec("forecast_category", "forecast_category", "ForecastCategoryName",
              "deal_or_opportunity", "picklist", "sf_to_hs", "salesforce",
              "salesforce_wins", "opportunity", "forecast commit versus pipeline",
              ("pipeline", "best_case", "commit", "closed")),
    FieldSpec("probability", "hs_deal_stage_probability", "Probability",
              "deal_or_opportunity", "number", "sf_to_hs", "salesforce",
              "derived_field_recompute", "opportunity", "weighted pipeline"),
    FieldSpec("weighted_amount", "weighted_amount", "ExpectedRevenue",
              "deal_or_opportunity", "number", "sf_to_hs", "salesforce",
              "derived_field_recompute", "opportunity",
              "weighted forecast, never hand edited"),
    FieldSpec("sequence_status", "sequence_status", "Sequence_Status__c",
              "contact_or_lead", "picklist", "hs_to_sf", "sequencer",
              "hubspot_wins", "never",
              "active enrolment, consent breach detection",
              ("active", "paused", "completed", "none")),
    FieldSpec("contact_role", "contact_role", "OpportunityContactRole.Role",
              "deal_or_opportunity", "picklist", "sf_to_hs", "salesforce",
              "salesforce_wins", "opportunity", "buying committee coverage",
              ("champion", "economic_buyer", "user", "blocker", "unknown")),
]

FIELD_BY_KEY = {f.key: f for f in FIELD_MAP}

# Identity minimum on every record, including a brand new subscriber.
# Everything else is stage gated through required_from in the map, so a
# subscriber is not failed for lacking an MQL date and an MQL cannot
# pass without one. previous_lifecycle_stage is required from lead
# onward by the validator, not at capture.
REQUIRED_FIELDS = ["contact_id", "email", "lifecycle_stage"]

LIFECYCLE_STAGES = ["subscriber", "lead", "mql", "sql", "opportunity",
                    "customer", "evangelist"]
STAGE_RANK = {stage: i for i, stage in enumerate(LIFECYCLE_STAGES)}

ALLOWED_TRANSITIONS = {
    "subscriber": {"subscriber", "lead"},
    "lead": {"lead", "mql"},
    "mql": {"mql", "sql"},
    "sql": {"sql", "opportunity"},
    "opportunity": {"opportunity", "customer"},
    "customer": {"customer", "evangelist"},
    "evangelist": {"evangelist"},
}

RECYCLE_TRANSITIONS = {("mql", "lead"), ("sql", "lead"), ("sql", "mql")}

LIFECYCLE_TO_SF_STATUS = {
    "subscriber": "new",
    "lead": "new",
    "mql": "working",
    "sql": "qualified",
    "opportunity": "converted",
    "customer": "converted",
    "evangelist": "converted",
}
SF_STATUS_TO_LIFECYCLE = {
    "new": "lead",
    "working": "mql",
    "qualified": "sql",
    "converted": "opportunity",
}

DEAL_STAGE_TO_SF = {
    "qualification": "Qualification",
    "discovery": "Discovery",
    "proposal": "Proposal/Quote",
    "negotiation": "Negotiation/Review",
    "closed_won": "Closed Won",
    "closed_lost": "Closed Lost",
}

LEAD_SCORE_RULES = {
    "demo_request": 40,
    "pricing_page_view": 20,
    "sequence_reply_positive": 30,
    "content_download": 10,
    "webinar_attended": 15,
    "email_opt_out": -50,
    "competitor_domain": -100,
    "student_email": -40,
}
ACCOUNT_SCORE_RULES = {
    "icp_industry": 40,
    "core_size_band": 30,
    "senior_title": 20,
    "active_signal": 10,
}
MQL_LEAD_SCORE_MIN = 50
MQL_ACCOUNT_SCORE_MIN = 60

ROUTING = {
    ("mid-market", "EMEA"): ("emea_mm_pool", 4),
    ("mid-market", "AMER"): ("amer_mm_pool", 4),
    ("mid-market", "APAC"): ("apac_pool", 8),
    ("mid-market", "LATAM"): ("latam_pool", 8),
    ("enterprise", "EMEA"): ("emea_ent_pool", 2),
    ("enterprise", "AMER"): ("amer_ent_pool", 2),
    ("enterprise", "APAC"): ("apac_ent_pool", 4),
    ("enterprise", "LATAM"): ("latam_ent_pool", 4),
    ("smb", "EMEA"): ("smb_pooled_queue", 24),
    ("smb", "AMER"): ("smb_pooled_queue", 24),
    ("smb", "APAC"): ("smb_pooled_queue", 24),
    ("smb", "LATAM"): ("smb_pooled_queue", 24),
}

SEGMENT_BY_EMPLOYEE_BAND = {
    "1_10": "smb", "11_50": "smb", "51_200": "mid-market",
    "201_1000": "mid-market", "1001_5000": "enterprise",
    "5000_plus": "enterprise",
}

FREE_EMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "icloud.com", "proton.me", "aol.com",
}

SEQUENCE_SOURCE = "outbound_sequence"
SEQUENCE_REQUIRED_FIELDS = ["sequence_name", "campaign_id", "signal_type", "signal_date"]

ENRICHMENT_MAX_AGE_DAYS = 180
ENRICHMENT_MIN_CONFIDENCE = 70

DQ_GRADES = [(95, "A"), (90, "B"), (80, "C"), (70, "D"), (0, "F")]


# Canonical values in this repo are translated to vendor native values at
# the sync boundary. HubSpot lifecycle native values differ from the
# canonical names, and Salesforce stage names carry punctuation. Keeping
# one translation table stops workflow branches in two systems drifting.
HS_LIFECYCLE_NATIVE = {
    "subscriber": "subscriber",
    "lead": "lead",
    "mql": "marketingqualifiedlead",
    "sql": "salesqualifiedlead",
    "opportunity": "opportunity",
    "customer": "customer",
    "evangelist": "evangelist",
}
SF_STAGE_TO_HS = {v: k for k, v in DEAL_STAGE_TO_SF.items()}
STAGE_PROBABILITY = {
    "qualification": 10, "discovery": 25, "proposal": 50,
    "negotiation": 75, "closed_won": 100, "closed_lost": 0,
}
COUNTRY_TO_REGION = {
    "United Kingdom": "EMEA", "Ireland": "EMEA", "France": "EMEA",
    "Germany": "EMEA", "Netherlands": "EMEA", "Spain": "EMEA",
    "Italy": "EMEA", "Sweden": "EMEA", "Nigeria": "EMEA",
    "South Africa": "EMEA", "Kenya": "EMEA", "United Arab Emirates": "EMEA",
    "United States": "AMER", "Canada": "AMER",
    "Mexico": "LATAM", "Brazil": "LATAM", "Colombia": "LATAM",
    "India": "APAC", "Singapore": "APAC", "Australia": "APAC",
    "Japan": "APAC",
}
# Severity drives the review queue. A consent breach and a stale title
# are not the same failure and must not queue behind each other.
SEVERITY_BY_PREFIX = {
    "opted out": "P1", "consent": "P1", "duplicate": "P1",
    "blank contact_id": "P1", "invalid email": "P1",
    "possible duplicate": "P1", "id mismatch": "P1",
    "unowned": "P2", "wrong owner": "P2", "inactive owner": "P2",
    "opportunity amount": "P2", "closed lost": "P2",
    "sequence attribution": "P2", "lifecycle mismatch": "P2",
    "bad lifecycle": "P2", "recycle": "P2", "sync_status": "P2",
    "MQL below": "P3", "stale enrichment": "P3",
    "low confidence": "P3", "segment mismatch": "P3",
    "missing": "P2", "illegal value": "P2", "unknown lifecycle": "P2",
    "date order": "P2", "SLA breach": "P2", "sla_due": "P2",
    "routed lead": "P2", "disqualified": "P2", "nurture": "P2",
    "customer lifecycle": "P2",
    "weighted amount": "P2", "opportunity amount": "P2",
    "region mismatch": "P2", "no region": "P2", "no routing": "P2",
}
REVIEW_OWNER_BY_SEVERITY = {
    "P1": "revops_oncall", "P2": "revops_lead", "P3": "data_quality_queue",
}
