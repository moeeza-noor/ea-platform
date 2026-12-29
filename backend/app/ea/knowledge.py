"""Enterprise architecture knowledge layer.

Structured reference knowledge used by the agents in addition to (or instead of)
an LLM: a product/technology catalog, category → capability mappings,
industry knowledge packs (reference capability maps and typical application
categories), technology lifecycle facts and framework references.

This is reference knowledge, never organisational fact: anything derived from
it enters the repository as a *proposed* record with reduced confidence, or as
an "industry benchmark observation" in analysis.

Lifecycle dates are vendor-published end-of-support dates as known at the time
of writing; deployments should review them (see docs) before relying on them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Product:
    key: str
    name: str
    entity_type: str  # application | technology | cloud_service | integration_platform | security_control | data_store
    vendor: str
    category: str
    aliases: list[str] = field(default_factory=list)
    sourcing: str | None = None
    deployment: str | None = None
    tech_category: str | None = None
    capabilities: list[str] = field(default_factory=list)
    variants: list[str] = field(default_factory=list)  # editions, asked as a follow-up
    variant_question: str = ""
    eol: dict[str, str] = field(default_factory=dict)  # version → end of mainstream support (ISO)
    extra: dict = field(default_factory=dict)


CATEGORY_CAPABILITIES: dict[str, list[str]] = {
    "ERP": ["Financial Management", "Procurement", "Supply Chain Management", "Inventory Management"],
    "CRM": ["Customer Relationship Management", "Sales Management", "Marketing Management"],
    "HRIS": ["Human Capital Management", "Payroll Management", "Talent Management"],
    "HCM": ["Human Capital Management", "Payroll Management", "Talent Management"],
    "ITSM": ["IT Service Management"],
    "Core Banking": ["Deposits & Accounts", "Lending", "Customer Onboarding"],
    "Payments": ["Payments Processing"],
    "Cards": ["Card Management"],
    "Digital Banking": ["Digital Banking Channels"],
    "Collaboration": ["Employee Collaboration"],
    "Email": ["Employee Collaboration"],
    "Document Management": ["Document & Content Management"],
    "BI": ["Reporting & Analytics"],
    "Analytics": ["Reporting & Analytics"],
    "Data Warehouse": ["Reporting & Analytics", "Data Management"],
    "E-commerce": ["Digital Commerce"],
    "Marketing Automation": ["Marketing Management"],
    "Contact Center": ["Customer Service"],
    "Customer Service": ["Customer Service"],
    "Billing": ["Billing & Revenue Management"],
    "EHR": ["Clinical Care Delivery", "Patient Records Management"],
    "Policy Administration": ["Policy Administration"],
    "Claims": ["Claims Management"],
    "PLM": ["Product Lifecycle Management"],
    "MES": ["Manufacturing Execution"],
    "WMS": ["Warehouse Management"],
    "Procurement": ["Procurement"],
    "Treasury": ["Treasury Management"],
    "Risk": ["Risk Management"],
    "AML": ["Financial Crime & AML Compliance"],
    "GRC": ["Governance, Risk & Compliance"],
    "Project Management": ["Project & Portfolio Management"],
    "DevOps": ["Software Delivery"],
    "IAM": ["Identity & Access Management"],
    "Expense Management": ["Expense Management"],
    "Accounting": ["Financial Management"],
    "POS": ["Point of Sale"],
    "LMS": ["Learning Management"],
    "Lending": ["Loan Origination", "Loan Servicing"],
}

# Phrases users say → category
CATEGORY_ALIASES: dict[str, str] = {
    "erp": "ERP", "crm": "CRM", "hris": "HRIS", "hr": "HRIS", "hcm": "HCM", "human resources": "HRIS",
    "payroll": "HRIS", "itsm": "ITSM", "service desk": "ITSM", "helpdesk": "ITSM", "ticketing": "ITSM",
    "core banking": "Core Banking", "payments": "Payments", "payment": "Payments", "cards": "Cards",
    "card management": "Cards", "digital banking": "Digital Banking", "mobile banking": "Digital Banking",
    "internet banking": "Digital Banking", "online banking": "Digital Banking",
    "collaboration": "Collaboration", "email": "Email", "document management": "Document Management",
    "documents": "Document Management", "bi": "BI", "business intelligence": "BI", "reporting": "BI",
    "analytics": "Analytics", "data warehouse": "Data Warehouse", "dwh": "Data Warehouse",
    "e-commerce": "E-commerce", "ecommerce": "E-commerce", "online store": "E-commerce",
    "marketing": "Marketing Automation", "marketing automation": "Marketing Automation",
    "contact center": "Contact Center", "call center": "Contact Center", "customer service": "Customer Service",
    "customer support": "Customer Service", "billing": "Billing", "ehr": "EHR", "emr": "EHR",
    "electronic health records": "EHR", "policy administration": "Policy Administration", "claims": "Claims",
    "plm": "PLM", "mes": "MES", "warehouse management": "WMS", "wms": "WMS", "procurement": "Procurement",
    "purchasing": "Procurement", "treasury": "Treasury", "risk management": "Risk", "risk": "Risk",
    "aml": "AML", "anti-money laundering": "AML", "grc": "GRC", "compliance": "GRC",
    "project management": "Project Management", "devops": "DevOps", "source control": "DevOps",
    "identity": "IAM", "iam": "IAM", "sso": "IAM", "expenses": "Expense Management",
    "accounting": "Accounting", "finance": "Accounting", "general ledger": "Accounting", "pos": "POS",
    "point of sale": "POS", "learning": "LMS", "lms": "LMS",
    "loan": "Lending", "loans": "Lending", "lending": "Lending", "loan origination": "Lending",
}

# Phrases → technology roles (used for "X for our database / infrastructure / hosting")
TECH_ROLE_ALIASES: dict[str, str] = {
    "database": "database", "databases": "database", "core database": "database", "db": "database",
    "infrastructure": "infrastructure", "hosting": "infrastructure", "cloud": "infrastructure",
    "servers": "infrastructure", "data center": "infrastructure", "operating system": "operating_system",
    "middleware": "middleware", "integration": "integration", "api gateway": "integration",
    "messaging": "integration", "monitoring": "monitoring", "security": "security", "backup": "backup",
    "virtualization": "virtualization", "containers": "container_platform", "storage": "storage",
}


def P(key, name, etype, vendor, category, aliases=(), **kw) -> Product:
    return Product(key=key, name=name, entity_type=etype, vendor=vendor, category=category,
                   aliases=[name.lower(), *[a.lower() for a in aliases]], **kw)


SAP_VARIANTS = ["SAP S/4HANA", "SAP ECC", "SAP Business One", "SAP Business ByDesign"]

CATALOG: list[Product] = [
    # ---- ERP
    P("sap_s4hana", "SAP S/4HANA", "application", "SAP", "ERP", ["s/4hana", "s4hana", "s4 hana", "s/4 hana", "s4"],
      sourcing="cots", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("sap_ecc", "SAP ECC", "application", "SAP", "ERP", ["ecc", "sap ecc6", "ecc 6", "sap r/3", "r/3"],
      sourcing="cots", capabilities=CATEGORY_CAPABILITIES["ERP"], eol={"6.0": "2027-12-31"}),
    P("sap_b1", "SAP Business One", "application", "SAP", "ERP", ["business one", "sap b1"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("sap_bydesign", "SAP Business ByDesign", "application", "SAP", "ERP", ["bydesign"], sourcing="saas",
      deployment="saas", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("sap", "SAP", "application", "SAP", "ERP", ["sap erp"], sourcing="cots", capabilities=CATEGORY_CAPABILITIES["ERP"],
      variants=SAP_VARIANTS,
      variant_question="Which SAP solution are you using — for example S/4HANA, ECC, Business One, or another SAP product?",
      extra={"generic": True}),
    P("sap_successfactors", "SAP SuccessFactors", "application", "SAP", "HCM", ["successfactors"], sourcing="saas",
      deployment="saas", capabilities=CATEGORY_CAPABILITIES["HCM"]),
    P("sap_ariba", "SAP Ariba", "application", "SAP", "Procurement", ["ariba"], sourcing="saas", deployment="saas",
      capabilities=["Procurement"]),
    P("sap_bw", "SAP BW/4HANA", "application", "SAP", "Data Warehouse", ["sap bw", "bw/4hana"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["Data Warehouse"]),
    P("oracle_fusion", "Oracle Fusion Cloud ERP", "application", "Oracle", "ERP", ["oracle fusion", "fusion erp", "oracle cloud erp"],
      sourcing="saas", deployment="saas", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("oracle_ebs", "Oracle E-Business Suite", "application", "Oracle", "ERP", ["e-business suite", "oracle ebs", "ebs"],
      sourcing="cots", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("netsuite", "Oracle NetSuite", "application", "Oracle", "ERP", ["netsuite"], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("d365_fo", "Microsoft Dynamics 365 Finance & Operations", "application", "Microsoft", "ERP",
      ["dynamics 365 finance", "d365 f&o", "d365 finance", "dynamics ax", "dynamics 365 finance and operations"],
      sourcing="saas", deployment="saas", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("d365_bc", "Microsoft Dynamics 365 Business Central", "application", "Microsoft", "ERP", ["business central", "dynamics nav", "navision"],
      sourcing="saas", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("infor", "Infor CloudSuite", "application", "Infor", "ERP", ["infor", "infor ln", "infor m3"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["ERP"]),
    P("odoo", "Odoo", "application", "Odoo", "ERP", [], sourcing="open_source", capabilities=CATEGORY_CAPABILITIES["ERP"]),
    # ---- CRM / CX
    P("salesforce", "Salesforce", "application", "Salesforce", "CRM", ["salesforce sales cloud", "sales cloud", "sfdc"],
      sourcing="saas", deployment="saas", capabilities=CATEGORY_CAPABILITIES["CRM"],
      variants=["Sales Cloud", "Service Cloud", "Marketing Cloud", "Financial Services Cloud"],
      variant_question="Which Salesforce clouds are you using — Sales Cloud, Service Cloud, Marketing Cloud, Financial Services Cloud?"),
    P("sf_service", "Salesforce Service Cloud", "application", "Salesforce", "Customer Service", ["service cloud"],
      sourcing="saas", deployment="saas", capabilities=["Customer Service"]),
    P("d365_ce", "Microsoft Dynamics 365", "application", "Microsoft", "CRM",
      ["dynamics 365", "dynamics crm", "d365", "dynamics 365 sales", "dynamics 365 customer engagement", "ms dynamics"],
      sourcing="saas", deployment="saas", capabilities=CATEGORY_CAPABILITIES["CRM"]),
    P("hubspot", "HubSpot", "application", "HubSpot", "CRM", [], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["CRM"]),
    P("zoho_crm", "Zoho CRM", "application", "Zoho", "CRM", ["zoho"], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["CRM"]),
    P("zendesk", "Zendesk", "application", "Zendesk", "Customer Service", [], sourcing="saas", deployment="saas",
      capabilities=["Customer Service"]),
    P("genesys", "Genesys Cloud", "application", "Genesys", "Contact Center", ["genesys"], sourcing="saas",
      capabilities=["Customer Service"]),
    P("adobe_experience", "Adobe Experience Manager", "application", "Adobe", "Digital Experience", ["aem", "adobe experience manager"],
      sourcing="cots", capabilities=["Digital Channels", "Content Management"]),
    P("shopify", "Shopify", "application", "Shopify", "E-commerce", [], sourcing="saas", deployment="saas",
      capabilities=["Digital Commerce"]),
    P("magento", "Adobe Commerce (Magento)", "application", "Adobe", "E-commerce", ["magento", "adobe commerce"],
      sourcing="cots", capabilities=["Digital Commerce"]),
    # ---- HR / ITSM / workplace
    P("workday", "Workday", "application", "Workday", "HCM", ["workday hcm"], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["HCM"]),
    P("oracle_hcm", "Oracle HCM Cloud", "application", "Oracle", "HCM", ["oracle hcm"], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["HCM"]),
    P("bamboohr", "BambooHR", "application", "BambooHR", "HRIS", ["bamboo hr"], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["HRIS"]),
    P("servicenow", "ServiceNow", "application", "ServiceNow", "ITSM", ["service now", "snow itsm"], sourcing="saas",
      deployment="saas", capabilities=["IT Service Management"]),
    P("jira_sm", "Jira Service Management", "application", "Atlassian", "ITSM", ["jira service desk", "jira service management"],
      sourcing="saas", capabilities=["IT Service Management"]),
    P("jira", "Jira", "application", "Atlassian", "Project Management", ["jira software"], sourcing="saas",
      capabilities=["Project & Portfolio Management", "Software Delivery"]),
    P("confluence", "Confluence", "application", "Atlassian", "Collaboration", [], sourcing="saas",
      capabilities=["Employee Collaboration"]),
    P("m365", "Microsoft 365", "application", "Microsoft", "Collaboration", ["office 365", "o365", "microsoft office"],
      sourcing="saas", deployment="saas", capabilities=["Employee Collaboration"]),
    P("teams", "Microsoft Teams", "application", "Microsoft", "Collaboration", ["ms teams"], sourcing="saas",
      deployment="saas", capabilities=["Employee Collaboration"]),
    P("sharepoint", "Microsoft SharePoint", "application", "Microsoft", "Document Management", ["sharepoint"],
      sourcing="saas", capabilities=["Document & Content Management"]),
    P("exchange", "Microsoft Exchange", "application", "Microsoft", "Email", ["exchange server"], sourcing="cots",
      capabilities=["Employee Collaboration"], eol={"2016": "2025-10-14", "2019": "2025-10-14"}),
    P("google_workspace", "Google Workspace", "application", "Google", "Collaboration", ["g suite", "gmail"], sourcing="saas",
      deployment="saas", capabilities=["Employee Collaboration"]),
    P("slack", "Slack", "application", "Salesforce", "Collaboration", [], sourcing="saas", deployment="saas",
      capabilities=["Employee Collaboration"]),
    P("concur", "SAP Concur", "application", "SAP", "Expense Management", ["concur"], sourcing="saas", deployment="saas",
      capabilities=["Expense Management"]),
    P("coupa", "Coupa", "application", "Coupa", "Procurement", [], sourcing="saas", deployment="saas", capabilities=["Procurement"]),
    P("quickbooks", "QuickBooks", "application", "Intuit", "Accounting", [], sourcing="saas", capabilities=["Financial Management"]),
    P("xero", "Xero", "application", "Xero", "Accounting", [], sourcing="saas", deployment="saas", capabilities=["Financial Management"]),
    # ---- analytics
    P("powerbi", "Microsoft Power BI", "application", "Microsoft", "BI", ["power bi", "powerbi"], sourcing="saas",
      capabilities=["Reporting & Analytics"]),
    P("tableau", "Tableau", "application", "Salesforce", "BI", [], sourcing="cots", capabilities=["Reporting & Analytics"]),
    P("qlik", "Qlik Sense", "application", "Qlik", "BI", ["qlik", "qlikview"], sourcing="cots", capabilities=["Reporting & Analytics"]),
    P("snowflake", "Snowflake", "data_store", "Snowflake", "Data Warehouse", [], sourcing="saas", deployment="saas",
      extra={"store_type": "data_warehouse"}),
    P("databricks", "Databricks", "data_store", "Databricks", "Lakehouse", [], sourcing="saas", deployment="public_cloud",
      extra={"store_type": "lakehouse"}),
    P("teradata", "Teradata", "data_store", "Teradata", "Data Warehouse", [], sourcing="cots", extra={"store_type": "data_warehouse"}),
    # ---- banking
    P("temenos_t24", "Temenos Transact", "application", "Temenos", "Core Banking", ["t24", "temenos t24", "temenos transact", "temenos"],
      sourcing="cots", capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("finacle", "Infosys Finacle", "application", "Infosys", "Core Banking", ["finacle"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("flexcube", "Oracle FLEXCUBE", "application", "Oracle", "Core Banking", ["flexcube"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("mambu", "Mambu", "application", "Mambu", "Core Banking", [], sourcing="saas", deployment="saas",
      capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("thought_machine", "Thought Machine Vault", "application", "Thought Machine", "Core Banking", ["vault core"],
      sourcing="cots", capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("fis_profile", "FIS Profile", "application", "FIS", "Core Banking", ["fis"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["Core Banking"]),
    P("swift", "SWIFT Alliance", "application", "SWIFT", "Payments", ["swift alliance", "swift"], sourcing="cots",
      capabilities=["Payments Processing"]),
    P("actimize", "NICE Actimize", "application", "NICE", "AML", ["actimize"], sourcing="cots",
      capabilities=["Financial Crime & AML Compliance"]),
    P("calypso", "Calypso", "application", "Adenza", "Treasury", [], sourcing="cots", capabilities=["Treasury Management"]),
    P("murex", "Murex MX.3", "application", "Murex", "Treasury", ["murex"], sourcing="cots", capabilities=["Treasury Management"]),
    # ---- insurance / health / telecom / manufacturing
    P("guidewire", "Guidewire InsuranceSuite", "application", "Guidewire", "Policy Administration", ["guidewire", "policycenter", "claimcenter"],
      sourcing="cots", capabilities=["Policy Administration", "Claims Management"]),
    P("duck_creek", "Duck Creek", "application", "Duck Creek", "Policy Administration", [], sourcing="saas",
      capabilities=["Policy Administration"]),
    P("epic", "Epic", "application", "Epic Systems", "EHR", ["epic ehr", "epic systems"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["EHR"]),
    P("cerner", "Oracle Health (Cerner)", "application", "Oracle", "EHR", ["cerner", "oracle health"], sourcing="cots",
      capabilities=CATEGORY_CAPABILITIES["EHR"]),
    P("amdocs", "Amdocs", "application", "Amdocs", "Billing", [], sourcing="cots", capabilities=["Billing & Revenue Management"]),
    P("siemens_teamcenter", "Siemens Teamcenter", "application", "Siemens", "PLM", ["teamcenter"], sourcing="cots",
      capabilities=["Product Lifecycle Management"]),
    P("manhattan", "Manhattan WMS", "application", "Manhattan Associates", "WMS", ["manhattan"], sourcing="cots",
      capabilities=["Warehouse Management"]),
    # ---- dev / ops / security
    P("github", "GitHub", "technology", "Microsoft", "DevOps", ["github enterprise"], tech_category="devops"),
    P("gitlab", "GitLab", "technology", "GitLab", "DevOps", [], tech_category="devops"),
    P("jenkins", "Jenkins", "technology", "Jenkins", "DevOps", [], tech_category="devops"),
    P("azure_devops", "Azure DevOps", "technology", "Microsoft", "DevOps", ["ado", "tfs"], tech_category="devops"),
    P("splunk", "Splunk", "technology", "Splunk", "Monitoring", [], tech_category="monitoring"),
    P("datadog", "Datadog", "technology", "Datadog", "Monitoring", [], tech_category="monitoring"),
    P("dynatrace", "Dynatrace", "technology", "Dynatrace", "Monitoring", [], tech_category="monitoring"),
    P("prometheus", "Prometheus", "technology", "CNCF", "Monitoring", ["grafana"], tech_category="monitoring"),
    P("okta", "Okta", "security_control", "Okta", "IAM", [], extra={"control_area": "iam"}),
    P("entra_id", "Microsoft Entra ID", "security_control", "Microsoft", "IAM", ["azure ad", "azure active directory", "entra"],
      extra={"control_area": "iam"}),
    P("active_directory", "Active Directory", "security_control", "Microsoft", "IAM", ["ad", "ldap"], extra={"control_area": "iam"}),
    P("cyberark", "CyberArk", "security_control", "CyberArk", "PAM", [], extra={"control_area": "pam"}),
    P("crowdstrike", "CrowdStrike Falcon", "security_control", "CrowdStrike", "EDR", ["crowdstrike"], extra={"control_area": "monitoring"}),
    P("palo_alto", "Palo Alto Networks Firewall", "infrastructure", "Palo Alto Networks", "Firewall", ["palo alto"],
      extra={"infra_type": "firewall"}),
    P("fortigate", "Fortinet FortiGate", "infrastructure", "Fortinet", "Firewall", ["fortigate", "fortinet"],
      extra={"infra_type": "firewall"}),
    P("f5", "F5 BIG-IP", "infrastructure", "F5", "Load Balancer", ["f5", "big-ip"], extra={"infra_type": "load_balancer"}),
    P("cisco", "Cisco networking", "infrastructure", "Cisco", "Network", ["cisco"], extra={"infra_type": "switch"}),
    P("netapp", "NetApp", "infrastructure", "NetApp", "Storage", [], extra={"infra_type": "storage_nas"}),
    P("veeam", "Veeam Backup", "infrastructure", "Veeam", "Backup", ["veeam"], extra={"infra_type": "backup"}),
    # ---- databases
    P("oracle_db", "Oracle Database", "technology", "Oracle", "Database", ["oracle db", "oracle database", "oracle", "oracle rdbms", "oracle exadata", "exadata"],
      tech_category="database", eol={"11g": "2015-01-31", "12c": "2022-03-31", "18c": "2021-06-30", "19c": "2029-12-31", "21c": "2025-07-31", "23ai": "2031-12-31", "23c": "2031-12-31"},
      variant_question="Which Oracle Database version are you running (for example 12c, 19c or 23ai)?"),
    P("sql_server", "Microsoft SQL Server", "technology", "Microsoft", "Database", ["sql server", "mssql", "ms sql"],
      tech_category="database", eol={"2012": "2022-07-12", "2014": "2024-07-09", "2016": "2026-07-14", "2017": "2027-10-12", "2019": "2030-01-08", "2022": "2033-01-11"},
      variant_question="Which SQL Server version are you running?"),
    P("postgresql", "PostgreSQL", "technology", "PostgreSQL Global Development Group", "Database", ["postgres", "postgresql"],
      tech_category="database", eol={"11": "2023-11-09", "12": "2024-11-21", "13": "2025-11-13", "14": "2026-11-12", "15": "2027-11-11", "16": "2028-11-09", "17": "2029-11-08"}),
    P("mysql", "MySQL", "technology", "Oracle", "Database", ["mysql"], tech_category="database", eol={"5.7": "2023-10-31", "8.0": "2026-04-30"}),
    P("mariadb", "MariaDB", "technology", "MariaDB", "Database", [], tech_category="database"),
    P("db2", "IBM Db2", "technology", "IBM", "Database", ["db2"], tech_category="database"),
    P("mongodb", "MongoDB", "technology", "MongoDB", "Database", ["mongo"], tech_category="database"),
    P("sap_hana", "SAP HANA", "technology", "SAP", "Database", ["hana"], tech_category="database"),
    P("redis", "Redis", "technology", "Redis", "Database", [], tech_category="database"),
    # ---- platforms / middleware / OS
    P("windows_server", "Windows Server", "technology", "Microsoft", "Operating System", ["windows server"],
      tech_category="operating_system", eol={"2008": "2020-01-14", "2012": "2023-10-10", "2016": "2027-01-12", "2019": "2029-01-09", "2022": "2031-10-14"}),
    P("rhel", "Red Hat Enterprise Linux", "technology", "Red Hat", "Operating System", ["rhel", "red hat"],
      tech_category="operating_system", eol={"6": "2020-11-30", "7": "2024-06-30", "8": "2029-05-31", "9": "2032-05-31"}),
    P("centos", "CentOS", "technology", "Red Hat", "Operating System", [], tech_category="operating_system",
      eol={"6": "2020-11-30", "7": "2024-06-30", "8": "2021-12-31"}),
    P("ubuntu", "Ubuntu Linux", "technology", "Canonical", "Operating System", ["ubuntu"], tech_category="operating_system",
      eol={"16.04": "2021-04-30", "18.04": "2023-05-31", "20.04": "2025-05-31", "22.04": "2027-06-01", "24.04": "2029-05-31"}),
    P("aix", "IBM AIX", "technology", "IBM", "Operating System", ["aix"], tech_category="operating_system"),
    P("vmware", "VMware vSphere", "technology", "Broadcom", "Virtualization", ["vmware", "vsphere", "esxi"],
      tech_category="virtualization", eol={"6.7": "2022-10-15", "7.0": "2025-10-02", "8.0": "2027-10-11"}),
    P("hyperv", "Microsoft Hyper-V", "technology", "Microsoft", "Virtualization", ["hyper-v"], tech_category="virtualization"),
    P("kubernetes", "Kubernetes", "technology", "CNCF", "Container Platform", ["k8s", "aks", "eks", "gke"], tech_category="container_platform"),
    P("openshift", "Red Hat OpenShift", "technology", "Red Hat", "Container Platform", ["openshift"], tech_category="container_platform"),
    P("docker", "Docker", "technology", "Docker", "Container Platform", [], tech_category="container_platform"),
    P("weblogic", "Oracle WebLogic", "technology", "Oracle", "Application Server", ["weblogic"], tech_category="application_server"),
    P("websphere", "IBM WebSphere", "technology", "IBM", "Application Server", ["websphere"], tech_category="application_server"),
    P("jboss", "Red Hat JBoss EAP", "technology", "Red Hat", "Application Server", ["jboss", "wildfly"], tech_category="application_server"),
    P("tomcat", "Apache Tomcat", "technology", "Apache", "Application Server", ["tomcat"], tech_category="application_server"),
    P("iis", "Microsoft IIS", "technology", "Microsoft", "Web Server", ["iis"], tech_category="web_server"),
    P("nginx", "NGINX", "technology", "F5", "Web Server", [], tech_category="web_server"),
    P("java", "Java", "technology", "Oracle", "Programming Language", ["jdk"], tech_category="programming_language",
      eol={"8": "2030-12-31", "11": "2032-01-31", "17": "2029-09-30"}),
    P("dotnet", ".NET", "technology", "Microsoft", "Framework", [".net", "dotnet", ".net framework"], tech_category="framework"),
    P("cobol", "COBOL", "technology", "Various", "Programming Language", ["mainframe cobol"], tech_category="programming_language"),
    P("mainframe", "IBM Z Mainframe", "infrastructure", "IBM", "Mainframe", ["mainframe", "z/os", "ibm z"],
      extra={"infra_type": "physical_server"}),
    # ---- integration
    P("mulesoft", "MuleSoft Anypoint", "integration_platform", "Salesforce", "Integration", ["mulesoft", "anypoint"],
      extra={"platform_type": "ipaas"}),
    P("boomi", "Boomi", "integration_platform", "Boomi", "Integration", ["dell boomi"], extra={"platform_type": "ipaas"}),
    P("kafka", "Apache Kafka", "integration_platform", "Apache", "Event Streaming", ["kafka", "confluent"],
      extra={"platform_type": "event_streaming"}),
    P("rabbitmq", "RabbitMQ", "integration_platform", "Broadcom", "Message Broker", ["rabbitmq"], extra={"platform_type": "message_broker"}),
    P("ibm_mq", "IBM MQ", "integration_platform", "IBM", "Message Broker", ["ibm mq", "websphere mq", "mq series"],
      extra={"platform_type": "message_broker"}),
    P("tibco", "TIBCO BusinessWorks", "integration_platform", "TIBCO", "ESB", ["tibco"], extra={"platform_type": "esb"}),
    P("ibm_iib", "IBM App Connect (IIB)", "integration_platform", "IBM", "ESB", ["iib", "app connect", "integration bus"],
      extra={"platform_type": "esb"}),
    P("oracle_osb", "Oracle Service Bus", "integration_platform", "Oracle", "ESB", ["osb", "oracle service bus", "oracle soa"],
      extra={"platform_type": "esb"}),
    P("apigee", "Google Apigee", "integration_platform", "Google", "API Gateway", ["apigee"], extra={"platform_type": "api_gateway"}),
    P("kong", "Kong Gateway", "integration_platform", "Kong", "API Gateway", ["kong"], extra={"platform_type": "api_gateway"}),
    P("azure_apim", "Azure API Management", "integration_platform", "Microsoft", "API Gateway", ["apim", "azure api management"],
      extra={"platform_type": "api_gateway"}),
    P("informatica", "Informatica", "integration_platform", "Informatica", "ETL", ["informatica powercenter"], extra={"platform_type": "etl"}),
    P("ssis", "SQL Server Integration Services", "integration_platform", "Microsoft", "ETL", ["ssis"], extra={"platform_type": "etl"}),
    # ---- cloud
    P("azure", "Microsoft Azure", "cloud_service", "Microsoft", "Cloud", ["azure", "microsoft azure"], extra={"provider": "azure"},
      variant_question="Which Azure services and regions do you use, and which workloads run there?"),
    P("aws", "Amazon Web Services", "cloud_service", "Amazon", "Cloud", ["aws", "amazon web services", "ec2", "s3"],
      extra={"provider": "aws"}, variant_question="Which AWS services and regions do you use, and which workloads run there?"),
    P("gcp", "Google Cloud Platform", "cloud_service", "Google", "Cloud", ["gcp", "google cloud"], extra={"provider": "gcp"}),
    P("oci", "Oracle Cloud Infrastructure", "cloud_service", "Oracle", "Cloud", ["oci", "oracle cloud infrastructure"],
      extra={"provider": "oracle_cloud"}),
]

_ALIAS_INDEX: list[tuple[str, Product]] = sorted(
    ((alias, p) for p in CATALOG for alias in p.aliases), key=lambda t: -len(t[0])
)
_BY_KEY = {p.key: p for p in CATALOG}
_AMBIGUOUS_SHORT = {"ad", "ado", "ebs", "s4", "fis", "mq", "hana", "epic", "d365", "oracle", "swift", "iis", "aks", "eks", "gke"}


def product(key: str) -> Product | None:
    return _BY_KEY.get(key)


def find_products(text: str) -> list[tuple[Product, int, int]]:
    """Return catalog products mentioned in text as (product, start, end), longest alias wins."""
    lower = text.lower()
    taken: list[tuple[int, int]] = []
    found: list[tuple[Product, int, int]] = []
    for alias, p in _ALIAS_INDEX:
        pattern = r"(?<![\w/])" + re.escape(alias) + r"(?![\w/])"
        for m in re.finditer(pattern, lower):
            s, e = m.span()
            if any(not (e <= ts or s >= te) for ts, te in taken):
                continue
            if alias in _AMBIGUOUS_SHORT:
                original = text[s:e]
                # short tokens must appear capitalised to count (e.g. "AD", "Epic", "Oracle")
                if original.islower():
                    continue
            taken.append((s, e))
            found.append((p, s, e))
    found.sort(key=lambda t: t[1])
    # de-duplicate same product
    seen, out = set(), []
    for p, s, e in found:
        if p.key not in seen:
            seen.add(p.key)
            out.append((p, s, e))
    return out


def match_variant(product_: Product, answer: str) -> Product | None:
    """For a generic product (e.g. 'SAP'), resolve an edition answer like 'S/4HANA'."""
    for p, _, _ in find_products(answer):
        if p.vendor == product_.vendor and p.key != product_.key:
            return p
    return None


def lifecycle_status(product_: Product | None, version: str | None, today: str) -> tuple[str, str | None]:
    """Return (support_status, end_of_support) for a catalog product version."""
    if not product_ or not version or not product_.eol:
        return "unknown", None
    v = str(version).lower().replace(" ", "")
    for known, date in sorted(product_.eol.items(), key=lambda kv: -len(kv[0])):
        if v == known.lower() or v.startswith(known.lower()):
            return ("end_of_life" if date < today else "supported"), date
    return "unknown", None


# --------------------------------------------------------------------------- industry packs

@dataclass
class IndustryPack:
    key: str
    label: str
    keywords: list[str]
    capabilities: dict[str, list[str]]  # L1 → L2
    typical_categories: list[str]  # application categories commonly found
    regulations: list[str]
    discovery_questions: list[str]


INDUSTRY_PACKS: dict[str, IndustryPack] = {p.key: p for p in [
    IndustryPack("banking", "Banking", ["bank", "banking", "fintech", "lender", "credit union", "microfinance"], {
        "Customer Management": ["Customer Onboarding", "KYC", "Customer Relationship Management", "Customer Service"],
        "Retail Banking": ["Deposits & Accounts", "Retail Lending", "Mortgages", "Wealth Management"],
        "Corporate Banking": ["Corporate Lending", "Trade Finance", "Cash Management"],
        "Digital Banking": ["Digital Banking Channels", "Open Banking APIs"],
        "Payments": ["Payments Processing", "Card Management", "Clearing & Settlement"],
        "Lending": ["Loan Origination", "Loan Servicing", "Collections"],
        "Risk Management": ["Credit Risk", "Market Risk", "Operational Risk", "Risk Management"],
        "Compliance": ["Financial Crime & AML Compliance", "Regulatory Reporting", "Governance, Risk & Compliance"],
        "Treasury": ["Treasury Management", "Asset & Liability Management"],
        "Finance & Support": ["Financial Management", "Human Capital Management", "Procurement", "IT Service Management"],
        "Data & Analytics": ["Reporting & Analytics", "Data Management"],
    }, ["Core Banking", "Digital Banking", "Payments", "Cards", "CRM", "AML", "Risk", "Treasury", "ERP", "BI"],
        ["Basel III/IV", "AML/CFT", "PCI DSS", "GDPR / local data protection", "Central bank regulations"],
        ["Which core banking platform runs your accounts and lending?",
         "How do customers access digital banking — mobile app, internet banking, or both?",
         "Which systems handle payments, cards and AML monitoring?"]),
    IndustryPack("insurance", "Insurance", ["insurer", "insurance", "takaful", "reinsurance"], {
        "Product & Underwriting": ["Product Management", "Underwriting", "Pricing & Rating"],
        "Policy": ["Policy Administration", "Billing & Revenue Management"],
        "Claims": ["Claims Management", "Fraud Detection"],
        "Distribution": ["Agent & Broker Management", "Digital Channels", "Customer Relationship Management"],
        "Finance & Risk": ["Financial Management", "Actuarial", "Reinsurance Management", "Risk Management", "Regulatory Reporting"],
        "Support": ["Human Capital Management", "IT Service Management", "Document & Content Management"],
        "Data & Analytics": ["Reporting & Analytics", "Data Management"],
    }, ["Policy Administration", "Claims", "Billing", "CRM", "ERP", "BI", "Document Management"],
        ["Solvency II / IFRS 17", "GDPR / local data protection"],
        ["Which platform administers your policies?", "How are claims registered and processed?"]),
    IndustryPack("telecom", "Telecommunications", ["telecom", "telco", "telecommunications", "mobile operator", "isp", "carrier"], {
        "Customer": ["Customer Relationship Management", "Customer Service", "Digital Channels"],
        "Product & Offer": ["Product Catalog Management", "Order Management"],
        "Revenue": ["Billing & Revenue Management", "Mediation", "Revenue Assurance"],
        "Service & Resource": ["Service Provisioning", "Network Inventory", "Network Operations"],
        "Partners": ["Interconnect & Roaming", "Partner Management"],
        "Enterprise": ["Financial Management", "Human Capital Management", "Procurement", "IT Service Management"],
        "Data & Analytics": ["Reporting & Analytics", "Data Management"],
    }, ["Billing", "CRM", "Customer Service", "ERP", "BI", "ITSM"],
        ["Telecom regulator licensing", "Lawful interception", "Data retention"],
        ["Which BSS/OSS stack runs billing, ordering and provisioning?"]),
    IndustryPack("healthcare", "Healthcare", ["hospital", "healthcare", "clinic", "health system", "medical"], {
        "Patient Access": ["Patient Registration", "Scheduling", "Patient Portal"],
        "Clinical": ["Clinical Care Delivery", "Patient Records Management", "Laboratory", "Radiology", "Pharmacy"],
        "Revenue Cycle": ["Billing & Revenue Management", "Claims Management", "Coding"],
        "Operations": ["Supply Chain Management", "Human Capital Management", "Financial Management"],
        "Quality & Compliance": ["Clinical Quality", "Governance, Risk & Compliance"],
        "Data & Analytics": ["Reporting & Analytics", "Population Health"],
    }, ["EHR", "Billing", "ERP", "HCM", "BI"], ["HIPAA / patient privacy", "HL7 / FHIR interoperability"],
        ["Which EHR platform is used?", "How do lab, radiology and pharmacy systems integrate with it?"]),
    IndustryPack("manufacturing", "Manufacturing", ["manufacturer", "manufacturing", "factory", "plant", "industrial"], {
        "Product": ["Product Lifecycle Management", "Engineering Change Management"],
        "Supply Chain": ["Demand Planning", "Procurement", "Supply Chain Management", "Warehouse Management", "Logistics"],
        "Production": ["Production Planning", "Manufacturing Execution", "Quality Management", "Maintenance Management"],
        "Sales & Service": ["Customer Relationship Management", "Order Management", "Field Service"],
        "Enterprise": ["Financial Management", "Human Capital Management", "IT Service Management"],
        "Data & Analytics": ["Reporting & Analytics", "Industrial IoT Analytics"],
    }, ["ERP", "PLM", "MES", "WMS", "CRM", "BI"], ["ISO 9001", "Product safety regulations"],
        ["Which systems run production planning and the shop floor (MES)?"]),
    IndustryPack("retail", "Retail", ["retail", "retailer", "e-commerce", "ecommerce", "store chain", "consumer goods"], {
        "Merchandising": ["Assortment Planning", "Pricing & Promotions", "Product Information Management"],
        "Channels": ["Digital Commerce", "Point of Sale", "Order Management"],
        "Customer": ["Customer Relationship Management", "Loyalty Management", "Marketing Management", "Customer Service"],
        "Supply Chain": ["Procurement", "Inventory Management", "Warehouse Management", "Logistics"],
        "Enterprise": ["Financial Management", "Human Capital Management", "IT Service Management"],
        "Data & Analytics": ["Reporting & Analytics", "Data Management"],
    }, ["E-commerce", "POS", "ERP", "CRM", "WMS", "BI", "Marketing Automation"], ["PCI DSS", "Consumer protection"],
        ["Which platforms run your online store and in-store POS?"]),
    IndustryPack("public_sector", "Public sector", ["government", "ministry", "public sector", "municipality", "agency"], {
        "Citizen Services": ["Citizen Portal", "Case Management", "Customer Service"],
        "Programs": ["Grants Management", "Licensing & Permits", "Benefits Administration"],
        "Revenue": ["Tax & Revenue Collection", "Billing & Revenue Management"],
        "Enterprise": ["Financial Management", "Procurement", "Human Capital Management", "IT Service Management"],
        "Data & Analytics": ["Reporting & Analytics", "Data Management"],
    }, ["ERP", "CRM", "Document Management", "HCM", "BI"], ["Public procurement rules", "Records management", "Data protection"],
        ["Which systems deliver citizen-facing services?"]),
    IndustryPack("generic", "Cross-industry", [], {
        "Strategy & Governance": ["Strategy Management", "Governance, Risk & Compliance", "Project & Portfolio Management"],
        "Customer": ["Customer Relationship Management", "Sales Management", "Marketing Management", "Customer Service"],
        "Operations": ["Procurement", "Supply Chain Management", "Inventory Management"],
        "Finance": ["Financial Management", "Expense Management", "Treasury Management"],
        "People": ["Human Capital Management", "Payroll Management", "Talent Management"],
        "Technology": ["IT Service Management", "Identity & Access Management", "Software Delivery"],
        "Information": ["Reporting & Analytics", "Data Management", "Document & Content Management"],
        "Workplace": ["Employee Collaboration"],
    }, ["ERP", "CRM", "HCM", "ITSM", "BI", "Collaboration"], ["Data protection"], []),
]}


def detect_industry(text: str) -> str | None:
    lower = text.lower()
    for pack in INDUSTRY_PACKS.values():
        for kw in pack.keywords:
            if re.search(r"(?<!\w)" + re.escape(kw) + r"s?(?!\w)", lower):
                return pack.key
    return None


def capability_l1_for(l2: str, industry: str | None) -> str | None:
    for key in [industry, "generic"]:
        pack = INDUSTRY_PACKS.get(key or "")
        if not pack:
            continue
        for l1, l2s in pack.capabilities.items():
            if l2 in l2s:
                return l1
    return None


# --------------------------------------------------------------------------- frameworks

FRAMEWORKS = {
    "togaf": {
        "name": "TOGAF Standard",
        "summary": "An EA framework from The Open Group. Its Architecture Development Method (ADM) cycles through "
                   "Preliminary, A Vision, B Business, C Information Systems (Data & Application), D Technology, "
                   "E Opportunities & Solutions, F Migration Planning, G Implementation Governance and H Change "
                   "Management, with Requirements Management at the centre.",
        "used_for": "Structuring discovery phases (B–D), gap analysis (E) and roadmap planning (F).",
    },
    "archimate": {
        "name": "ArchiMate",
        "summary": "A modelling language with Strategy, Business, Application, Technology, Physical and "
                   "Implementation & Migration layers, and relationship types such as serving, realization, "
                   "assignment, access, flow and triggering.",
        "used_for": "The repository's entity layers and relationship semantics map onto ArchiMate concepts.",
    },
    "time": {
        "name": "Gartner TIME model",
        "summary": "Classifies applications by business value and technical fit: Tolerate (high fit, low value), "
                   "Invest (high value, high fit), Migrate (high value, low fit) and Eliminate (low value, low fit).",
        "used_for": "Application portfolio assessment and rationalisation.",
    },
    "it4it": {
        "name": "IT4IT",
        "summary": "A reference architecture for managing the business of IT through value streams: Strategy to "
                   "Portfolio, Requirement to Deploy, Request to Fulfil and Detect to Correct.",
        "used_for": "Structuring IT capabilities and IT operating-model gaps.",
    },
    "cobit": {
        "name": "COBIT",
        "summary": "A framework for governance and management of enterprise information and technology with "
                   "governance (EDM) and management (APO, BAI, DSS, MEA) objectives.",
        "used_for": "Governance and control assessment in the governance agent.",
    },
}

CONCEPTS = {
    "business capability": "What the organisation does (or needs to be able to do), independent of who does it or how. Capabilities are stable over time and are the anchor for mapping applications and investments.",
    "capability map": "A hierarchical view (L1/L2/L3) of all business capabilities, often heat-mapped by maturity, criticality or application coverage.",
    "as-is": "The current-state architecture: what exists today.",
    "to-be": "The target-state architecture: what the organisation wants to have in the future. It is kept separate from AS-IS.",
    "gap analysis": "Comparison of AS-IS and TO-BE to identify what must be added, changed or removed.",
    "application rationalization": "Reducing cost and complexity by retiring, consolidating or replacing applications, typically using TIME classification and capability overlap.",
    "system of record": "The authoritative source (master) for a data entity.",
    "data lineage": "The path data follows from its origin through transformations to its consumers.",
    "architecture principle": "A general rule guiding architecture decisions, with rationale and implications.",
}
