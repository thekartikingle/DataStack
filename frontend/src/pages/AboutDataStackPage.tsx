import { useState, type ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { DriftMonitoringPage } from "./DriftMonitoringPage";
import { ModelPerformancePage } from "./ModelPerformancePage";
import { ModelRegistryPage } from "./ModelRegistryPage";
import { RiskPolicyPage } from "./RiskPolicyPage";

function ExpandableSection({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  const [opened, setOpened] = useState(false);
  return (
    <details
      className="bp-card group overflow-hidden"
      onToggle={(e) => {
        if ((e.currentTarget as HTMLDetailsElement).open) {
          setOpened(true);
        }
      }}
    >
      <summary className="flex cursor-pointer items-center justify-between gap-4 bg-[#FAFAFA] px-5 py-4 hover:bg-[#F3F4F6]">
        <div>
          <p className="text-[14px] font-bold text-[#111827]">{title}</p>
          <p className="mt-0.5 text-[11px] text-[#6B7280]">{subtitle}</p>
        </div>
        <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider text-[#6B7280] group-open:hidden">
          Expand
        </span>
        <span className="hidden shrink-0 text-[10px] font-bold uppercase tracking-wider text-[#111827] group-open:inline">
          Collapse
        </span>
      </summary>
      {opened ? <div className="border-t border-[#E5E7EB] p-5">{children}</div> : null}
    </details>
  );
}

export function AboutDataStackPage() {
  const [reliabilityOpen, setReliabilityOpen] = useState(false);
  const [driftOpen, setDriftOpen] = useState(false);

  return (
    <div className="space-y-6">
      <PageHeader
        badge="Platform"
        title="About DataStack"
        description="Fraud and risk intelligence platform combining reliable event streaming, transparent machine learning, explainable risk scoring, and operational monitoring."
      />

      {/* Purpose */}
      <section className="bp-card space-y-3 p-6">
        <h2 className="text-[15px] font-bold text-[#111827]">Overview</h2>
        <p className="text-[12px] leading-relaxed text-[#6B7280]">
          DataStack is designed for fraud analysts, fintech teams, payment processors, and financial
          institutions evaluating how reliable data engineering and explainable risk models work
          together. Rather than treating fraud detection as an isolated notebook, it connects
          validated historical transaction replay, durable message streaming, transactional storage,
          chronological model evaluation, risk triage policies, and analyst-facing explanations.
        </p>
        <p className="text-[12px] leading-relaxed text-[#6B7280]">
          All risk tiers (<strong className="text-[#111827]">Low Risk</strong>,{" "}
          <strong className="text-[#111827]">Needs Review</strong>, and{" "}
          <strong className="text-[#111827]">High Risk</strong>) are advisory recommendations
          intended to support human investigators. DataStack processes historical dataset replay and
          does not connect to live payment networks, hold customer accounts, or block real
          transactions.
        </p>
      </section>

      {/* Expandable Model Governance & Historical Diagnostics */}
      <section aria-label="Model Governance and Reliability" className="space-y-3">
        <h2 className="bp-meta-label">Model Governance, Policy &amp; Historical Diagnostics</h2>

        <ExpandableSection
          title="Model Performance"
          subtitle="Chronological evaluation comparing four fraud detection models on held-out test data."
        >
          <ModelPerformancePage embedded />
        </ExpandableSection>

        <ExpandableSection
          title="Risk Policy"
          subtitle="Read-only three-tier advisory thresholds balancing precision and analyst alert volume."
        >
          <RiskPolicyPage embedded />
        </ExpandableSection>

        <ExpandableSection
          title="Model Registry"
          subtitle="Active model identity, integrity checksums, and ordered 30-feature input contract."
        >
          <ModelRegistryPage embedded />
        </ExpandableSection>

        {/* Model Reliability -> Advanced Drift Diagnostics */}
        <details
          className="bp-card group overflow-hidden"
          onToggle={(e) => {
            if ((e.currentTarget as HTMLDetailsElement).open) {
              setReliabilityOpen(true);
            }
          }}
        >
          <summary className="flex cursor-pointer items-center justify-between gap-4 bg-[#FAFAFA] px-5 py-4 hover:bg-[#F3F4F6]">
            <div>
              <p className="text-[14px] font-bold text-[#111827]">Model Reliability</p>
              <p className="mt-0.5 text-[11px] text-[#6B7280]">
                Training methodology safeguards and historical validation drift diagnostics.
              </p>
            </div>
            <span className="shrink-0 text-[10px] font-bold uppercase tracking-wider text-[#6B7280] group-open:hidden">
              Expand
            </span>
            <span className="hidden shrink-0 text-[10px] font-bold uppercase tracking-wider text-[#111827] group-open:inline">
              Collapse
            </span>
          </summary>
          {reliabilityOpen ? (
            <div className="space-y-4 border-t border-[#E5E7EB] p-5">
              <ul className="list-disc space-y-1.5 pl-5 text-[12px] leading-relaxed text-[#6B7280]">
                <li>
                  <strong className="text-[#111827]">Chronological splitting:</strong> Ordered 70% /
                  15% / 15% splits prevent future transaction patterns from leaking into earlier
                  training data.
                </li>
                <li>
                  <strong className="text-[#111827]">Strict label isolation:</strong> Ground-truth{" "}
                  <code>Class</code> labels are stored separately and excluded from model inputs.
                </li>
                <li>
                  <strong className="text-[#111827]">Imbalance-aware selection:</strong> Random
                  Forest and risk thresholds were selected solely on validation data and evaluated
                  once on the held-out test split (0.7803 test AP, 0.7879 F1).
                </li>
              </ul>

              <details
                className="overflow-hidden rounded-[8px] border border-[#E5E7EB]"
                onToggle={(e) => {
                  if ((e.currentTarget as HTMLDetailsElement).open) {
                    setDriftOpen(true);
                  }
                }}
              >
                <summary className="flex cursor-pointer items-center justify-between gap-4 bg-[#FAFAFA] px-4 py-3 text-[12px] font-bold text-[#111827] hover:bg-[#F3F4F6]">
                  <span>Advanced Drift Diagnostics (Historical Validation — PSI, KS &amp; BH-FDR)</span>
                  <span className="text-[10px] uppercase tracking-wider text-[#6B7280]">
                    Historical Only
                  </span>
                </summary>
                {driftOpen ? (
                  <div className="border-t border-[#E5E7EB] p-4">
                    <DriftMonitoringPage embedded />
                  </div>
                ) : null}
              </details>
            </div>
          ) : null}
        </details>
      </section>

      {/* Architecture */}
      <section className="bp-card space-y-4 p-6">
        <h2 className="text-[15px] font-bold text-[#111827]">Architecture</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-5">
          {[
            { step: "1", title: "Historical Replay", detail: "Verified dataset streamed in order without ground-truth labels." },
            { step: "2", title: "Apache Kafka", detail: "Idempotent event ingestion on KRaft broker (at-least-once delivery)." },
            { step: "3", title: "PostgreSQL", detail: "Transaction storage committed before Kafka offsets, keeping labels isolated." },
            { step: "4", title: "Risk & SHAP API", detail: "FastAPI serving the Random Forest model, risk policy, and TreeSHAP." },
            { step: "5", title: "Analyst Console", detail: "React dashboard behind a hardened reverse proxy with Prometheus & Grafana." },
          ].map((item) => (
            <div key={item.step} className="rounded-[8px] border border-[#E5E7EB] bg-[#FAFAFA] p-4">
              <p className="bp-meta-label">Stage {item.step}</p>
              <p className="mt-1 text-[13px] font-bold text-[#111827]">{item.title}</p>
              <p className="mt-1 text-[11px] leading-relaxed text-[#6B7280]">{item.detail}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Technology Stack */}
      <section className="bp-card overflow-hidden">
        <div className="border-b border-[#E5E7EB] bg-[#FAFAFA] px-5 py-3">
          <h2 className="text-[13px] font-bold text-[#111827]">Technology Stack</h2>
        </div>
        <div className="divide-y divide-[#E5E7EB] text-[12px]">
          {[
            { layer: "Streaming & Storage", tools: "Apache Kafka (KRaft), PostgreSQL 16, deterministic SHA-256 event identity" },
            { layer: "Machine Learning & Explainability", tools: "Python 3.11, scikit-learn, XGBoost (CPU), Isolation Forest, SHAP (TreeSHAP), MLflow" },
            { layer: "Backend & Serving", tools: "FastAPI, Uvicorn, Pydantic v2, connection pooling, constant-time API key authentication" },
            { layer: "Frontend & Edge Proxy", tools: "React 19, TypeScript (strict), Tailwind CSS, Recharts, TanStack Query, Nginx" },
            { layer: "Observability & Containers", tools: "Prometheus, Grafana, structured redacted JSON logs, Docker Compose, GitHub Actions" },
          ].map((row) => (
            <div key={row.layer} className="grid grid-cols-1 gap-1 px-5 py-3 sm:grid-cols-3 sm:gap-4">
              <span className="font-bold text-[#111827]">{row.layer}</span>
              <span className="text-[#6B7280] sm:col-span-2">{row.tools}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Dataset & Qualified Benchmarks */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="bp-card space-y-3 p-6">
          <h2 className="text-[15px] font-bold text-[#111827]">Dataset &amp; Attribution</h2>
          <p className="text-[12px] leading-relaxed text-[#6B7280]">
            DataStack uses the{" "}
            <strong className="text-[#111827]">ULB / Worldline Credit Card Fraud Detection</strong>{" "}
            dataset (284,807 historical transactions; 492 confirmed frauds, 0.1727% prevalence).
            Features consist of elapsed seconds (<code>Time</code>), transaction amount with
            unspecified currency (<code>Amount</code>), and 28 anonymized PCA-derived components (
            <code>V1–V28</code>).
          </p>
          <p className="text-[11px] leading-relaxed text-[#6B7280]">
            Credit: Machine Learning Group, Universit&eacute; Libre de Bruxelles (ULB) and Worldline.
            Licensed under{" "}
            <a
              href="https://opendatacommons.org/licenses/odbl/1-0/"
              target="_blank"
              rel="noreferrer"
              className="font-bold text-[#111827] underline decoration-[#E5E7EB] underline-offset-2 hover:decoration-[#111827]"
            >
              ODbL 1.0
            </a>{" "}
            (database) and{" "}
            <a
              href="https://opendatacommons.org/licenses/dbcl/1-0/"
              target="_blank"
              rel="noreferrer"
              className="font-bold text-[#111827] underline decoration-[#E5E7EB] underline-offset-2 hover:decoration-[#111827]"
            >
              DbCL 1.0
            </a>{" "}
            (contents) via{" "}
            <a
              href="https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-bold text-[#111827] underline decoration-[#E5E7EB] underline-offset-2 hover:decoration-[#111827]"
            >
              Kaggle
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
            . Raw data and model binaries are kept local and excluded from redistribution. Original
            DataStack source code is licensed under Apache-2.0.
          </p>
        </section>

        <section className="bp-card space-y-3 p-6">
          <h2 className="text-[15px] font-bold text-[#111827]">Verified Local Benchmarks</h2>
          <p className="text-[11px] text-[#6B7280]">
            Single-node local Docker Desktop measurements (not cloud capacity or SLA guarantees):
          </p>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <div className="rounded-[8px] border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Batch Scoring</p>
              <p className="mt-1 text-[14px] font-bold text-[#111827]">7,591–7,805 / sec</p>
              <p className="mt-0.5 text-[10px] text-[#6B7280]">1,000-row batches (3 runs)</p>
            </div>
            <div className="rounded-[8px] border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Kafka + PostgreSQL E2E</p>
              <p className="mt-1 text-[14px] font-bold text-[#111827]">54.3–55.4 / sec</p>
              <p className="mt-0.5 text-[10px] text-[#6B7280]">Single-row sync commits</p>
            </div>
            <div className="rounded-[8px] border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">HTTP Health Endpoint</p>
              <p className="mt-1 text-[14px] font-bold text-[#111827]">169.6–406.1 rps</p>
              <p className="mt-0.5 text-[10px] text-[#6B7280]">Direct backend, c=1–20</p>
            </div>
            <div className="rounded-[8px] border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">API Load Run</p>
              <p className="mt-1 text-[14px] font-bold text-[#111827]">128,451 / 146,400</p>
              <p className="mt-0.5 text-[10px] text-[#6B7280]">HTTP 200 (17,948 503, 1 timeout)</p>
            </div>
          </div>
        </section>
      </div>

      {/* Industry Applications */}
      <section className="bp-card space-y-3 p-6">
        <h2 className="text-[15px] font-bold text-[#111827]">Industry Applications</h2>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <p className="text-[12px] font-bold text-[#111827]">Payment Processors</p>
            <p className="mt-1 text-[11px] leading-relaxed text-[#6B7280]">
              Prioritize high-risk authorizations for rapid review while keeping false positives
              within strict analyst queue budgets.
            </p>
          </div>
          <div>
            <p className="text-[12px] font-bold text-[#111827]">Fintech &amp; Digital Banking</p>
            <p className="mt-1 text-[11px] leading-relaxed text-[#6B7280]">
              Combine event-level audit lineage with explainable feature impact reports for internal
              risk and compliance teams.
            </p>
          </div>
          <div>
            <p className="text-[12px] font-bold text-[#111827]">Risk Operations Teams</p>
            <p className="mt-1 text-[11px] leading-relaxed text-[#6B7280]">
              Monitor score distribution shifts across time windows and validate threshold policies
              before adjusting review workflows.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
