"use client";

import { useQuery } from "@tanstack/react-query";

import { GapList } from "@/components/student/GapList";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";

/** Progress and gaps (§13): the gap profile with the evidence behind it. */
export default function Progress() {
  const api = useApi();
  const gaps = useQuery({
    queryKey: ["gaps"],
    queryFn: async () => (await unwrap(api.GET("/v1/me/gaps", { params: { query: { evidence: 3 } } }))).data,
  });
  return (
    <section className="space-y-5">
      <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">Your progress</h1>
      <p className="max-w-prose text-sm text-muted-fg">
        How likely a gap is in each concept, from your answers and quick checks. A gap is confirmed only
        after more than one sign of it.
      </p>
      {gaps.isPending && <Skeleton lines={4} />}
      {gaps.isError && <ErrorNote error={gaps.error} />}
      {gaps.data && <GapList gaps={gaps.data.gaps} />}
    </section>
  );
}
