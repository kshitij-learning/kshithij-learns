"use client";

import { Timer } from "lucide-react";
import { useState } from "react";

import { MathText } from "@/components/Math";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/cn";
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
    <Card className="space-y-4 border-2 border-primary/30" aria-label="Probe">
      <h2 className="flex items-center gap-2 text-lg font-extrabold">
        <span className="flex size-8 items-center justify-center rounded-xl bg-primary-soft text-primary-soft-fg">
          <Timer aria-hidden="true" className="size-4" />
        </span>
        Quick check (30 seconds)
      </h2>
      <MathText text={probe.prompt} className="block" />
      <fieldset className="space-y-2" disabled={busy || result !== null}>
        <legend className="sr-only">Probe options</legend>
        {probe.options.map((o) => (
          <label
            key={o.label}
            className={cn(
              "relative flex cursor-pointer items-start gap-3 rounded-2xl border-2 border-border p-3 transition hover:border-border-strong",
              "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring",
              choice === o.label && "border-primary bg-primary-soft/60 hover:border-primary",
            )}
          >
            <input
              type="radio"
              name={`probe-${answerId}`}
              value={o.label}
              checked={choice === o.label}
              onChange={() => setChoice(o.label)}
              className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
            />
            <span
              className={cn(
                "inline-block size-7 shrink-0 rounded-full bg-muted text-center text-sm leading-7 font-extrabold text-muted-fg",
                choice === o.label && "bg-primary text-primary-fg",
              )}
            >
              {o.label}
              <span className="text-[0px]">.</span>
            </span>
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
          <p
            className={cn(
              "rounded-2xl p-3 font-bold",
              result.is_correct ? "bg-success-soft text-success-soft-fg" : "bg-danger-soft text-danger-soft-fg",
            )}
          >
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
