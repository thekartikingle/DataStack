export type RouteId =
  | "overview"
  | "fraud-detection"
  | "transactions"
  | "investigation"
  | "system-health"
  | "about";

export type NavGroupId = "OPERATIONS" | "PLATFORM";

export interface RouteDef {
  id: RouteId;
  path: string;
  label: string;
  group: NavGroupId;
  description: string;
  keywords: string[];
}

export const ROUTES: readonly RouteDef[] = [
  {
    id: "overview",
    path: "#/",
    label: "Overview",
    group: "OPERATIONS",
    description: "Operational fraud statistics, risk distribution, and platform availability.",
    keywords: ["home", "summary", "metrics", "risk", "operations"],
  },
  {
    id: "fraud-detection",
    path: "#/fraud-detection",
    label: "Fraud Detection",
    group: "OPERATIONS",
    description: "Quick Replay and Full Evaluation over historical test transactions.",
    keywords: ["replay", "detection", "evaluation", "quick", "full", "recall", "precision"],
  },
  {
    id: "transactions",
    path: "#/transactions",
    label: "Transactions",
    group: "OPERATIONS",
    description: "Paginated explorer of persisted transaction records and feature values.",
    keywords: ["explorer", "rows", "events", "pagination", "amount", "time"],
  },
  {
    id: "investigation",
    path: "#/investigation",
    label: "Fraud Investigation",
    group: "OPERATIONS",
    description: "On-demand risk scoring and transaction explanations for individual reviews.",
    keywords: ["predict", "score", "risk", "explain", "shap", "advisory", "triage"],
  },
  {
    id: "system-health",
    path: "#/system-health",
    label: "System Health",
    group: "PLATFORM",
    description: "Operational availability of API, model serving, database, and Kafka.",
    keywords: ["health", "ready", "status", "database", "postgres", "kafka"],
  },
  {
    id: "about",
    path: "#/", // overridden below
    label: "About DataStack",
    group: "PLATFORM",
    description: "Architecture, dataset, model performance, risk policy, registry, and drift diagnostics.",
    keywords: [
      "about",
      "architecture",
      "stack",
      "dataset",
      "license",
      "benchmarks",
      "model",
      "performance",
      "policy",
      "registry",
      "drift",
      "psi",
      "ks",
    ],
  },
];

// Keep exact path for About DataStack clean and unambiguous.
(ROUTES[5] as RouteDef).path = "#/about";

export const NAV_GROUPS: readonly NavGroupId[] = ["OPERATIONS", "PLATFORM"];

const LEGACY_HASH_MAP: Record<string, RouteId> = {
  "/live-detection": "fraud-detection",
  "/explainability": "investigation",
  "/model-performance": "about",
  "/risk-policy": "about",
  "/model-registry": "about",
  "/drift": "about",
};

export function parseRouteFromHash(hash: string): RouteId {
  const cleaned = hash.replace(/^#/, "").split("?")[0] || "/";
  if (cleaned in LEGACY_HASH_MAP) {
    return LEGACY_HASH_MAP[cleaned]!;
  }
  const match = ROUTES.find((r) => r.path === `#${cleaned}`);
  return match ? match.id : "overview";
}

export function getRouteDef(id: RouteId): RouteDef {
  return ROUTES.find((r) => r.id === id) ?? ROUTES[0]!;
}
