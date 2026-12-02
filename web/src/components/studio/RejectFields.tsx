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
      <label className="flex flex-col text-sm">
        Reason code
        <select
          autoFocus
          value={code}
          onChange={(e) => setCode(e.target.value as RejectCode | "")}
          className="h-9 rounded-md border border-border bg-bg px-2"
        >
          <option value="">Choose…</option>
          {REJECT_CODES.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col text-sm">
        Reason
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={2000}
          rows={2}
          className="rounded-md border border-border bg-bg p-2"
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
