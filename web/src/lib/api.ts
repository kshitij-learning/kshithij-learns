"use client";

// The typed API client: types generated from openapi.json (src/lib/api-types.ts), so an API
// change that the app does not follow breaks the build, not production (§13).
import { useQuery } from "@tanstack/react-query";
import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "@/lib/api-types";
import { useAuth } from "@/lib/auth";

export type Api = ReturnType<typeof createClient<paths>>;

export function apiClient(token: () => Promise<string | null>, baseUrl = "/api"): Api {
  const client = createClient<paths>({ baseUrl });
  const bearer: Middleware = {
    async onRequest({ request }) {
      const value = await token();
      if (value) request.headers.set("Authorization", `Bearer ${value}`);
      return request;
    },
  };
  client.use(bearer);
  return client;
}

export function useApi(): Api {
  const { token } = useAuth();
  // An absolute URL: the browser accepts a relative one, but fetch outside it does not.
  return apiClient(token, typeof window === "undefined" ? "/api" : `${window.location.origin}/api`);
}

export function useMe() {
  const { status, user } = useAuth();
  const api = useApi();
  return useQuery({
    queryKey: ["me", user?.uid],
    enabled: status === "signed-in",
    queryFn: async () => {
      const { data, response } = await api.GET("/v1/me");
      if (!data) throw new Error(`/v1/me ${response.status}`);
      return data;
    },
  });
}

/** One page of a paper as an object URL (B12): the image needs the bearer token, so it is
 * fetched like any API call rather than named in an <img src>. */
export function usePageImage(paperId: string, page: number) {
  const { status, token } = useAuth();
  return useQuery({
    queryKey: ["paper-page", paperId, page],
    enabled: status === "signed-in",
    staleTime: Infinity,
    queryFn: async () => {
      const value = await token();
      const response = await fetch(`/api/v1/papers/${encodeURIComponent(paperId)}/pages/${page}`, {
        headers: value ? { Authorization: `Bearer ${value}` } : {},
      });
      if (!response.ok) throw new Error(`page ${page}: ${response.status}`);
      return URL.createObjectURL(await response.blob());
    },
  });
}
