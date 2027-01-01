import { useEffect, useState } from "react";
import type { ExplainResponse, PredictionResponse, TransactionRecord } from "./api/types";
import { AppShell } from "./components/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AboutDataStackPage } from "./pages/AboutDataStackPage";
import { FraudInvestigationPage } from "./pages/FraudInvestigationPage";
import { LiveFraudDetectionPage } from "./pages/LiveFraudDetectionPage";
import { OverviewPage } from "./pages/OverviewPage";
import { SystemHealthPage } from "./pages/SystemHealthPage";
import { TransactionsPage } from "./pages/TransactionsPage";
import { getRouteDef, parseRouteFromHash, type RouteId } from "./utils/routes";

export function App() {
  const [route, setRoute] = useState<RouteId>(() => parseRouteFromHash(window.location.hash));
  const [selectedTx, setSelectedTx] = useState<TransactionRecord | null>(null);
  const [lastPrediction, setLastPrediction] = useState<PredictionResponse | null>(null);
  const [lastExplanation, setLastExplanation] = useState<ExplainResponse | null>(null);

  useEffect(() => {
    function onHashChange() {
      setRoute(parseRouteFromHash(window.location.hash));
    }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  function navigate(next: RouteId) {
    setRoute(next);
    const targetHash = getRouteDef(next).path;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
  }

  function handleSelectTransaction(record: TransactionRecord) {
    if (selectedTx?.event_id !== record.event_id) {
      setSelectedTx(record);
      setLastPrediction(null);
      setLastExplanation(null);
    }
  }

  function handleInvestigate(record: TransactionRecord) {
    handleSelectTransaction(record);
    navigate("investigation");
  }

  function renderPage() {
    switch (route) {
      case "overview":
        return <OverviewPage onNavigate={navigate} />;
      case "fraud-detection":
        return (
          <LiveFraudDetectionPage
            onInvestigate={handleInvestigate}
            onExplain={handleInvestigate}
          />
        );
      case "transactions":
        return (
          <TransactionsPage
            selectedEventId={selectedTx?.event_id ?? null}
            onSelectTransaction={handleSelectTransaction}
            onInvestigate={handleInvestigate}
          />
        );
      case "investigation":
        return (
          <FraudInvestigationPage
            selectedTransaction={selectedTx}
            onSelectTransaction={handleSelectTransaction}
            lastPrediction={lastPrediction}
            onPredictionResult={setLastPrediction}
            lastExplanation={lastExplanation}
            onExplanationResult={setLastExplanation}
          />
        );
      case "system-health":
        return <SystemHealthPage />;
      case "about":
        return <AboutDataStackPage />;
    }
  }

  return (
    <AppShell activeRoute={route} onNavigate={navigate}>
      <ErrorBoundary key={route}>{renderPage()}</ErrorBoundary>
    </AppShell>
  );
}
