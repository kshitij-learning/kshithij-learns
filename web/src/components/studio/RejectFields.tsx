"use client";

import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { REJECT_CODES, type RejectCode } from "@/lib/studio";

/** A rejection needs one of the eight codes and a reason (B08). */
export function RejectFields({
  busy,
  onReject,
  onCancel,
}: {
  busy: boolean;
  onReject: (reason: string, code: RejectCode) => void;
  onCancel: () => void;
}) {
  const [code, setCode] = useState<RejectCode | "">("");
  const [reason, setReason] = useState("");
  const ready = code !== "" && reason.trim() !== "";
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) onReject(reason.trim(), code);
  };
  return (
    <form onSubmit={submit} aria-label="Reject" className="flex w-full flex-col gap-2">
      <label className="flex flex-col gap-1 text-sm font-bold">
        Reason code
        <select
          autoFocus
          value={code}
          onChange={(e) => setCode(e.target.value as RejectCode | "")}
          className="h-9 rounded-xl border border-border-strong bg-surface font-normal focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring px-2"
        >
          <option value="">Choose…</option>
          {REJECT_CODES.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm font-bold">
        Reason
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={2000}
          rows={2}
          className="rounded-xl border border-border-strong bg-surface font-normal focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring p-2"
        />
      </label>
      <div className="flex gap-2">
        <Button type="submit" disabled={!ready || busy}>
          Reject
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
