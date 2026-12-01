"use client";

import { useState } from "react";

import { MathText } from "@/components/Math";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useApi } from "@/lib/api";
import { idempotencyKey, message, unwrap, withRetry } from "@/lib/errors";
import { useOnline } from "@/lib/online";
import type { Probe, ProbeAnswer } from "@/lib/types";

import { GapMove } from "./GapList";

/** The card's 30-second check (L8). Right suggests a slip; wrong confirms the gap. Either
 * way the gap profile moves, and the panel shows how (B31). */
export function ProbePanel({ answerId, probe }: { answerId: number; probe: Probe }) {
  const api = useApi();
  const online = useOnline();
  const [choice, setChoice] = useState("");
  const [key] = useState(idempotencyKey);
  const [result, setResult] = useState<ProbeAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const { data } = await withRetry(() =>
        unwrap(
          api.POST("/v1/probes/{probe_id}/answer", {
            params: { path: { probe_id: probe.probe_id }, header: { "idempotency-key": key } },
            body: { answer_id: answerId, option_label: choice },
          }),
        ),
      );
      setResult(data);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-3" aria-label="Probe">
      <h2 className="font-semibold">Quick check (30 seconds)</h2>
      <MathText text={probe.prompt} className="block" />
      <fieldset className="space-y-2" disabled={busy || result !== null}>
        <legend className="sr-only">Probe options</legend>
        {probe.options.map((o) => (
          <label key={o.label} className="flex cursor-pointer items-start gap-3 rounded-md border border-border p-2">
            <input
              type="radio"
              name={`probe-${answerId}`}
              value={o.label}
              checked={choice === o.label}
              onChange={() => setChoice(o.label)}
              className="mt-1"
            />
            <span className="font-medium">{o.label}.</span>
            <MathText text={o.text} />
          </label>
        ))}
      </fieldset>
      {result === null ? (
        <Button onClick={() => void submit()} disabled={!choice || busy || !online}>
          Check
        </Button>
      ) : (
        <div role="status" className="space-y-2">
          <p className={result.is_correct ? "font-semibold text-success" : "font-semibold text-danger"}>
            {result.is_correct
              ? "Right. The earlier answer was probably a slip."
              : `Not quite (answer: ${result.correct_label}). This looks like a real gap worth working on.`}
          </p>
          {result.gaps.map((g) => (
            <GapMove key={g.concept_id} gap={g} />
          ))}
        </div>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </Card>
  );
}
