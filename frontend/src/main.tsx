import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import "./index.css";
import { SessionProvider, useSession } from "./lib/session";
import { AdminPage } from "./pages/Admin";
import { AgentPage } from "./pages/Agent";
import { AnalysisPage } from "./pages/Analysis";
import { ApplicationsPage } from "./pages/Applications";
import { AuthPage } from "./pages/Auth";
import { BusinessPage } from "./pages/Business";
import { GapsPage } from "./pages/Gaps";
import { GovernancePage } from "./pages/Governance";
import { InformationPage } from "./pages/Information";
import { IntegrationPage } from "./pages/Integration";
import { OverviewPage } from "./pages/Overview";
import { PartnerPage } from "./pages/Partner";
import { PlatformPage } from "./pages/Platform";
import { ReportsPage } from "./pages/Reports";
import { RepositoryPage } from "./pages/Repository";
import { RoadmapPage } from "./pages/Roadmap";
import { TechnologyPage } from "./pages/Technology";
import { NoWorkspace } from "./pages/NoWorkspace";
import { MfaRequired } from "./pages/MfaRequired";

function App() {
  const { session } = useSession();
  if (!session) return <AuthPage />;
  if (session.mfa_required_by_workspace) return <MfaRequired />;
  if (!session.current_workspace) {
    // Operators and partner users may have no customer workspace: only non-workspace areas are available.
    return (
      <Layout>
        <Routes>
          {session.user.is_platform_admin && <Route path="/platform" element={<PlatformPage />} />}
          <Route path="/partner" element={<PartnerPage />} />
          <Route path="*" element={session.user.is_platform_admin ? <PlatformPage /> : <NoWorkspace />} />
        </Routes>
      </Layout>
    );
  }
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/agent" element={<AgentPage />} />
        <Route path="/business" element={<BusinessPage />} />
        <Route path="/applications" element={<ApplicationsPage />} />
        <Route path="/information" element={<InformationPage />} />
        <Route path="/integration" element={<IntegrationPage />} />
        <Route path="/technology" element={<TechnologyPage />} />
        <Route path="/repository" element={<RepositoryPage />} />
        <Route path="/analysis" element={<AnalysisPage />} />
        <Route path="/gaps" element={<GapsPage />} />
        <Route path="/roadmap" element={<RoadmapPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/governance" element={<GovernancePage />} />
        <Route path="/admin" element={<AdminPage />} />
        <Route path="/platform" element={<PlatformPage />} />
        <Route path="/partner" element={<PartnerPage />} />
        <Route path="*" element={<OverviewPage />} />
      </Routes>
    </Layout>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <SessionProvider>
        <App />
      </SessionProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
