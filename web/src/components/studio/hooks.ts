"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { useApi, useMe } from "@/lib/api";
import { idempotencyKey, unwrap } from "@/lib/errors";
import { type Filters, type Item, type ItemDetail, isShortcut, type RejectCode } from "@/lib/studio";

type ItemsPage = { items: Item[]; next_cursor?: string | null };

/** Only faculty approve, edit or reject (B08); ops and admin read (B41 decision 4). */
export function useCanAct(): boolean {
  return useMe().data?.roles.includes("faculty") ?? false;
}

export function useItems(filters: Filters) {
  const api = useApi();
  return useQuery({
    queryKey: ["review-items", filters],
    queryFn: async () =>
      (
        await unwrap(
          api.GET("/v1/review/items", {
            params: {
              query: {
                state: filters.state,
                limit: 200,
                ...(filters.kind ? { kind: filters.kind } : {}),
                ...(filters.subject ? { subject: filters.subject } : {}),
                ...(filters.layer ? { layer: filters.layer } : {}),
                ...(filters.concept ? { concept_id: filters.concept } : {}),
              },
            },
          }),
        )
      ).data,
  });
}

export function useItem(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: ["review-item", id],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/review/items/{item_id}", { params: { path: { item_id: id } } }))).data,
  });
}

export type Act =
  | { action: "approve" }
  | { action: "edit"; payload: Record<string, unknown> }
  | { action: "reject"; reason: string; reason_code: RejectCode };

const OUTCOME = { approve: "approved", edit: "edited", reject: "rejected" } as const;

/** One action on one item, shown at once and rolled back if the server refuses it (§13: no
 * page reloads). The item's version goes with it, so an action on a stale view is refused. */
export function useAct(item: ItemDetail) {
  const api = useApi();
  const client = useQueryClient();
  const key = ["review-item", item.item_id];
  return useMutation({
    mutationFn: async (act: Act) => {
      const path = { params: { path: { item_id: item.item_id }, header: { "idempotency-key": idempotencyKey() } } };
      const version = item.version;
      if (act.action === "approve") {
        return (await unwrap(api.POST("/v1/review/items/{item_id}/approve", { ...path, body: { version } }))).data;
      }
      if (act.action === "edit") {
        return (
          await unwrap(
            api.POST("/v1/review/items/{item_id}/edit", { ...path, body: { version, payload: act.payload } }),
          )
        ).data;
      }
      return (
        await unwrap(
          api.POST("/v1/review/items/{item_id}/reject", {
            ...path,
            body: { version, reason: act.reason, reason_code: act.reason_code },
          }),
        )
      ).data;
    },
    onMutate: async (act: Act) => {
      await client.cancelQueries({ queryKey: key });
      await client.cancelQueries({ queryKey: ["review-items"] });
      const before = client.getQueryData<ItemDetail>(key);
      const lists = client.getQueriesData<ItemsPage>({ queryKey: ["review-items"] });
      const state = OUTCOME[act.action];
      client.setQueryData<ItemDetail>(key, (old) =>
        old
          ? { ...old, state, final: act.action === "edit" ? act.payload : act.action === "approve" ? old.draft : null }
          : old,
      );
      // The queue shows the decision too, so going back to it never offers this item again.
      client.setQueriesData<ItemsPage>({ queryKey: ["review-items"] }, (page) =>
        page ? { ...page, items: page.items.map((i) => (i.item_id === item.item_id ? { ...i, state } : i)) } : page,
      );
      return { before, lists };
    },
    onError: (_error, _act, context) => {
      if (context?.before) client.setQueryData(key, context.before);
      for (const [listKey, page] of context?.lists ?? []) client.setQueryData(listKey, page);
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: key });
      void client.invalidateQueries({ queryKey: ["review-items"] });
    },
  });
}

export type BulkAct = { action: "approve" } | { action: "reject"; reason: string; reason_code: RejectCode };

export function useBulk() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ items, act }: { items: readonly Item[]; act: BulkAct }) =>
      (
        await unwrap(
          api.POST("/v1/review/items/bulk", {
            body: {
              action: act.action,
              items: items.map((i) => ({ item_id: i.item_id, version: i.version })),
              ...(act.action === "reject" ? { reason: act.reason, reason_code: act.reason_code } : {}),
            },
          }),
        )
      ).data,
    onSettled: () => void client.invalidateQueries({ queryKey: ["review-items"] }),
  });
}

/** Single-key shortcuts for this screen; off while typing (lib/studio `isShortcut`). */
export function useShortcuts(handlers: Record<string, () => void>, enabled = true) {
  useEffect(() => {
    if (!enabled) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" && !isShortcut(event)) return;
      const run = handlers[event.key];
      if (!run) return;
      event.preventDefault();
      run();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [handlers, enabled]);
}
