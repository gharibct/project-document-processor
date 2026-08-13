# Gap Analysis — Field Screens (→ `ai_field_suggestions`)

Target `field_key` list per screen is taken verbatim from the backend's seed builders (`backend/app/api/v1/endpoints/ai_suggestions.py`), which the code's own docstrings say mirror each entity's real Create schema.

---

## Screen: `project_profile`

**Target field_keys:**
- `project_name`
- `engagement_type`
- `contract_type`
- `project_owned`
- `project_revenue`
- `project_currency`
- `billing_type`
- `project_type_id`
- `organization_id`
- `geo_id`
- `account_id`
- `project_manager_id`*

**Extractor coverage today:**  
Only `project_name` matches directly.  
`project_manager`/`sponsor`/`business_unit`/`customer_name`/`contract_value`/`currency`/`vendor_name` exist but under wrong names/shape.  

The 5 starred fields are FK ids — extraction must resolve a name to a reference-data UUID (see Phase 1).

---

## Screen: `scope_schedule`

**Target field_keys:**
- `customer_overview`
- `project_scope_description`
- `planned_start_date`
- `planned_end_date`

**Extractor coverage today:**  
Dates match.  
`project_scope` exists but isn't `project_scope_description`; `customer_overview` has no equivalent.

---

## Screen: `self_assessment`

**Target field_keys:**  
6 rating/description pairs:
- `core_delivery_` (`_rating` + `_description`)
- `people_` (`_rating` + `_description`)
- `operational_` (`_rating` + `_description`)
- `customer_` (`_rating` + `_description`)
- `financial_` (`_rating` + `_description`)
- `compliance_` (`_rating` + `_description`)

**Extractor coverage today:**  
Missing entirely. No health-rating extraction exists.  
Rating values are a fixed enum: **Green** / **Amber** / **Potential Red** / **Red**.

---

## Screen: `project_status`

**Target field_keys:**
- `key_accomplishments`
- `upcoming_key_releases`
- `leadership_support_required`

**Extractor coverage today:**  
Loosely related (`achievements`, `plans`) but wrong shape — DB wants a single bullet-joined string per field, extractor treats these as arrays.  
`leadership_support_required` has no shaped concept (existing concept is boolean `management_attention_required`).

---

## Screen: `measurement_development`

**Target field_keys:**
- `overall_planned_size`
- `actual_pct_completion`
- `uat_defects_external`

**Extractor coverage today:**  
Missing entirely (as this exact field set).

---

## Screen: `measurement_support`

**Target field_keys:**
- `incidents_p1_count`
- `tickets_reopened_count`

**Extractor coverage today:**  
Missing entirely.

---

## Screen: `measurement_staffing`

**Target field_keys:**
- `requests_count`
- `associates_joined_count`

**Extractor coverage today:**  
Missing entirely.

---

## Screen: `measurement_testing`

**Target field_keys:**
- `total_test_cases_designed`
- `passed_test_cases`

**Extractor coverage today:**  
Missing entirely.

---

## Screen: `measurement_cloud_maintenance`

**Target field_keys:**
- `total_uptime_hours`
- `application_downtime_hours`

**Extractor coverage today:**  
Missing entirely.

---

## Screen: `measurement_cloud_migration`

**Target field_keys:**
- `planned_application_migration_count`
- `applications_migrated_count`

**Extractor coverage today:**  
Missing entirely.

---

## Screen: `de_assessment_profile`

**Target field_keys:**
- `de_assessed_project_health`
- `pci_score`

**Extractor coverage today:**  
Missing entirely.

---

# Gap Analysis — Row Screens (→ `ai_row_suggestions`)

Target values keys per screen, from `backend/app/api/v1/endpoints/ai_suggestions.py` seed builders.

| Screen | Target Values Keys | Extractor Coverage Today |
|--------|-------------------|--------------------------|
| **risks** | `risk_title`, `risk_category`, `risk_trigger`, `impact`, `response_strategy`, `risk_owner`, `risk_status` | Has `initial_risks`/`risks` but only as a flat array of strings — needs restructuring to extract these 7 fields per risk. |
| **issues** | `issue_title`, `issue_category`, `priority`, `root_cause`, `business_impact`, `issue_owner`, `issue_status` | Generic issues array of strings — same restructuring need. |
| **dependencies** | `dependency_title`, `dependency_type`, `depends_on`, `criticality`, `probability_of_delay`, `impact_if_delayed`, `owner` | Generic dependencies array of strings — same restructuring need. |
| **assumptions** | `title`, `category`, `detailed_description`, `probability_of_failure`, `impact_rating`, `impact_if_invalid`, `assumption_owner` | Generic assumptions array of strings — same restructuring need. |
| **opportunities** | `opportunity_title`, `category`, `opportunity_description`, `impact`, `benefit_type`, `exploitation_strategy`, `opportunity_owner` | Missing entirely. |
| **commitments** | `commitment_name`, `frequency`, `format`, `penalty_applicable`, `penalty_value`, `commitment_owner` | Missing entirely (no SLA/commercial-commitment extraction today). |
| **milestones** | `milestone_name`, `expected_date_of_payment`, `expected_payment_value`, `milestone_owner` | Has `major_milestones`/`milestone_updates` as generic arrays, but the DB here is specifically payment milestones — different fields, rework not just restructuring. |
| **de_assessment_alerts** | `alert_category`, `brief_description`, `detailed_description`, `recommendation` | Missing entirely. |
| **de_assessment_findings** | `classification`, `action_taken`, `findings_owner`, `remarks` | Missing entirely. |

---

## Notes

`match_key` (optional, on 5 RAID row types only — risks/issues/dependencies/assumptions/opportunities) is a business code like `risk_code` read back from a re-uploaded register. On first-time extraction from source it's absent, and every row is treated as new. Not required to implement in Phase 1.