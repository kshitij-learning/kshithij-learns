"use client";

import { useParams } from "next/navigation";

import { RecordView } from "@/components/studio/RecordView";

export default function StudioItem() {
  const { id } = useParams<{ id: string }>();
  return <RecordView key={id} id={id} />;
}
