import {
  V_FEATURE_COLUMNS,
  type TransactionFeaturesPayload,
  type TransactionRecord,
} from "./types";

function assertFiniteNonNegative(value: number, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
    throw new Error(`Invalid ${field}: expected a finite non-negative number.`);
  }
  return value;
}

function assertFinite(value: number, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`Invalid ${field}: expected a finite number.`);
  }
  return value;
}

/**
 * Strictly maps a persisted PostgreSQL transaction record into the exact 30-feature
 * FastAPI inference request schema (`Time`, `Amount`, `V1`..`V28`).
 * All metadata (`event_id`, `dataset_sha256`, `source_row_id`, timestamps) and `Class`
 * are deliberately excluded.
 */
export function mapTransactionToInferencePayload(
  record: TransactionRecord,
): TransactionFeaturesPayload {
  const payload: Record<string, number> = {
    Time: assertFiniteNonNegative(record.time_seconds, "Time"),
    Amount: assertFiniteNonNegative(record.amount, "Amount"),
  };

  for (const col of V_FEATURE_COLUMNS) {
    payload[col] = assertFinite(record[col], col);
  }

  return payload as TransactionFeaturesPayload;
}
