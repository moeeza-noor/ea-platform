"""End-to-end conversational discovery through the real API."""
from conftest import say


def entities(client, h, **params):
    r = client.get("/api/entities", headers=h, params=params)
    assert r.status_code == 200
    return r.json()


def by_name(items, name):
    return next((e for e in items if e["name"] == name), None)


def test_discovery_interview_builds_repository(client, owner):
    h, conv = owner["h"], owner["conv"]
    events = say(client, h, conv, "We are currently using SAP for ERP, Salesforce for CRM, Oracle for our core database, "
                                  "and Microsoft Azure for some of our infrastructure.")
    kinds = [e["type"] for e in events]
    assert "activity" in kinds and "proposal" in kinds and "token" in kinds
    labels = [e["label"] for e in events if e["type"] == "activity"]
    assert "Identifying architecture entities" in labels and "Preparing repository updates" in labels
    done = events[-1]
    # Structured records exist as proposed drafts, never silently verified
    ents = entities(client, h)
    sap, sf, ora, az = (by_name(ents, n) for n in ("SAP", "Salesforce", "Oracle Database", "Microsoft Azure"))
    assert sap and sf and ora and az
    assert {e["status"] for e in (sap, sf, ora, az)} == {"proposed"}
    assert sap["entity_type"] == "application" and sap["attributes"]["category"] == "ERP"
    assert sf["attributes"]["deployment"] == "saas" and sf["attributes"]["vendor"] == "Salesforce"
    assert ora["entity_type"] == "technology" and ora["attributes"]["tech_category"] == "database"
    assert az["entity_type"] == "cloud_service" and az["attributes"]["provider"] == "azure"
    # Capability mapping inferred with reduced confidence
    caps = entities(client, h, entity_type="business_capability")
    assert by_name(caps, "Customer Relationship Management")
    detail = client.get(f"/api/entities/{sf['id']}", headers=h).json()
    supports = [r for r in detail["relationships"] if r["rel_type"] == "supports"]
    assert supports and all(r["confidence"] < 0.7 for r in supports)
    # Traceability: source message + evidence recorded
    assert sap["source"] == "conversation" and "evidence" in sap["source_ref"]
    # Context-aware follow-up: the generic SAP record triggers the edition question first
    assert "S/4HANA" in done["questions"][0]["text"]
    assert "proposed" in done["content"]

    # The answer is applied to the right record
    done = say(client, h, conv, "S/4HANA")[-1]
    ents = entities(client, h)
    assert by_name(ents, "SAP") is None
    s4 = by_name(ents, "SAP S/4HANA")
    assert s4 and s4["id"] == sap["id"] and s4["attributes"]["product"] == "SAP S/4HANA"
    assert s4["version"] >= 2
    assert any("deployed" in q["text"] for q in done["questions"])

    done = say(client, h, conv, "It's on-premise in our own data centre")[-1]
    s4 = client.get(f"/api/entities/{sap['id']}", headers=h).json()["entity"]
    assert s4["attributes"]["deployment"] == "on_premises"
    versions = client.get(f"/api/entities/{sap['id']}", headers=h).json()["versions"]
    assert len(versions) >= 3


