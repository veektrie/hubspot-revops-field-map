"""HubSpot RevOps field map and workflow spec, as code. Dummy spec.

This is a specification and validator, not a live HubSpot portal. It encodes
the field definitions, lifecycle rules, scoring, routing and attribution
fields a HubSpot build should enforce, so a CRM export can be checked
against the spec and fail closed. No portal access, no client data.
"""

# Required contact fields. Missing or empty fails validation.
REQUIRED_FIELDS = [
    "contact_id", "email", "company", "domain", "lifecycle_stage",
    "previous_lifecycle_stage", "lead_score", "account_score",
    "segment", "region", "owner", "sla_due", "original_source",
    "sequence_name", "campaign_id", "signal_type",
]

LIFECYCLE_STAGES = ["subscriber", "lead", "mql", "sql", "opportunity", "customer", "evangelist"]

# Allowed forward transitions. Skipping backwards or jumping stages fails,
# except customer to evangelist and any stage to a held state handled outside CRM.
ALLOWED_TRANSITIONS = {
    "subscriber": {"subscriber", "lead"},
    "lead": {"lead", "mql"},
    "mql": {"mql", "sql"},
    "sql": {"sql", "opportunity"},
    "opportunity": {"opportunity", "customer"},
    "customer": {"customer", "evangelist"},
    "evangelist": {"evangelist"},
}

# Lead score: behaviour points. Account score: fit points. Kept separate so
# a hot contact at a bad-fit account never looks like pipeline.
LEAD_SCORE_RULES = {
    "demo_request": 40,
    "pricing_page_view": 20,
    "sequence_reply_positive": 30,
    "content_download": 10,
    "webinar_attended": 15,
}
ACCOUNT_SCORE_RULES = {
    "icp_industry": 40,
    "core_size_band": 30,
    "senior_title": 20,
    "active_signal": 10,
}
MQL_LEAD_SCORE_MIN = 50
MQL_ACCOUNT_SCORE_MIN = 60

# Routing: (segment, region) to owner pool and SLA hours for first touch.
ROUTING = {
    ("mid-market", "EMEA"): ("emea_mm_pool", 4),
    ("mid-market", "AMER"): ("amer_mm_pool", 4),
    ("enterprise", "EMEA"): ("emea_ent_pool", 2),
    ("enterprise", "AMER"): ("amer_ent_pool", 2),
    ("smb", "EMEA"): ("smb_pooled_queue", 24),
    ("smb", "AMER"): ("smb_pooled_queue", 24),
}

# Sequence attribution: when original_source is outbound sequence, these
# fields must be populated or pipeline cannot be attributed to a campaign.
SEQUENCE_SOURCE = "outbound_sequence"
SEQUENCE_REQUIRED_FIELDS = ["sequence_name", "campaign_id", "signal_type"]

FIELD_DEFINITIONS = {
    "lifecycle_stage": "HubSpot lifecycle stage, one of LIFECYCLE_STAGES, forward transitions only.",
    "lead_score": "Behaviour score from LEAD_SCORE_RULES. Recomputed by the validator from activity fields.",
    "account_score": "Fit score from ACCOUNT_SCORE_RULES. Separate from behaviour on purpose.",
    "owner": "Named owner or routed pool. Empty owner on an MQL or later stage fails.",
    "sla_due": "First-touch SLA deadline, ISO date. Required once a lead is routed.",
    "original_source": "First known source. outbound_sequence triggers attribution checks.",
    "sequence_name": "Smartlead or Instantly campaign name that sourced the contact.",
    "campaign_id": "Sequencer campaign id, so replies and meetings join back to spend.",
    "signal_type": "Buying signal that put the account in the sequence, for example hiring_sdr.",
}
