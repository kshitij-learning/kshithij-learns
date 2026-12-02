"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";

import { ProbePanel } from "@/components/student/ProbePanel";
import { useTutor } from "@/components/tutor/TutorContext";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { ReportCard } from "@/components/student/ReportCard";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";

/** A report card read back later (GET /v1/reports/{answer_id}). */
export default function Report() {
  const answerId = Number(useParams<{ answerId: string }>().answerId);
  const api = useApi();
  const tutor = useTutor();
  const { config } = useAuth();
  const report = useQuery({
    queryKey: ["report", answerId],
    enabled: Number.isInteger(answerId) && answerId > 0,
    queryFn: async () =>
      (await unwrap(api.GET("/v1/reports/{answer_id}", { params: { path: { answer_id: answerId } } }))).data,
  });
  if (!Number.isInteger(answerId) || answerId <= 0) return <ErrorNote error={new Error("bad id")} />;
  if (report.isPending) return <Skeleton lines={6} />;
  if (report.isError) return <ErrorNote error={report.error} />;
  const card = report.data.card;
  return (
    <section className="space-y-4">
      <ReportCard answer={report.data} />
      {config.tutorEnabled && report.data.is_correct === false && (
        <Button variant="ghost" onClick={() => tutor.open(`Why was my answer ${answerId} wrong?`)}>
          Ask the tutor about this
        </Button>
      )}
      {card && "probe" in card && card.probe && <ProbePanel answerId={answerId} probe={card.probe} />}
    </section>
  );
}