def test_approval_workflow_and_change_requires_approval(client, owner):
    h, conv = owner["h"], owner["conv"]
    events = say(client, h, conv, "We use Salesforce for CRM.")
    prop = next(e for e in events if e["type"] == "proposal")["proposal"]
    r = client.post(f"/api/proposals/{prop['id']}/decide", json={"all": "approve"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    sf = by_name(entities(client, h), "Salesforce")
    assert sf["status"] == "verified"

    events = say(client, h, conv, "We have migrated our CRM from Salesforce to Dynamics 365.")
    prop = next(e for e in events if e["type"] == "proposal")["proposal"]
    supersede = next(o for o in prop["operations"] if o["kind"] == "supersede")
    assert supersede["decision"] == "pending" and supersede["requires_approval"]
    # Not applied until approved: Salesforce is untouched
    assert by_name(entities(client, h), "Salesforce")["status"] == "verified"
    assert "approval" in events[-1]["content"]
    d365 = by_name(entities(client, h), "Microsoft Dynamics 365")
    assert d365 and d365["status"] == "proposed"

    r = client.post(f"/api/proposals/{prop['id']}/decide", json={"decisions": {supersede["id"]: "approve"}}, headers=h)
    assert r.status_code == 200
    old = next(e for e in entities(client, h, include_inactive=True) if e["name"] == "Salesforce")
    assert old["status"] == "superseded" and old["lifecycle"] == "retired"
    rels = client.get(f"/api/entities/{d365['id']}", headers=h).json()["relationships"]
    assert any(r["rel_type"] == "replaces" for r in rels)
    assert any(r["rel_type"] == "supports" for r in rels)  # capability relationships carried over
    audit = client.get("/api/audit", headers=h).json()
    assert any(a["action"] == "proposal.decide" for a in audit)
    assert any(a["actor_type"] == "agent" for a in audit)


def test_to_be_is_kept_separate_from_as_is(client, owner):
    h, conv = owner["h"], owner["conv"]
    say(client, h, conv, "We use SAP S/4HANA for ERP.")
    done = say(client, h, conv, "We want to reduce our application landscape, migrate more workloads to cloud, "
                                "standardize databases, and modernize our customer-facing applications.")[-1]
    objs = entities(client, h, entity_type="objective")
    assert len(objs) == 4 and all(o["state"] == "to_be" for o in objs)
    themes = {o["attributes"]["theme"] for o in objs}
    assert {"cloud_adoption", "standardization"} <= themes
    as_is = entities(client, h, state="as_is")
    assert all(e["entity_type"] != "objective" for e in as_is)
    assert by_name(as_is, "SAP S/4HANA")["state"] == "as_is"
    assert "TO-BE" in done["content"]


def test_continuous_updates(client, owner):
    h, conv = owner["h"], owner["conv"]
    say(client, h, conv, "We run Oracle 19c for our core database.")
    ora = by_name(entities(client, h), "Oracle Database")
    assert ora["attributes"]["version"] == "19c" and ora["attributes"]["support_status"] == "supported"
    say(client, h, conv, "We have upgraded our database to Oracle 23c.")
    ora = by_name(entities(client, h), "Oracle Database")
    assert ora["attributes"]["version"] == "23c"
    # introduce a new application → placeholder + name question, then name it
    done = say(client, h, conv, "We have introduced a new digital banking application.")[-1]
    assert any(q["kind"] == "name" for q in done["questions"])
    say(client, h, conv, "It's called Nova, built in-house.")
    nova = by_name(entities(client, h), "Nova")
    assert nova and nova["attributes"]["sourcing"] == "custom"
    # ambiguous move asks which applications
    done = say(client, h, conv, "We have migrated three applications to Azure.")[-1]
    assert any(q["kind"] == "move_subjects" for q in done["questions"])
    say(client, h, conv, "Nova")
    nova = by_name(entities(client, h), "Nova")
    assert nova["attributes"]["deployment"] == "public_cloud"
    rels = client.get(f"/api/entities/{nova['id']}", headers=h).json()["relationships"]
    assert any(r["rel_type"] == "hosted_on" and r["other"]["name"] == "Microsoft Azure" for r in rels)


def test_relationships_queries_and_analysis(client, owner):
    h, conv = owner["h"], owner["conv"]
    say(client, h, conv, "We are a retail bank with 2,500 employees operating in Pakistan and the UAE.")
    say(client, h, conv, "We use Temenos T24 for core banking and Salesforce for CRM.")
    say(client, h, conv, "Salesforce integrates with Temenos T24 via REST APIs in real time.")
    say(client, h, conv, "Customer data is mastered in Temenos T24.")
    integ = client.get("/api/dashboards/integration", headers=h).json()
    assert integ["total"] == 1 and integ["by_protocol"] == {"rest": 1}
    info = client.get("/api/dashboards/information", headers=h).json()
    assert info["data_entities"][0]["masters"] == ["Temenos Transact"]
    answer = say(client, h, conv, "How many applications do we have?")[-1]["content"]
    assert "**2**" in answer
    answer = say(client, h, conv, "Find gaps in our architecture")[-1]["content"]
    assert "finding" in answer
    f = client.get("/api/analysis/findings", headers=h).json()["findings"]
    rules = {x["rule"] for x in f}
    assert "industry_benchmark" in rules  # banking pack comparison
    assert all(x["evidence"] is not None and x["classification"] for x in f)
    ov = client.get("/api/dashboards/overview", headers=h).json()
    assert ov["counts"]["applications"] == 2 and ov["industry"] == "banking"


def test_generic_remention_and_aspiration_are_not_misread(client, owner):
    """Regression: 'SAP' mentioned after it was identified as S/4HANA must not create a second SAP record, and a
    goal statement must not be consumed as the answer to an open deployment question."""
    h, conv = owner["h"], owner["conv"]
    say(client, h, conv, "We use SAP for finance and Salesforce for CRM.")
    say(client, h, conv, "S/4HANA")
    say(client, h, conv, "Salesforce sends customer data to SAP every night via REST API.")
    apps = entities(client, h, entity_type="application")
    sap_like = [a for a in apps if a["name"].startswith("SAP")]
    assert [a["name"] for a in sap_like] == ["SAP S/4HANA"]
    pending = client.get(f"/api/conversations/{conv}", headers=h).json()["pending"]
    assert not any("Which SAP solution" in q["text"] for q in pending)
    before = by_name(entities(client, h), "SAP S/4HANA")["attributes"].get("deployment")
    say(client, h, conv, "We want to move to the cloud and standardize our databases by 2027.")
    after = by_name(entities(client, h), "SAP S/4HANA")["attributes"].get("deployment")
    assert after == before
    assert len(entities(client, h, entity_type="objective")) == 2
