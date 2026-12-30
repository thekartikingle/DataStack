import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  TEST_CHAMPION,
  TEST_DRIFT,
  TEST_EXPLANATION,
  TEST_MODEL_METRICS,
  TEST_POLICY,
  TEST_PREDICTION,
  TEST_TX_LIST,
} from "./fixtures";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderApp() {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false, retryDelay: 0 },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={qc}>
      <App />
    </QueryClientProvider>,
  );
}

describe("DataStack M11 Dashboard App", () => {
  beforeEach(() => {
    window.location.hash = "#/";
    vi.restoreAllMocks();
  });

  function mockDefaultApi() {
    return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/health") return jsonResponse({ status: "ok" });
      if (url === "/ready") {
        return jsonResponse({ status: "ready", serving_ready: true, database_ready: true });
      }
      if (url.startsWith("/api/v1/transactions?")) return jsonResponse(TEST_TX_LIST);
      if (url.startsWith("/api/v1/transactions/")) {
        return jsonResponse(TEST_TX_LIST.items[0]!);
      }
      if (url === "/api/v1/predict") return jsonResponse(TEST_PREDICTION);
      if (url === "/api/v1/explain") return jsonResponse(TEST_EXPLANATION);
      if (url === "/api/v1/models/champion") return jsonResponse(TEST_CHAMPION);
      if (url === "/api/v1/models/metrics") return jsonResponse(TEST_MODEL_METRICS);
      if (url === "/api/v1/drift") return jsonResponse(TEST_DRIFT);
      if (url === "/api/v1/risk/policy") return jsonResponse(TEST_POLICY);
      return jsonResponse({ detail: "Not found", error_code: "NOT_FOUND" }, 404);
    });
  }

  it("renders Overview with genuine provenance labels and navigates via CTA and search", async () => {
    mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    expect(await screen.findByText("Fraud Intelligence.")).toBeInTheDocument();
    expect(await screen.findByText("284,807")).toBeInTheDocument();
    expect(await screen.findByText("100")).toBeInTheDocument();
    expect(await screen.findByText("Random Forest v7")).toBeInTheDocument();

    // Navigate via Explore Transactions CTA
    await user.click(screen.getByRole("button", { name: /Explore Transactions/i }));
    expect(await screen.findByText("Transaction Explorer")).toBeInTheDocument();
    expect(screen.getByText(/currency is unspecified/i)).toBeInTheDocument();
    expect(screen.getByText(/elapsed source seconds/i)).toBeInTheDocument();

    // Navigate via module search
    const search = screen.getByLabelText(/Search dashboard modules/i);
    await user.type(search, "Drift");
    await user.click(await screen.findByRole("option", { name: /Drift Monitoring/i }));
    expect((await screen.findAllByText(/historical validation replay/i)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/chronology-driven drift/i)).toBeInTheDocument();
  });

  it("runs Investigation predict and Explainability TreeSHAP with exact 30-feature payload", async () => {
    const fetchSpy = mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    await user.click(within(nav).getByRole("button", { name: /^Fraud Investigation$/i }));
    expect((await screen.findAllByText(/Row #1/)).length).toBeGreaterThanOrEqual(1);
    await user.click(screen.getByRole("button", { name: /Run Prediction/i }));

    expect(await screen.findByText("0.720000")).toBeInTheDocument();
    expect(screen.getByText("HIGH RISK")).toBeInTheDocument();
    expect(screen.getAllByText(/uncalibrated model score/i).length).toBeGreaterThanOrEqual(1);

    // Verify exact POST body excluded Class and metadata
    const predictCall = fetchSpy.mock.calls.find(([u]) => String(u) === "/api/v1/predict");
    expect(predictCall).toBeDefined();
    const sentBody = JSON.parse(String(predictCall![1]?.body)) as Record<string, unknown>;
    expect(Object.keys(sentBody)).toHaveLength(30);
    expect("Class" in sentBody).toBe(false);
    expect("event_id" in sentBody).toBe(false);

    // Follow through to AI Explainability
    await user.click(screen.getByRole("button", { name: /Explain with TreeSHAP/i }));
    await user.click(await screen.findByRole("button", { name: /Compute TreeSHAP/i }));
    expect(await screen.findByText("VERIFIED")).toBeInTheDocument();
    expect(screen.getAllByText(/not causal proof/i).length).toBeGreaterThanOrEqual(1);
  });

  it("displays Champion Registry, Model Performance, Risk Policy, and System Health honestly", async () => {
    mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    expect(screen.queryByText(/STACK SERIES 02/i)).not.toBeInTheDocument();
    expect(screen.getByText(/© 2026 Kartik Ingle\. All rights reserved\./i)).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    await user.click(within(nav).getByRole("button", { name: /^Model Registry$/i }));
    expect(await screen.findByRole("heading", { name: "Champion Registry Overview" })).toBeInTheDocument();
    expect(screen.getByText("v7")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Promote/i })).not.toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: /^Model Performance$/i }));
    expect(await screen.findByRole("heading", { name: "Model Performance" })).toBeInTheDocument();
    expect(screen.getByText(/unsupervised anomaly scores/i)).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: /^Risk Policy$/i }));
    expect(await screen.findByRole("heading", { name: "Three-Tier Risk Classification Bands" })).toBeInTheDocument();
    expect(screen.getByText(/Read-Only Thresholds/i)).toBeInTheDocument();
    expect(screen.getByText(/Schematic \/\/ Not to Scale/i)).toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: /^System Health$/i }));
    expect(await screen.findByText("NOT CHECKED BY /READY")).toBeInTheDocument();
    expect(screen.getAllByText("READY").length).toBeGreaterThanOrEqual(2);
  });

  it("renders error states without falling back to mock data and supports mobile drawer", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      jsonResponse({ detail: "Backend unavailable", error_code: "DATABASE_UNAVAILABLE" }, 503),
    );
    const user = userEvent.setup();
    renderApp();

    await user.click(screen.getByRole("button", { name: /^Transactions$/i }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByText(/HTTP 503 \/\/ DATABASE_UNAVAILABLE/)).toBeInTheDocument();

    // Open and close mobile navigation drawer via Escape
    await user.click(screen.getByRole("button", { name: /Open navigation menu/i }));
    expect(screen.getByRole("dialog", { name: /Navigation menu/i })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /Navigation menu/i })).not.toBeInTheDocument();
    });
  });

  it("renders empty state when PostgreSQL returns zero transactions", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.startsWith("/api/v1/transactions")) {
        return jsonResponse({
          items: [],
          page: 1,
          page_size: 25,
          total_count: 0,
          has_more: false,
          persisted_predictions_available: false,
          record_origin: "persisted_historical_transaction",
        });
      }
      return jsonResponse({ status: "ok" });
    });
    const user = userEvent.setup();
    renderApp();

    await user.click(screen.getByRole("button", { name: /^Transactions$/i }));
    expect(await screen.findByText("No persisted transactions found")).toBeInTheDocument();
  });
});
