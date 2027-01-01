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
  TEST_OPERATIONS_SUMMARY,
  TEST_POLICY,
  TEST_PREDICTION,
  TEST_REPLAY_STATUS,
  TEST_SYSTEM_STATUS,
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

describe("DataStack Dashboard App", () => {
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
      if (url === "/api/v1/operations/summary") return jsonResponse(TEST_OPERATIONS_SUMMARY);
      if (url === "/api/v1/system/status") return jsonResponse(TEST_SYSTEM_STATUS);
      if (url === "/api/v1/replay/status") return jsonResponse(TEST_REPLAY_STATUS);
      if (url === "/api/v1/replay/start") return jsonResponse({ ...TEST_REPLAY_STATUS, state: "running" });
      if (url === "/api/v1/replay/pause") return jsonResponse({ ...TEST_REPLAY_STATUS, state: "paused" });
      if (url === "/api/v1/replay/resume") return jsonResponse({ ...TEST_REPLAY_STATUS, state: "running" });
      if (url === "/api/v1/replay/stop") return jsonResponse({ ...TEST_REPLAY_STATUS, state: "stopped" });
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

  it("exposes streamlined 6-item sidebar navigation without standalone technical pages", async () => {
    mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    const navButtons = within(nav).getAllByRole("button");
    expect(navButtons.map((b) => b.textContent?.trim())).toEqual([
      "Overview",
      "Fraud Detection",
      "Transactions",
      "Fraud Investigation",
      "System Health",
      "About DataStack",
    ]);

    expect(await screen.findByText("Fraud Intelligence.")).toBeInTheDocument();
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(await screen.findByText("4 / 4 Ready")).toBeInTheDocument();
    expect(screen.queryByText(/pytest|vitest/i)).not.toBeInTheDocument();

    // Navigate via Explore Transactions CTA
    await user.click(screen.getByRole("button", { name: /Explore Transactions/i }));
    expect(await screen.findByText("Transaction Explorer")).toBeInTheDocument();
    expect(screen.getByText(/unspecified currency/i)).toBeInTheDocument();
    expect(screen.getByText(/elapsed source seconds/i)).toBeInTheDocument();

    // Legacy hash routes redirect gracefully
    window.location.hash = "#/drift";
    expect(await screen.findByRole("heading", { name: "About DataStack" })).toBeInTheDocument();
  });

  it("supports Fraud Detection Quick Replay / Full Evaluation, risk explanations, and handoff to Investigation", async () => {
    const fetchSpy = mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    await user.click(within(nav).getByRole("button", { name: /^Fraud Detection$/i }));
    expect(await screen.findByRole("heading", { name: "Fraud Detection" })).toBeInTheDocument();
    expect(await screen.findByText("#245010")).toBeInTheDocument();
    expect(screen.getByText(/Little similarity to historical fraud patterns/i)).toBeInTheDocument();
    expect(screen.getByText(/High accuracy alone does not establish effective fraud detection/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Full Evaluation$/i }));
    await user.click(screen.getByRole("button", { name: /^Start$/i }));
    const startCall = fetchSpy.mock.calls.find(([u]) => String(u) === "/api/v1/replay/start");
    expect(startCall).toBeDefined();
    expect(JSON.parse(String(startCall![1]?.body)).mode).toBe("full");

    expect(await screen.findByRole("button", { name: /^Pause$/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Pause$/i }));
    expect(await screen.findByRole("button", { name: /^Resume$/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Explain$/i }));
    expect(await screen.findByRole("heading", { name: "Fraud Investigation" })).toBeInTheDocument();
  });

  it("integrates scoring and plain-English explanations with Advanced SHAP Details inside Fraud Investigation", async () => {
    const fetchSpy = mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    await user.click(within(nav).getByRole("button", { name: /^Fraud Investigation$/i }));
    expect((await screen.findAllByText(/Row #1/)).length).toBeGreaterThanOrEqual(1);
    await user.click(screen.getByRole("button", { name: /^Run Prediction$/i }));

    expect(await screen.findByText("0.720000")).toBeInTheDocument();
    expect(screen.getByText("HIGH RISK")).toBeInTheDocument();

    const predictCall = fetchSpy.mock.calls.find(([u]) => String(u) === "/api/v1/predict");
    expect(predictCall).toBeDefined();
    const sentBody = JSON.parse(String(predictCall![1]?.body)) as Record<string, unknown>;
    expect(Object.keys(sentBody)).toHaveLength(30);
    expect("Class" in sentBody).toBe(false);
    expect("event_id" in sentBody).toBe(false);

    await user.click(screen.getAllByRole("button", { name: /^Explain Score$/i })[0]!);
    expect(await screen.findByText(/Main factors behind score/i)).toBeInTheDocument();
    expect(screen.getByText(/Advanced SHAP Details/i)).toBeInTheDocument();
    expect(screen.getByText(/no assigned financial meaning/i)).toBeInTheDocument();
  });

  it("preserves Model Performance, Risk Policy, Model Registry, and historical Drift Diagnostics inside About DataStack", async () => {
    mockDefaultApi();
    const user = userEvent.setup();
    renderApp();

    expect(screen.queryByText(/STACK SERIES 02/i)).not.toBeInTheDocument();
    expect(screen.getByText(/© 2026 Kartik Ingle\. All rights reserved\./i)).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: /Primary Navigation/i });
    await user.click(within(nav).getByRole("button", { name: /^System Health$/i }));
    expect(await screen.findByText("4 of 4 services available")).toBeInTheDocument();
    expect(screen.getAllByText("Available").length).toBeGreaterThanOrEqual(4);

    await user.click(within(nav).getByRole("button", { name: /^About DataStack$/i }));
    expect(await screen.findByRole("heading", { name: "About DataStack" })).toBeInTheDocument();
    expect(screen.getByText(/ODbL 1.0/i)).toBeInTheDocument();
    expect(screen.getByText(/DbCL 1.0/i)).toBeInTheDocument();

    // Expand Model Performance
    await user.click(screen.getByText("Model Performance"));
    expect(await screen.findByText(/Average Precision \(AP\) by Model Family/i)).toBeInTheDocument();

    // Expand Risk Policy
    await user.click(screen.getByText("Risk Policy"));
    expect(await screen.findByText(/Three-Tier Risk Classification Bands/i)).toBeInTheDocument();
    expect(screen.getByText(/Schematic \/\/ Not to Scale/i)).toBeInTheDocument();

    // Expand Model Registry
    await user.click(screen.getByText("Model Registry"));
    expect(await screen.findByText("v7")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Promote/i })).not.toBeInTheDocument();

    // Expand Model Reliability -> Advanced Drift Diagnostics
    await user.click(screen.getByText("Model Reliability"));
    await user.click(await screen.findByText(/Advanced Drift Diagnostics/i));
    expect(await screen.findByText(/not current operational monitoring/i)).toBeInTheDocument();
    expect(await screen.findByText(/Score PSI Across Windows/i)).toBeInTheDocument();
    expect(screen.getByText(/BH-FDR q/i)).toBeInTheDocument();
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
      if (url === "/api/v1/operations/summary") {
        return jsonResponse({
          ...TEST_OPERATIONS_SUMMARY,
          stored_transactions: 0,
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
