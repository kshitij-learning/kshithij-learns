"use client";

// Data for the Papers tab (B46): reads anyone in the Studio may make, and the ops/admin
// actions, each refreshing what it changes.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi, useMe } from "@/lib/api";
import { ApiFailure, unwrap } from "@/lib/errors";
import { CAP_USD, DEDUPE_THRESHOLD, type Subject, transcribeUntilDone } from "@/lib/papers";

/** Only an admin decides what students are served (B48). */
export function useIsAdmin(): boolean {
  return (useMe().data?.roles ?? []).includes("admin");
}

/** Uploading papers and running steps is ops and admin work (B11); faculty read. */
export function useCanRun(): boolean {
  const roles = useMe().data?.roles ?? [];
  return roles.includes("ops") || roles.includes("admin");
}

const pdf = (file: Blob) => ({
  body: file as unknown as string,
  bodySerializer: (b: unknown) => b as Blob,
  headers: { "Content-Type": "application/pdf" },
});

export function usePapers() {
  const api = useApi();
  return useQuery({
    queryKey: ["papers"],
    queryFn: async () => (await unwrap(api.GET("/v1/papers", { params: { query: { limit: 200 } } }))).data,
  });
}

export function usePaper(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["paper", id],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/papers/{paper_id}", { params: { path: { paper_id: id } } }))).data,
  });
}

export function useTranscription(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["paper", id, "transcription"],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/papers/{paper_id}/transcription", { params: { path: { paper_id: id } } }))).data,
  });
}

/** The paper's current key, or null when it has none yet. */
export function useKey(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["paper", id, "key"],
    queryFn: async () => {
      try {
        return (await unwrap(api.GET("/v1/papers/{paper_id}/answer-key", { params: { path: { paper_id: id } } })))
          .data;
      } catch (error) {
        if (error instanceof ApiFailure && error.code === "no_key") return null;
        throw error;
      }
    },
  });
}

export function useDuplicates() {
  const api = useApi();
  return useQuery({
    queryKey: ["duplicates"],
    queryFn: async () => (await unwrap(api.GET("/v1/dedupe/pairs"))).data,
  });
}

export function useMappings(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["paper", id, "mappings"],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/mapping/papers/{paper_id}", { params: { path: { paper_id: id } } }))).data,
  });
}

/** Which subjects have a locked concept graph: only those can be mapped (B15). */
export function useLocks() {
  const api = useApi();
  return useQuery({
    queryKey: ["manifest-locks"],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/manifest", { params: { query: { limit: 1 } } }))).data.locks,
  });
}

/** Upload, then read and check the layout, so the paper lands `valid` or `invalid`. */
export function useUploadPaper() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const made = (await unwrap(api.POST("/v1/papers", { params: { query: { filename: file.name } }, ...pdf(file) })))
        .data;
      const path = { params: { path: { paper_id: made.paper_id } } };
      await unwrap(api.POST("/v1/papers/{paper_id}/parse", path));
      return (await unwrap(api.POST("/v1/papers/{paper_id}/validate", path))).data;
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["papers"] }),
  });
}

/** Read and check a stored paper's layout again. */
export function useRecheck(id: string) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const path = { params: { path: { paper_id: id } } };
      await unwrap(api.POST("/v1/papers/{paper_id}/parse", path));
      return (await unwrap(api.POST("/v1/papers/{paper_id}/validate", path))).data;
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["paper", id] }),
  });
}

export function useUploadKey() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) =>
      (await unwrap(api.POST("/v1/answer-keys", { params: { query: { filename: file.name } }, ...pdf(file) }))).data,
    onSettled: () => client.invalidateQueries({ queryKey: ["paper"] }),
  });
}

export function useTranscribe(id: string) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (subject: Subject) =>
      transcribeUntilDone(
        async () =>
          (
            await unwrap(
              api.POST("/v1/papers/{paper_id}/transcribe", {
                params: { path: { paper_id: id } },
                body: { subjects: [subject], run_cap_usd: CAP_USD },
              }),
            )
          ).data,
      ),
    onSettled: () => client.invalidateQueries({ queryKey: ["paper", id] }),
  });
}

export function useDedupe(id: string) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => (await unwrap(api.POST("/v1/dedupe/run", { body: { paper_id: id, threshold: DEDUPE_THRESHOLD } }))).data,
    onSettled: () => client.invalidateQueries({ queryKey: ["duplicates"] }),
  });
}

export function useMap(id: string) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (subject: Subject) =>
      (await unwrap(api.POST("/v1/mapping/run", { body: { subject, paper_id: id, run_cap_usd: CAP_USD, remap: false } }))).data,
    onSettled: () => client.invalidateQueries({ queryKey: ["paper", id, "mappings"] }),
  });
}
