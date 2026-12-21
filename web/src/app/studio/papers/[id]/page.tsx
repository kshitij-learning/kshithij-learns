"use client";

import { useParams } from "next/navigation";

import { PaperView } from "@/components/studio/PaperView";

export default function StudioPaper() {
  const { id } = useParams<{ id: string }>();
  return <PaperView key={id} id={id} />;
}
