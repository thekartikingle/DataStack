export type RouteId =
  | "overview"
  | "transactions"
  | "investigation"
  | "explainability"
  | "model-performance"
  | "model-registry"
  | "drift"
  | "risk-policy"
  | "system-health";

export type NavGroupId = "WORKSPACE" | "MODEL INTELLIGENCE" | "MONITORING & GOVERNANCE";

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
    group: "WORKSPACE",
    description: "Platform summary, dataset provenance, and module blueprints.",
    keywords: ["home", "summary", "hero", "blueprint", "metrics"],
  },
  {
    id: "transactions",
    path: "#/transactions",
    label: "Transactions",
    group: "WORKSPACE",
    description: "Paginated explorer of persisted historical transactions.",
    keywords: ["explorer", "rows", "events", "pagination", "amount", "time"],
  },
  {
    id: "investigation",
    path: "#/investigation",
    label: "Fraud Investigation",
    group: "WORKSPACE",
    description: "On-demand risk scoring for a genuine persisted transaction.",
    keywords: ["predict", "score", "risk", "tier", "advisory", "alert"],
  },
  {
    id: "model-performance",
    path: "#/model-performance",
    label: "Model Performance",
    group: "MODEL INTELLIGENCE",
    description: "Historical offline evaluation across four model families.",
    keywords: ["metrics", "ap", "roc", "auc", "confusion", "precision", "recall", "f1"],
  },
  {
    id: "explainability",
    path: "#/explainability",
    label: "AI Explainability",
    group: "MODEL INTELLIGENCE",
    description: "Local TreeSHAP contributions and additivity verification.",
    keywords: ["shap", "contributions", "waterfall", "features", "additivity"],
  },
  {
    id: "model-registry",
    path: "#/model-registry",
    label: "Model Registry",
    group: "MODEL INTELLIGENCE",
    description: "Champion Registry Overview and verified startup snapshot.",
    keywords: ["champion", "version", "checksum", "sha256", "snapshot", "mlflow"],
  },
  {
    id: "drift",
    path: "#/drift",
    label: "Drift Monitoring",
    group: "MONITORING & GOVERNANCE",
    description: "Historical validation replay PSI and KS drift diagnostics.",
    keywords: ["psi", "ks", "windows", "distribution", "shift", "fdr"],
  },
  {
    id: "risk-policy",
    path: "#/risk-policy",
    label: "Risk Policy",
    group: "MONITORING & GOVERNANCE",
    description: "Read-only three-tier thresholds and validation outcomes.",
    keywords: ["thresholds", "low", "medium", "high", "targets", "alerts"],
  },
  {
    id: "system-health",
    path: "#/system-health",
    label: "System Health",
    group: "MONITORING & GOVERNANCE",
    description: "API liveness, serving readiness, and PostgreSQL availability.",
    keywords: ["health", "ready", "status", "database", "postgres", "polling"],
  },
];

export const NAV_GROUPS: readonly NavGroupId[] = [
  "WORKSPACE",
  "MODEL INTELLIGENCE",
  "MONITORING & GOVERNANCE",
];

export function parseRouteFromHash(hash: string): RouteId {
  const cleaned = hash.replace(/^#/, "").split("?")[0] || "/";
  const match = ROUTES.find((r) => r.path === `#${cleaned}`);
  return match ? match.id : "overview";
}

export function getRouteDef(id: RouteId): RouteDef {
  return ROUTES.find((r) => r.id === id) ?? ROUTES[0]!;
}
