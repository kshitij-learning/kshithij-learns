"use client";

import { useParams } from "next/navigation";

import { ChapterView } from "@/components/studio/ChapterView";

export default function StudioChapter() {
  const { id } = useParams<{ id: string }>();
  return <ChapterView key={id} id={id} />;
}
