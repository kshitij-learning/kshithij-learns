"use client";

// Data for the Chapters tab (B47): the two reads, and one runner for every step.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { useApi } from "@/lib/api";
import { type LayerId, runEach, type Target } from "@/lib/chapters";
import { unwrap } from "@/lib/errors";
import { CAP_USD } from "@/lib/papers";

export function useChapters() {
  const api = useApi();
  return useQuery({
    queryKey: ["chapters"],
    queryFn: async () => (await unwrap(api.GET("/v1/content/chapters"))).data.chapters,
  });
}

export function useChapter(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["chapter", id],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/content/chapters/{chapter_id}", { params: { path: { chapter_id: id } } }))).data,
  });
}

/** Puts a release live for students, or takes the chapter offline (null). Admins only (B48). */
export function useGoLive(id: string) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (version: string | null) =>
      (
        await unwrap(
          api.PUT("/v1/content/chapters/{chapter_id}/live", {
            params: { path: { chapter_id: id } },
            body: { version_id: version },
          }),
        )
      ).data,
    onSettled: async () => {
      await client.invalidateQueries({ queryKey: ["chapter", id] });
      void client.invalidateQueries({ queryKey: ["chapters"] });
    },
  });
}

export type Run = {
  step: string;
  running: boolean;
  done: number;
  total: number;
  statuses: string[];
  error: unknown;
};

/** Runs one step at a time. Leaving the page stops it after the request in flight; running
 * the step again carries on, as finished concepts are skipped. */
export function useRunner(id: string) {
  const api = useApi();
  const client = useQueryClient();
  const [run, setRun] = useState<Run | null>(null);
  const busy = useRef(false);
  const left = useRef(false);
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);

  const start = useCallback(
    async (step: string, targets: readonly Target[], once: (t: Target) => Promise<string[]>) => {
      if (busy.current) return; // two quick clicks must not pay twice
      busy.current = true;
      setRun({ step, running: true, done: 0, total: targets.length, statuses: [], error: null });
      let error: unknown = null;
      try {
        await runEach(
          targets,
          once,
          (done, statuses) => {
            setRun((r) => r && { ...r, done, statuses });
            void client.invalidateQueries({ queryKey: ["chapter", id] });
          },
          () => left.current,
        );
      } catch (e) {
        error = e;
      }
      await client.invalidateQueries({ queryKey: ["chapter", id] });
      void client.invalidateQueries({ queryKey: ["chapters"] });
      busy.current = false;
      setRun((r) => r && { ...r, running: false, error });
    },
    [client, id],
  );

  return {
    run,
    layer: (layer: LayerId, targets: readonly Target[]) =>
      start(layer, targets, async ({ scope, fresh }) => {
        const body = { scope_id: scope, run_cap_usd: CAP_USD, regenerate: false, fresh };
        const out = await unwrap(api.POST("/v1/layers/{layer}/generate", { params: { path: { layer } }, body }));
        return out.data.concepts.map((c) => c.status);
      }),
    vocabulary: () =>
      start("vocabulary", [{ scope: id, fresh: false }], async ({ scope }) => {
        const body = { scope_id: scope, run_cap_usd: CAP_USD };
        return [(await unwrap(api.POST("/v1/vocabulary/lock", { body }))).data.status];
      }),
    match: (targets: readonly Target[]) =>
      start("match", targets, async ({ scope, fresh }) => {
        const body = { scope_id: scope, run_cap_usd: CAP_USD, regenerate: false, fresh };
        return (await unwrap(api.POST("/v1/content/match", { body }))).data.questions.map((q) => q.status);
      }),
    compile: (version: string) =>
      start("compile", [{ scope: id, fresh: false }], async ({ scope }) => {
        await unwrap(api.POST("/v1/content/compile", { body: { scope_id: scope, version_id: version } }));
        return ["staged"];
      }),
  };
}
