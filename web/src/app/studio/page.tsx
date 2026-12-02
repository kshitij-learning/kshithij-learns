"use client";

import { Suspense } from "react";

import { QueueView } from "@/components/studio/QueueView";

export default function StudioQueue() {
  return (
    <Suspense>
      <QueueView />
    </Suspense>
  );
}
