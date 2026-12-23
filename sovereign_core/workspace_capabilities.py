"""Role-driven workspace capability provisioning.

A role/prompt is interpreted as an outcome brief, not a limit on the workspace.
The generated blueprint is persisted per workspace. Native capabilities are
identified separately from plugin prerequisites and approval-gated actions.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any


CAPABILITY_PACKS: dict[str, tuple[dict[str, str], ...]] = {
    "general": (
        {"id": "task_management", "name": "Task and mission management", "provisioning": "core_workflow"},
        {"id": "deliverable_tracking", "name": "Deliverables and acceptance criteria", "provisioning": "core_workflow"},
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "creative_assets", "name": "Creative asset production and library", "provisioning": "core_workflow"},
        {"id": "quality_assurance", "name": "Quality checks and evidence", "provisioning": "core_workflow"},
        {"id": "analytics", "name": "Progress and outcome reporting", "provisioning": "core_workflow"},
        {"id": "connected_mailbox_read", "name": "Connected mailbox search and reading", "provisioning": "plugin_required"},
        {"id": "public_web_research", "name": "Public web page research", "provisioning": "plugin_required"},
    ),
    "sales": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "prospect_research", "name": "Prospect discovery and qualification", "provisioning": "core_workflow"},
        {"id": "lead_pipeline", "name": "Lead pipeline and CRM", "provisioning": "core_workflow"},
        {"id": "proposal_builder", "name": "Proposal, quote and offer generation", "provisioning": "core_workflow"},
        {"id": "followup_management", "name": "Follow-up scheduling and reminders", "provisioning": "core_workflow"},
        {"id": "customer_onboarding", "name": "Customer onboarding and fulfilment tracking", "provisioning": "core_workflow"},
        {"id": "payments_checkout", "name": "Payment links, checkout and order tracking", "provisioning": "plugin_required"},
        {"id": "revenue_reporting", "name": "Revenue, conversion and pipeline reporting", "provisioning": "core_workflow"},
        {"id": "outbound_messaging", "name": "Email and WhatsApp outreach", "provisioning": "approval_gated"},
    ),
    "marketing": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "campaign_planning", "name": "Campaign planning and channel strategy", "provisioning": "core_workflow"},
        {"id": "creative_production", "name": "Campaign creative and copy production", "provisioning": "core_workflow"},
        {"id": "audience_research", "name": "Audience and competitor research", "provisioning": "core_workflow"},
        {"id": "consent_management", "name": "Audience consent and suppression controls", "provisioning": "core_workflow"},
        {"id": "paid_campaigns", "name": "Paid campaign publishing and budget controls", "provisioning": "approval_gated"},
        {"id": "campaign_analytics", "name": "Campaign performance reporting", "provisioning": "plugin_required"},
    ),
    "engineering": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "architecture_design", "name": "Architecture and technical design", "provisioning": "core_workflow"},
        {"id": "repository_workflows", "name": "Repository and issue management", "provisioning": "plugin_required"},
        {"id": "implementation", "name": "Code implementation and refactoring", "provisioning": "plugin_required"},
        {"id": "automated_testing", "name": "Automated tests and regression checks", "provisioning": "core_workflow"},
        {"id": "security_review", "name": "Security and dependency review", "provisioning": "core_workflow"},
        {"id": "release_packaging", "name": "Build, package and release validation", "provisioning": "plugin_required"},
        {"id": "deployment_operations", "name": "Deployment and runtime operations", "provisioning": "approval_gated"},
    ),
    "creative": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "brand_strategy", "name": "Brand strategy and identity system", "provisioning": "core_workflow"},
        {"id": "creative_assets", "name": "Creative asset production and library", "provisioning": "core_workflow"},
        {"id": "content_calendar", "name": "Editorial and content calendar", "provisioning": "core_workflow"},
        {"id": "campaign_delivery", "name": "Campaign and client deliverable management", "provisioning": "core_workflow"},
        {"id": "rights_provenance", "name": "Asset rights, source and provenance tracking", "provisioning": "core_workflow"},
    ),
    "research": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "source_discovery", "name": "Multi-source research and discovery", "provisioning": "plugin_required"},
        {"id": "evidence_verification", "name": "Evidence verification and confidence scoring", "provisioning": "core_workflow"},
        {"id": "citation_register", "name": "Source and citation register", "provisioning": "core_workflow"},
        {"id": "opportunity_tracking", "name": "Opportunity and insight tracking", "provisioning": "core_workflow"},
        {"id": "research_briefs", "name": "Decision-ready research briefs", "provisioning": "core_workflow"},
    ),
    "finance": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "pricing_models", "name": "Pricing, margin and break-even models", "provisioning": "core_workflow"},
        {"id": "invoicing", "name": "Quotes, invoices and receipts", "provisioning": "plugin_required"},
        {"id": "payment_reconciliation", "name": "Payment and settlement reconciliation", "provisioning": "plugin_required"},
        {"id": "cashflow_reporting", "name": "Cashflow and financial reporting", "provisioning": "core_workflow"},
        {"id": "financial_approvals", "name": "Financial action approval controls", "provisioning": "core_workflow"},
    ),
    "operations": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "workflow_automation", "name": "Repeatable workflows and automation", "provisioning": "core_workflow"},
        {"id": "sla_deadline_tracking", "name": "Deadlines, SLA and dependency tracking", "provisioning": "core_workflow"},
        {"id": "customer_support", "name": "Customer support and issue tracking", "provisioning": "core_workflow"},
        {"id": "process_compliance", "name": "Process and compliance checklists", "provisioning": "core_workflow"},
        {"id": "operational_analytics", "name": "Capacity and operational reporting", "provisioning": "core_workflow"},
    ),
    "support": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "support_inbox", "name": "Customer support inbox and triage", "provisioning": "plugin_required"},
        {"id": "knowledge_responses", "name": "Knowledge-based response drafting", "provisioning": "core_workflow"},
        {"id": "case_management", "name": "Case ownership, escalation and resolution", "provisioning": "core_workflow"},
        {"id": "customer_feedback", "name": "Customer feedback and service quality", "provisioning": "core_workflow"},
    ),
    "security": (
        {"id": "knowledge_base", "name": "Workspace knowledge and memory", "provisioning": "core_workflow"},
        {"id": "risk_register", "name": "Risk register and threat assessment", "provisioning": "core_workflow"},
        {"id": "access_reviews", "name": "Access and permission review", "provisioning": "core_workflow"},
        {"id": "security_audit", "name": "Security evidence and audit trail", "provisioning": "core_workflow"},
        {"id": "incident_response", "name": "Incident response and recovery workflows", "provisioning": "core_workflow"},
    ),
}

ROLE_RULES = (
    ("creative", ("creative", "design studio", "designer", "branding", "editorial", "content studio")),
    ("sales", ("sales", "business development", "closer", "account executive", "sell", "selling")),
    ("marketing", ("marketing", "advertising", "campaign", "social media", "growth")),
    ("security", ("security", "cybersecurity", "compliance", "risk management")),
    ("engineering", ("engineer", "software", "developer", "coding", "programming", "devops", "technical", "product development")),
    ("research", ("research", "opportunity finder", "lead hunter", "intelligence", "investigation")),
    ("finance", ("finance", "accounting", "bookkeeping", "treasury", "cashflow")),
    ("operations", ("operations", "project management", "delivery manager", "logistics", "workflow")),
    ("support", ("support", "customer service", "help desk", "client success")),
)

WORKFLOWS = {
    "general": ("intake_and_prioritisation", "plan_execute_verify", "weekly_outcome_review"),
    "sales": ("prospect_to_customer", "proposal_to_payment", "onboarding_and_retention"),
    "marketing": ("research_to_campaign", "creative_review_and_approval", "campaign_measurement"),
    "engineering": ("issue_to_verified_release", "code_review_and_security", "incident_to_recovery"),
    "creative": ("brief_to_approved_asset", "brand_quality_review", "client_delivery_and_revision"),
    "research": ("question_to_evidence_brief", "source_cross_verification", "insight_to_opportunity"),
    "finance": ("quote_to_reconciliation", "cashflow_and_variance_review", "approval_and_audit"),
    "operations": ("request_to_delivery", "dependency_and_sla_management", "exception_and_recovery"),
    "support": ("case_to_resolution", "escalation_and_followup", "customer_satisfaction_review"),
    "security": ("risk_to_mitigation", "access_and_compliance_review", "incident_response"),
}

SUCCESS_METRICS = {
    "general": ("on_time_delivery_rate", "verified_completion_rate", "open_blockers"),
    "sales": ("qualified_pipeline_value", "proposal_win_rate", "cash_collected", "time_to_first_response"),
    "marketing": ("qualified_leads", "cost_per_acquisition", "campaign_return", "consent_compliance"),
    "engineering": ("build_and_test_pass_rate", "release_frequency", "escaped_defects", "security_findings"),
    "creative": ("on_time_client_delivery", "approval_rate", "revision_cycles", "asset_reuse"),
    "research": ("source_quality", "evidence_coverage", "validated_opportunities", "decision_usefulness"),
    "finance": ("cashflow_accuracy", "reconciliation_rate", "overdue_receivables", "margin"),
    "operations": ("sla_attainment", "cycle_time", "blocked_work", "rework_rate"),
    "support": ("first_response_time", "resolution_time", "reopen_rate", "customer_satisfaction"),
    "security": ("risk_remediation_rate", "access_review_coverage", "incident_recovery_time"),
}


def infer_workspace_role(name: str, purpose: str = "", role_prompt: str = "") -> str:
    text = " ".join((name or "", purpose or "", role_prompt or "")).casefold()
    for role, phrases in ROLE_RULES:
        if any(phrase in text for phrase in phrases):
            return role
    return "general"


def infer_workspace_roles(
    name: str, purpose: str = "", role_prompt: str = "", explicit_role: str | None = None,
) -> list[str]:
    text = " ".join((name or "", purpose or "", role_prompt or "")).casefold()
    primary = (explicit_role or infer_workspace_role(name, purpose, role_prompt)).strip().casefold()
    if primary not in CAPABILITY_PACKS:
        if explicit_role:
            raise ValueError("Unsupported workspace role.")
        primary = "general"
    matched = [
        role for role, phrases in ROLE_RULES
        if any(phrase in text for phrase in phrases)
    ]
    # Commercial workspaces routinely combine acquisition, marketing, delivery
    # and finance. Add sales operations when the brief signals a business,
    # startup, client or revenue objective, even if sales was not named.
    commercial_signals = ("business", "startup", "hustle", "revenue", "client acquisition", "commercial")
    if any(signal in text for signal in commercial_signals) and "sales" not in matched:
        matched.append("sales")
    ordered = [primary] + [role for role in matched if role != primary]
    return list(dict.fromkeys(ordered))


def build_capability_profile(
    name: str, purpose: str = "", role_prompt: str = "", explicit_role: str | None = None,
) -> dict[str, Any]:
    roles = infer_workspace_roles(name, purpose, role_prompt, explicit_role)
    role = roles[0]
    prompt = (role_prompt or "").strip()
    capabilities = list(CAPABILITY_PACKS["general"])
    known = {item["id"] for item in capabilities}
    for selected_role in roles:
        for item in CAPABILITY_PACKS[selected_role]:
            if item["id"] not in known:
                capabilities.append(dict(item))
                known.add(item["id"])
    safeguards = [
        "workspace_data_isolation",
        "least_privilege_plugin_access",
        "evidence_backed_completion",
        "audit_and_recovery",
        "privacy_and_consent_checks",
        "budget_and_resource_limits",
    ]
    if set(roles).intersection({"sales", "marketing", "finance"}):
        safeguards.extend(("verified_payment_before_fulfilment", "no_unapproved_customer_outreach"))
    if "engineering" in roles:
        safeguards.extend(("no_unapproved_production_deployments", "secret_scanning", "rollback_readiness"))
    return {
        "schema_version": 1,
        "workspace_name": name.strip(),
        "role": role,
        "secondary_roles": roles[1:],
        "role_prompt": prompt,
        "capabilities": [dict(item) for item in capabilities],
        "workflows": list(dict.fromkeys(workflow for selected_role in roles for workflow in WORKFLOWS[selected_role])),
        "success_metrics": list(dict.fromkeys(metric for selected_role in roles for metric in SUCCESS_METRICS[selected_role])),
        "safeguards": safeguards,
        "provisioning_summary": {
            "core_workflow": sum(item["provisioning"] == "core_workflow" for item in capabilities),
            "plugin_required": sum(item["provisioning"] == "plugin_required" for item in capabilities),
            "approval_gated": sum(item["provisioning"] == "approval_gated" for item in capabilities),
        },
    }


class WorkspaceCapabilityStore:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self._initialize()

    @contextmanager
    def _connect(self):
        """Yield a transaction-scoped connection and always release its file handle.

        sqlite3.Connection's context manager commits or rolls back, but does not
        close the connection. Explicit closure is essential on Windows, where an
        abandoned handle can prevent workspace database files from being removed
        or replaced during tests, repair and backup operations.
        """
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def _initialize(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS workspace_capability_profiles (
                    workspace_id TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
                )
            """)

    def provision(
        self, workspace_id: str, name: str, purpose: str = "",
        role_prompt: str = "", explicit_role: str | None = None,
    ) -> dict[str, Any]:
        profile = build_capability_profile(name, purpose, role_prompt, explicit_role)
        encoded = json.dumps(profile, ensure_ascii=False, sort_keys=True)
        with self._connect() as db:
            db.execute(
                """INSERT INTO workspace_capability_profiles(workspace_id,profile_json,updated_at)
                   VALUES(?,?,?) ON CONFLICT(workspace_id) DO UPDATE SET
                   profile_json=excluded.profile_json, updated_at=excluded.updated_at""",
                (workspace_id, encoded, datetime.now(timezone.utc).isoformat()),
            )
        return profile

    def get(self, workspace_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT profile_json FROM workspace_capability_profiles WHERE workspace_id=?",
                (workspace_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            profile = json.loads(row["profile_json"])
        except (TypeError, ValueError):
            # Corrupt persisted policy is not permission to reconstruct defaults.
            return None
        if not isinstance(profile, dict):
            return None
        capabilities = profile.get("capabilities")
        workflows = profile.get("workflows")
        safeguards = profile.get("safeguards")
        if (
            not isinstance(capabilities, list)
            or any(not isinstance(item, dict) for item in capabilities)
            or not isinstance(workflows, list)
            or any(not isinstance(item, str) for item in workflows)
            or not isinstance(safeguards, list)
            or any(not isinstance(item, str) for item in safeguards)
            or not isinstance(profile.get("role", "general"), str)
            or not isinstance(profile.get("role_prompt", ""), str)
        ):
            return None
        return profile
