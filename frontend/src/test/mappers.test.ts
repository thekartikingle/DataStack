import { describe, expect, it } from "vitest";
import { mapTransactionToInferencePayload } from "../api/mappers";
import { MODEL_FEATURE_COLUMNS } from "../api/types";
import { makeTestTransaction } from "./fixtures";

describe("mapTransactionToInferencePayload", () => {
  it("maps exact 30 inference features and excludes Class and metadata", () => {
    const tx = {
      ...makeTestTransaction({ time_seconds: 345.6, amount: 99.5, V14: -3.21 }),
      Class: 1,
    } as ReturnType<typeof makeTestTransaction> & { Class: number };

    const payload = mapTransactionToInferencePayload(tx);
    expect(Object.keys(payload)).toEqual([...MODEL_FEATURE_COLUMNS]);
    expect(payload.Time).toBe(345.6);
    expect(payload.Amount).toBe(99.5);
    expect(payload.V14).toBe(-3.21);

    const forbidden = [
      "Class",
      "event_id",
      "dataset_sha256",
      "source_row_id",
      "schema_version",
      "first_seen_at_utc",
      "time_seconds",
      "amount",
      "persisted_predictions_available",
      "record_origin",
    ];
    for (const key of forbidden) {
      expect(key in payload).toBe(false);
    }
  });

  it("rejects negative Time/Amount and non-finite feature values", () => {
    expect(() =>
      mapTransactionToInferencePayload(makeTestTransaction({ time_seconds: -1 })),
    ).toThrow(/Time/);
    expect(() =>
      mapTransactionToInferencePayload(makeTestTransaction({ amount: -0.01 })),
    ).toThrow(/Amount/);
    expect(() =>
      mapTransactionToInferencePayload(makeTestTransaction({ V1: Number.NaN })),
    ).toThrow(/V1/);
    expect(() =>
      mapTransactionToInferencePayload(makeTestTransaction({ V2: Number.POSITIVE_INFINITY })),
    ).toThrow(/V2/);
  });
});
