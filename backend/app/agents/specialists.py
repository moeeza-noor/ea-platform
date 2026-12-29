"""Specialist EA agents.

Each agent owns a set of entity types and knows how to enrich mentions with
reference knowledge, which follow-up questions matter for its domain, and how
to explain its reasoning. Agents never write to the database: they return
proposal operations which the repository service applies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..ea import knowledge as kb
from ..ea import metamodel as mm


@dataclass
class Question:
    text: str
    kind: str  # variant | attribute | choose_entity | move_subjects | name
    priority: int
    entity_id: str | None = None
    entity_ref: str | None = None
    attribute: str | None = None
    options: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    agent: str = ""

    def to_dict(self) -> dict:
        return {"text": self.text, "kind": self.kind, "priority": self.priority, "entity_id": self.entity_id,
                "entity_ref": self.entity_ref, "attribute": self.attribute, "options": self.options,
                "data": self.data, "agent": self.agent}


class Agent:
    key = "base"
    label = "Agent"
    owns: set[str] = set()
    description = ""

    def enrich(self, mention: dict, ctx) -> dict:
        return mention

    def follow_ups(self, entity: dict, ctx) -> list[Question]:
        """Questions about missing key attributes, phrased like an architect would ask them."""
        qs = []
        et = mm.ENTITY_TYPES.get(entity["entity_type"])
        if not et:
            return qs
        attrs = entity.get("attributes", {})
        for a in mm.missing_key_attributes(entity["entity_type"], attrs):
            if not a.question or self.skip_attribute(entity, a.name, ctx):
                continue
            qs.append(Question(text=self.phrase(entity, a), kind="attribute", priority=a.weight * 10,
                               entity_id=entity.get("id"), attribute=a.name, options=a.options, agent=self.key))
        return qs

    def skip_attribute(self, entity: dict, attr: str, ctx) -> bool:
        return False

    def phrase(self, entity: dict, a: mm.Attr) -> str:
        return f"For {entity['name']}: {a.question}"


class BusinessAgent(Agent):
    key = "business"
    label = "Business Architecture Agent"
    owns = {"organization", "business_unit", "business_capability", "business_process", "business_service",
            "value_stream", "stakeholder", "objective", "regulation"}
    description = "Strategy discovery, capability mapping, industry analysis and business gaps."

    def phrase(self, entity, a):
        if entity["entity_type"] == "organization":
            return a.question
        if entity["entity_type"] == "objective":
            return f"For the objective “{entity['name']}”: {a.question}"
        return super().phrase(entity, a)

    def skip_attribute(self, entity, attr, ctx):
        return entity["entity_type"] == "business_capability"  # inferred capabilities are validated in review, not interrogated

    def industry_questions(self, ctx) -> list[Question]:
        industry = ctx.industry
        if not industry or industry not in kb.INDUSTRY_PACKS:
            return []
        pack = kb.INDUSTRY_PACKS[industry]
        cats = {e.attributes.get("category") for e in ctx.repo.find(entity_type="application")}
        out = []
        for i, q in enumerate(pack.discovery_questions):
            out.append(Question(text=q, kind="open", priority=15 - i, agent=self.key, data={"industry": industry, "index": i}))
        # if the typical core system is captured, deprioritise its question
        if pack.typical_categories and pack.typical_categories[0] in cats and out:
            out.pop(0)
        return out


class ApplicationAgent(Agent):
    key = "application"
    label = "Application Architecture Agent"
    owns = {"application", "application_component"}
    description = "Application inventory, classification, capability mapping, redundancy and rationalisation."

    def enrich(self, m, ctx):
        prod = kb.product(m.get("catalog_key") or "")
        attrs = m.setdefault("attributes", {})
        if prod:
            attrs.setdefault("vendor", prod.vendor)
            attrs.setdefault("category", prod.category)
            if prod.sourcing:
                attrs.setdefault("sourcing", prod.sourcing)
            if prod.deployment:
                attrs.setdefault("deployment", prod.deployment)
            if not prod.extra.get("generic"):
                attrs.setdefault("product", prod.name)
            attrs["catalog_key"] = prod.key
        elif m.get("category"):
            attrs.setdefault("category", m["category"])
        if attrs.get("sourcing") == "saas":
            attrs.setdefault("deployment", "saas")
        if m.get("category") and m["category"] != attrs.get("category") and m["category"] in kb.CATEGORY_CAPABILITIES:
            attrs["category"] = m["category"]
        caps = (prod.capabilities if prod and prod.category == attrs.get("category") else []) or kb.CATEGORY_CAPABILITIES.get(attrs.get("category") or "", [])
        m["capabilities"] = caps[:3]
        attrs.pop("lifecycle_hint", None)
        return m

    def skip_attribute(self, entity, attr, ctx):
        a = entity.get("attributes", {})
        if attr == "deployment" and a.get("sourcing") == "saas":
            return True
        if attr == "sourcing" and a.get("catalog_key"):
            return True  # known from catalog
        if attr == "vendor" and a.get("catalog_key"):
            return True
        return False

    def phrase(self, entity, a):
        name = entity["name"]
        if a.name == "deployment":
            if (entity.get("attributes", {}).get("vendor") == "SAP"):
                return f"Is {name} deployed on-premises, in a private cloud (for example RISE with SAP), or through SAP's public cloud offering?"
            return f"Is {name} deployed on-premises, in a private cloud, in a public cloud, or consumed as SaaS?"
        if a.name == "criticality":
            return f"How critical is {name} to the business — mission critical, business critical, operational or administrative?"
        if a.name == "business_owner":
            return f"Who is the business owner of {name} (person or department)?"
        if a.name == "category":
            return f"What does {name} do — what kind of application is it (for example ERP, CRM, core banking, HR)?"
        return super().phrase(entity, a)

    def variant_question(self, entity: dict) -> Question | None:
        prod = kb.product(entity.get("attributes", {}).get("catalog_key", ""))
        if not prod or not prod.variant_question:
            return None
        if prod.variants:
            generic = bool(prod.extra.get("generic"))
            if not generic and entity.get("attributes", {}).get("modules"):
                return None
            return Question(text=prod.variant_question, kind="variant", priority=100 if generic else 35,
                            entity_id=entity.get("id"), options=prod.variants, agent=self.key,
                            attribute=None if generic else "modules", data={"catalog_key": prod.key, "generic": generic})
        return None


class InformationAgent(Agent):
    key = "information"
    label = "Information Architecture Agent"
    owns = {"data_entity", "data_store"}
    description = "Data inventory, data flows, ownership, lineage and information gaps."

    def enrich(self, m, ctx):
        prod = kb.product(m.get("catalog_key") or "")
        attrs = m.setdefault("attributes", {})
        if prod:
            attrs.setdefault("platform", prod.name)
            attrs["catalog_key"] = prod.key
            for k, v in prod.extra.items():
                attrs.setdefault(k, v)
        return m

    def phrase(self, entity, a):
        if entity["entity_type"] == "data_entity":
            return f"For {entity['name']} data: {a.question}"
        return super().phrase(entity, a)


class IntegrationAgent(Agent):
    key = "integration"
    label = "Integration Architecture Agent"
    owns = {"interface", "integration_platform"}
    description = "Interface inventory, API mapping, dependencies and integration complexity."

    def enrich(self, m, ctx):
        prod = kb.product(m.get("catalog_key") or "")
        attrs = m.setdefault("attributes", {})
        if prod:
            attrs.setdefault("vendor", prod.vendor)
            attrs["catalog_key"] = prod.key
            for k, v in prod.extra.items():
                attrs.setdefault(k, v)
        return m

    def relation_questions(self, rel: dict, names: tuple[str, str]) -> list[Question]:
        a = rel.get("attributes") or {}
        qs = []
        if not a.get("protocol"):
            qs.append(Question(text=f"How do {names[0]} and {names[1]} integrate — REST API, SOAP, events/messaging, file transfer or batch?",
                               kind="rel_attribute", priority=22, attribute="protocol",
                               options=mm.ENTITY_TYPES["interface"].attr("protocol").options, agent=self.key,
                               data={"relationship_id": rel.get("id")}))
        elif not a.get("frequency"):
            qs.append(Question(text=f"Is the {names[0]} → {names[1]} integration real-time or batch, and how often does it run?",
                               kind="rel_attribute", priority=18, attribute="frequency",
                               options=mm.ENTITY_TYPES["interface"].attr("frequency").options, agent=self.key,
                               data={"relationship_id": rel.get("id")}))
        return qs


class TechnologyAgent(Agent):
    key = "technology"
    label = "Technology Architecture Agent"
    owns = {"technology", "database", "infrastructure", "cloud_service", "security_control"}
    description = "Infrastructure and technology stack, lifecycle, standards and modernisation."

    def enrich(self, m, ctx):
        prod = kb.product(m.get("catalog_key") or "")
        attrs = m.setdefault("attributes", {})
        if prod:
            attrs.setdefault("vendor", prod.vendor)
            attrs["catalog_key"] = prod.key
            if prod.tech_category and m["entity_type"] == "technology":
                attrs.setdefault("tech_category", prod.tech_category)
            for k, v in prod.extra.items():
                attrs.setdefault(k, v)
            if attrs.get("version"):
                status, eos = kb.lifecycle_status(prod, attrs["version"], date.today().isoformat())
                if eos:
                    attrs["support_status"], attrs["end_of_support"] = status, eos
        if m["entity_type"] == "cloud_service":
            role = (m.get("tech_role") or "")
            if role == "infrastructure":
                attrs.setdefault("service_model", "iaas")
        attrs.pop("lifecycle_hint", None)
        return m

    def skip_attribute(self, entity, attr, ctx):
        a = entity.get("attributes", {})
        if attr in ("vendor", "tech_category") and a.get("catalog_key"):
            return True
        return False

    def phrase(self, entity, a):
        name = entity["name"]
        if a.name == "version":
            return f"Which version of {name} are you running? (I use it to check vendor support and end-of-life dates.)"
        if a.name == "deployment":
            return f"Is {name} running on-premises, in a private cloud or in a public cloud?"
        if a.name == "workloads":
            return f"Which workloads or applications run on {name}?"
        if a.name == "region":
            return f"Which {name} region(s) do you use?"
        if a.name == "service_model":
            return f"How do you use {name} — mainly IaaS (virtual machines), PaaS services, or both?"
        return super().phrase(entity, a)


class GapAnalysisAgent(Agent):
    key = "gap"
    label = "Gap Analysis Agent"
    description = "AS-IS vs TO-BE comparison, capability/application/technology/information/integration gaps, risks."


class RoadmapAgent(Agent):
    key = "roadmap"
    label = "Roadmap & Transformation Agent"
    description = "Initiatives, dependencies, prioritisation, phasing and roadmap generation."


class GovernanceAgent(Agent):
    key = "governance"
    label = "Architecture Governance Agent"
    description = "Principles, standards, compliance checks, exceptions and review workflows."


AGENTS: dict[str, Agent] = {a.key: a for a in [BusinessAgent(), ApplicationAgent(), InformationAgent(), IntegrationAgent(),
                                                TechnologyAgent(), GapAnalysisAgent(), RoadmapAgent(), GovernanceAgent()]}


def agent_for(entity_type: str) -> Agent:
    for a in AGENTS.values():
        if entity_type in a.owns:
            return a
    return AGENTS["application"]


def catalog() -> list[dict]:
    items = [{"key": "orchestrator", "label": "Enterprise Architecture Orchestrator",
              "description": "Understands intent, routes to specialists, coordinates workflows, manages approvals and composes responses.",
              "owns": []}]
    items += [{"key": a.key, "label": a.label, "description": a.description, "owns": sorted(a.owns)} for a in AGENTS.values()]
    return items
