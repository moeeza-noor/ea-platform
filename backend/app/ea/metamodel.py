"""Enterprise architecture metamodel.

Defines entity types, the domain each belongs to, attribute vocabularies, the
key attributes used for completeness scoring and for the discovery interview,
and allowed relationship types. Inspired by TOGAF content metamodel and
ArchiMate layers; extend by adding entries here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

STATUSES = ["proposed", "pending_validation", "verified", "rejected", "superseded"]
STATES = ["as_is", "to_be"]
LIFECYCLES = ["planned", "in_development", "active", "phasing_out", "retired"]
DOMAINS = ["strategy", "business", "application", "information", "integration",
           "technology", "security", "governance", "transformation"]


@dataclass
class Attr:
    name: str
    label: str
    question: str = ""
    options: list[str] = field(default_factory=list)
    weight: int = 1  # importance in completeness score and question ranking
    kind: str = "text"  # text | enum | number | bool | date


@dataclass
class EntityType:
    key: str
    label: str
    domain: str
    plural: str
    attrs: list[Attr]
    key_attrs: list[str]
    lifecycle: bool = False

    def attr(self, name: str) -> Attr | None:
        return next((a for a in self.attrs if a.name == name), None)


DEPLOYMENT = ["on_premises", "private_cloud", "public_cloud", "saas", "hybrid"]
SOURCING = ["cots", "custom", "saas", "open_source"]
CRITICALITY = ["mission_critical", "business_critical", "business_operational", "administrative"]
TIME = ["tolerate", "invest", "migrate", "eliminate"]

E = EntityType
A = Attr

ENTITY_TYPES: dict[str, EntityType] = {t.key: t for t in [
    # ---------------- strategy / business
    E("organization", "Organization", "business", "Organizations", [
        A("industry", "Industry", "Which industry does your organization operate in (for example banking, insurance, telecom, healthcare, manufacturing, retail, public sector)?", weight=3),
        A("sub_industry", "Segment", "Which segments do you serve — for example retail, corporate, SME or private clients?"),
        A("employees", "Employees", "Roughly how many employees does the organization have?", kind="number", weight=2),
        A("headquarters", "Headquarters", "Where is the organization headquartered?"),
        A("operating_regions", "Operating regions", "Which countries or regions do you operate in?", weight=2),
        A("business_model", "Business model", "How would you describe your business model and main revenue streams?", weight=2),
    ], ["industry", "employees", "operating_regions", "business_model"]),
    E("business_unit", "Business unit", "business", "Business units", [
        A("head", "Head", "Who leads this business unit?"),
        A("purpose", "Purpose", "What is this unit responsible for?"),
    ], ["purpose"]),
    E("business_capability", "Business capability", "business", "Business capabilities", [
        A("level", "Level", options=["L1", "L2", "L3"]),
        A("criticality", "Criticality", "How critical is this capability to the business?", CRITICALITY, 2, "enum"),
        A("maturity", "Maturity (1-5)", "How mature is this capability today on a 1-5 scale?", kind="number"),
        A("reference_framework", "Reference framework"),
    ], ["criticality", "maturity"]),
    E("business_process", "Business process", "business", "Business processes", [
        A("process_owner", "Process owner", "Who owns this process?"),
        A("automation_level", "Automation level", "How automated is this process — manual, partially or fully automated?", ["manual", "partial", "automated"], kind="enum"),
    ], ["process_owner", "automation_level"]),
    E("business_service", "Business service", "business", "Business services", [
        A("channel", "Channel"), A("customer_segment", "Customer segment"),
    ], ["channel"]),
    E("value_stream", "Value stream", "business", "Value streams", [A("stages", "Stages")], []),
    E("stakeholder", "Stakeholder", "business", "Stakeholders", [
        A("role", "Role", "What is this person's role?", weight=2), A("email", "Email"),
    ], ["role"]),
    E("objective", "Strategic objective", "strategy", "Strategic objectives", [
        A("driver", "Business driver", "What is driving this objective?", weight=2),
        A("kpi", "KPI", "How will success be measured?", weight=2),
        A("timeframe", "Timeframe", "By when do you want to achieve this?", weight=2),
        A("theme", "Theme", options=["cost_optimization", "cloud_adoption", "standardization",
                                      "customer_experience", "modernization", "risk_compliance",
                                      "growth", "data_analytics", "operational_efficiency"]),
    ], ["driver", "kpi", "timeframe"]),
    E("regulation", "Regulation", "business", "Regulations", [A("jurisdiction", "Jurisdiction")], ["jurisdiction"]),
    # ---------------- application
    E("application", "Application", "application", "Applications", [
        A("vendor", "Vendor", "Who is the vendor of this application?", weight=2),
        A("product", "Product / edition", "Which product or edition is it?", weight=2),
        A("version", "Version", "Which version are you running?"),
        A("category", "Category", "What kind of application is it (ERP, CRM, HRIS, core banking …)?", weight=2),
        A("sourcing", "Sourcing", "Is it commercial off-the-shelf, SaaS, open source or custom-built?", SOURCING, 2, "enum"),
        A("deployment", "Deployment model", "Is it deployed on-premises, in a private cloud, in a public cloud, or consumed as SaaS?", DEPLOYMENT, 3, "enum"),
        A("criticality", "Business criticality", "How critical is it — mission critical, business critical, operational or administrative?", CRITICALITY, 3, "enum"),
        A("business_owner", "Business owner", "Who is the business owner of this application?", weight=2),
        A("technical_owner", "Technical owner", "Who is responsible for it technically?"),
        A("users", "Number of users", "Approximately how many users does it have?", kind="number"),
        A("annual_cost", "Annual cost", "What is its approximate annual run cost (licences, support, hosting)?", kind="number"),
        A("time_classification", "TIME classification", options=TIME, kind="enum"),
        A("license_model", "Licence model"),
        A("modules", "Modules in use", "Which modules or functional areas are in use?"),
    ], ["vendor", "category", "deployment", "criticality", "business_owner", "sourcing"], lifecycle=True),
    E("application_component", "Application component", "application", "Application components", [
        A("technology", "Technology")], []),
    # ---------------- information
    E("data_entity", "Data entity", "information", "Data entities", [
        A("classification", "Classification", "How is this data classified — public, internal, confidential or restricted?", ["public", "internal", "confidential", "restricted"], 2, "enum"),
        A("data_owner", "Data owner", "Who owns this data from a business perspective?", weight=2),
        A("master_system", "System of record", "Which system is the master source for this data?", weight=3),
        A("contains_pii", "Contains personal data", "Does it contain personal data?", kind="bool"),
        A("quality", "Data quality", options=["high", "medium", "low", "unknown"], kind="enum"),
    ], ["classification", "data_owner", "master_system"]),
    E("data_store", "Data store", "information", "Data stores", [
        A("store_type", "Type", "Is it a data warehouse, data lake, lakehouse, operational store or reporting mart?",
          ["data_warehouse", "data_lake", "lakehouse", "operational", "reporting_mart"], 2, "enum"),
        A("platform", "Platform", "Which platform does it run on?"),
    ], ["store_type", "platform"]),
    # ---------------- integration
    E("interface", "Interface / API", "integration", "Interfaces", [
        A("protocol", "Protocol", "How do these systems integrate — REST API, SOAP, events/messaging, file transfer or batch?",
          ["rest", "soap", "event", "file", "batch", "database_link", "graphql"], 3, "enum"),
        A("frequency", "Frequency", "Is the integration real-time, near real-time or batch (and how often)?", ["real_time", "near_real_time", "hourly", "daily", "weekly", "on_demand"], 2, "enum"),
        A("platform", "Integration platform", "Does it go through an integration platform (API gateway, ESB, iPaaS) or point-to-point?", weight=2),
        A("data_exchanged", "Data exchanged", "What data is exchanged?", weight=2),
    ], ["protocol", "frequency", "platform", "data_exchanged"]),
    E("integration_platform", "Integration platform", "integration", "Integration platforms", [
        A("platform_type", "Type", options=["api_gateway", "esb", "ipaas", "message_broker", "etl", "event_streaming"], weight=2, kind="enum"),
        A("vendor", "Vendor"), A("version", "Version"),
        A("deployment", "Deployment model", "Where is it deployed?", DEPLOYMENT, kind="enum"),
    ], ["platform_type", "deployment"], lifecycle=True),
    # ---------------- technology
    E("technology", "Technology", "technology", "Technologies", [
        A("vendor", "Vendor", weight=2),
        A("tech_category", "Category", options=["database", "operating_system", "middleware", "application_server",
                                                  "web_server", "programming_language", "framework", "devops",
                                                  "monitoring", "security", "virtualization", "container_platform",
                                                  "analytics", "collaboration", "other"], weight=2, kind="enum"),
        A("version", "Version", "Which version are you running?", weight=3),
        A("support_status", "Support status", options=["supported", "extended_support", "end_of_life", "unknown"], kind="enum"),
        A("end_of_support", "End of support date", kind="date"),
        A("standard_status", "Standard status", options=["standard", "tolerated", "non_standard", "retiring"], kind="enum"),
        A("deployment", "Deployment model", "Is it running on-premises or in the cloud?", DEPLOYMENT, 2, "enum"),
    ], ["vendor", "tech_category", "version", "deployment"], lifecycle=True),
    E("database", "Database instance", "technology", "Databases", [
        A("engine", "Engine", weight=2), A("version", "Version", "Which version?", weight=2),
        A("size_gb", "Size (GB)", kind="number"), A("environment", "Environment", options=["production", "test", "development", "dr"], kind="enum"),
    ], ["engine", "version"], lifecycle=True),
    E("infrastructure", "Infrastructure component", "technology", "Infrastructure", [
        A("infra_type", "Type", "What kind of component is it (physical server, VM, cluster, storage, network device)?",
          ["physical_server", "virtual_machine", "kubernetes_cluster", "container_host", "storage_san", "storage_nas",
           "object_storage", "router", "switch", "firewall", "load_balancer", "dns", "backup", "hypervisor", "data_center"], 3, "enum"),
        A("location", "Location / data center", "Where is it located?", weight=2),
        A("os", "Operating system", "Which operating system and version does it run?", weight=2),
        A("cpu", "CPU cores", kind="number"), A("ram_gb", "RAM (GB)", kind="number"), A("gpu", "GPU"),
        A("environment", "Environment", options=["production", "test", "development", "dr"], kind="enum"),
        A("vendor", "Vendor"),
    ], ["infra_type", "location", "os"], lifecycle=True),
    E("cloud_service", "Cloud service", "technology", "Cloud services", [
        A("provider", "Provider", options=["aws", "azure", "gcp", "oracle_cloud", "ibm_cloud", "private_cloud", "other"], weight=3, kind="enum"),
        A("service_model", "Service model", "Is it IaaS, PaaS or SaaS?", ["iaas", "paas", "saas"], 2, "enum"),
        A("region", "Region", "Which region(s) do you use?", weight=2),
        A("workloads", "Workloads", "Which workloads run there?", weight=2),
    ], ["provider", "service_model", "region", "workloads"], lifecycle=True),
    # ---------------- security & governance
    E("security_control", "Security control", "security", "Security controls", [
        A("control_area", "Area", options=["iam", "authentication", "pam", "network_security", "application_security",
                                            "data_protection", "encryption", "monitoring", "compliance", "bcdr"], weight=2, kind="enum"),
        A("product", "Product"), A("coverage", "Coverage"),
    ], ["control_area"]),
    E("principle", "Architecture principle", "governance", "Principles", [
        A("rationale", "Rationale"), A("implications", "Implications")], ["rationale"]),
    E("standard", "Architecture standard", "governance", "Standards", [
        A("category", "Category"), A("approved_technologies", "Approved technologies"), A("status", "Status")], ["category"]),
    # ---------------- transformation
    E("gap", "Architecture gap", "transformation", "Gaps", [
        A("gap_type", "Gap type", options=["capability", "application", "information", "integration", "technology", "security"], kind="enum"),
        A("severity", "Severity", options=["high", "medium", "low"], kind="enum"),
        A("evidence", "Evidence"), A("classification", "Classification")], ["gap_type", "severity"]),
    E("risk", "Risk", "transformation", "Risks", [
        A("likelihood", "Likelihood", options=["high", "medium", "low"], kind="enum"),
        A("impact", "Impact", options=["high", "medium", "low"], kind="enum"),
        A("mitigation", "Mitigation")], ["likelihood", "impact"]),
    E("initiative", "Transformation initiative", "transformation", "Initiatives", [
        A("justification", "Business justification", weight=2), A("phase", "Phase", options=["phase_1", "phase_2", "phase_3"], kind="enum"),
        A("horizon", "Horizon", options=["short_term", "medium_term", "long_term"], kind="enum"),
        A("priority", "Priority", options=["high", "medium", "low"], kind="enum"),
        A("complexity", "Complexity", options=["high", "medium", "low"], kind="enum"),
        A("estimated_cost", "Estimated cost", kind="number"), A("benefits", "Expected benefits"),
        A("responsible", "Responsible stakeholder"), A("start", "Start", kind="date"), A("end", "End", kind="date"),
        A("current_problem", "Current-state problem"), A("target_outcome", "Target-state outcome"),
        A("approval", "Approval", options=["draft", "approved", "rejected"], kind="enum"),
    ], ["justification", "phase", "priority", "responsible"]),
]}


@dataclass
class RelType:
    key: str
    label: str
    sources: list[str]
    targets: list[str]
    inverse_label: str = ""


ANY = ["*"]
APPS = ["application", "application_component"]
TECH = ["technology", "database", "infrastructure", "cloud_service", "integration_platform"]

REL_TYPES: dict[str, RelType] = {r.key: r for r in [
    RelType("supports", "supports", APPS + ["business_service"], ["business_capability", "business_process", "business_service"], "supported by"),
    RelType("uses", "uses", ["business_process", "business_unit", "stakeholder", "business_capability"], APPS, "used by"),
    RelType("integrates_with", "integrates with", APPS + ["integration_platform"], APPS + ["integration_platform"]),
    RelType("flows_data_to", "sends data to", APPS + ["data_store", "integration_platform"], APPS + ["data_store", "integration_platform"], "receives data from"),
    RelType("runs_on", "runs on", APPS + ["database", "integration_platform"], TECH, "runs"),
    RelType("hosted_on", "hosted on", APPS + ["database", "technology", "integration_platform", "data_store"], ["infrastructure", "cloud_service"], "hosts"),
    RelType("stores", "stores", APPS + ["data_store", "database"], ["data_entity"], "stored in"),
    RelType("masters", "is system of record for", APPS, ["data_entity"], "mastered in"),
    RelType("exposes", "exposes", APPS + ["integration_platform"], ["interface"], "exposed by"),
    RelType("consumes", "consumes", APPS, ["interface"], "consumed by"),
    RelType("part_of", "part of", ANY, ANY, "contains"),
    RelType("owns", "owns", ["stakeholder", "business_unit"], ANY, "owned by"),
    RelType("depends_on", "depends on", ANY, ANY, "dependency of"),
    RelType("replaces", "replaces", ANY, ANY, "replaced by"),
    RelType("realizes", "realizes", ANY, ["objective", "business_capability"], "realized by"),
    RelType("addresses", "addresses", ["initiative"], ["gap", "risk", "objective"], "addressed by"),
    RelType("affects", "affects", ["gap", "risk"], ANY, "affected by"),
    RelType("governed_by", "governed by", ANY, ["standard", "principle", "regulation"], "governs"),
    RelType("protects", "protects", ["security_control"], ANY, "protected by"),
]}


def entity_type(key: str) -> EntityType:
    if key not in ENTITY_TYPES:
        raise ValueError(f"Unknown entity type: {key}")
    return ENTITY_TYPES[key]


def validate_relationship(rel_type: str, source_type: str, target_type: str) -> None:
    if rel_type not in REL_TYPES:
        raise ValueError(f"Unknown relationship type: {rel_type}")
    r = REL_TYPES[rel_type]
    if r.sources != ANY and source_type not in r.sources:
        raise ValueError(f"'{rel_type}' cannot start from {source_type}")
    if r.targets != ANY and target_type not in r.targets:
        raise ValueError(f"'{rel_type}' cannot point to {target_type}")


# Cross-type attributes kept as-is: catalog identity, inferred category, tags, placeholders
RESERVED_ATTRS = {"catalog_key", "category", "tags", "placeholder", "extra"}


def clean_attributes(type_key: str, attrs: dict) -> dict:
    """Keep known attributes and validate enum values. Unknown keys are preserved under 'extra'."""
    et = entity_type(type_key)
    out: dict = {}
    extra: dict = {}
    for k, v in (attrs or {}).items():
        if v in (None, ""):
            continue
        if k in RESERVED_ATTRS:
            out[k] = v
            continue
        a = et.attr(k)
        if not a:
            extra[k] = v
            continue
        if a.kind == "enum" and a.options and v not in a.options:
            extra[k] = v
            continue
        if a.kind == "number":
            try:
                v = float(str(v).replace(",", "").replace("$", ""))
                v = int(v) if v.is_integer() else v
            except ValueError:
                extra[k] = v
                continue
        out[k] = v
    if extra:
        out.setdefault("extra", {}).update(extra)
    return out


def missing_key_attributes(type_key: str, attrs: dict) -> list[Attr]:
    et = ENTITY_TYPES.get(type_key)
    if not et:
        return []
    missing = [et.attr(k) for k in et.key_attrs if attrs.get(k) in (None, "", [])]
    return sorted([m for m in missing if m], key=lambda a: -a.weight)


def completeness(type_key: str, attrs: dict) -> float:
    et = ENTITY_TYPES.get(type_key)
    if not et or not et.key_attrs:
        return 1.0
    total = sum((et.attr(k).weight if et.attr(k) else 1) for k in et.key_attrs)
    have = sum((et.attr(k).weight if et.attr(k) else 1) for k in et.key_attrs if attrs.get(k) not in (None, "", []))
    return round(have / total, 3) if total else 1.0


def metamodel_dict() -> dict:
    return {
        "entity_types": [
            {"key": t.key, "label": t.label, "plural": t.plural, "domain": t.domain, "lifecycle": t.lifecycle,
             "key_attrs": t.key_attrs,
             "attrs": [{"name": a.name, "label": a.label, "options": a.options, "kind": a.kind} for a in t.attrs]}
            for t in ENTITY_TYPES.values()
        ],
        "relationship_types": [
            {"key": r.key, "label": r.label, "inverse_label": r.inverse_label, "sources": r.sources, "targets": r.targets}
            for r in REL_TYPES.values()
        ],
        "statuses": STATUSES, "states": STATES, "lifecycles": LIFECYCLES, "domains": DOMAINS,
    }
