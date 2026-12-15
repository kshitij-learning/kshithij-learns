"use client";

import { type FormEvent, useState } from "react";

import { MathText } from "@/components/Math";
import { Button } from "@/components/ui/button";
import { type Built, type Field, fieldsOf, parseRaw, payloadOf, same } from "@/lib/studio";

const hasMath = (text: string) => text.includes("$");

function FieldInput({ field, onChange }: { field: Field; onChange: (f: Field) => void }) {
  const id = `field-${field.name}`;
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-bold">
        {field.name}
      </label>
      {field.kind === "boolean" ? (
        <input id={id} type="checkbox" checked={field.value} onChange={(e) => onChange({ ...field, value: e.target.checked })} />
      ) : field.kind === "number" ? (
        <input
          id={id}
          inputMode="decimal"
          value={field.value}
          onChange={(e) => onChange({ ...field, value: e.target.value })}
          className="h-9 w-40 rounded-xl border border-border-strong bg-surface font-normal focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring px-2"
        />
      ) : (
        <textarea
          id={id}
          value={field.value}
          rows={field.kind === "json" ? 4 : Math.min(6, Math.max(2, Math.ceil(field.value.length / 80)))}
          onChange={(e) => onChange({ ...field, value: e.target.value })}
          className={`w-full rounded-xl border border-border-strong bg-surface font-normal focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring p-2 text-sm ${field.kind === "json" ? "font-mono" : ""}`}
        />
      )}
      {field.kind === "text" && hasMath(field.value) && (
        <p aria-label={`${field.name} preview`} className="rounded-xl bg-muted p-3 text-sm">
          <MathText text={field.value} />
        </p>
      )}
    </div>
  );
}

/** Edit the draft (B41 decision 2): a field per key, with a live maths preview, or the whole
 * draft as raw JSON. Saving approves with changes; the server keeps the JSON Patch. */
export function EditForm({
  draft,
  busy,
  onSave,
  onCancel,
}: {
  draft: Record<string, unknown>;
  busy: boolean;
  onSave: (payload: Record<string, unknown>) => void;
  onCancel: () => void;
}) {
  const [fields, setFields] = useState(() => fieldsOf(draft));
  const [raw, setRaw] = useState<string | null>(null);
  const built: Built = raw === null ? payloadOf(fields) : parseRaw(raw);
  const unchanged = "payload" in built && same(built.payload, draft);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if ("payload" in built && !unchanged) onSave(built.payload);
  };
  const toggleRaw = () => {
    if (raw === null) {
      setRaw(JSON.stringify("payload" in built ? built.payload : draft, null, 2));
    } else {
      const parsed = parseRaw(raw);
      if ("payload" in parsed) setFields(fieldsOf(parsed.payload));
      setRaw(null);
    }
  };
  return (
    <form onSubmit={submit} aria-label="Edit draft" className="space-y-3">
      {raw === null ? (
        fields.map((f, i) => (
          <FieldInput key={f.name} field={f} onChange={(next) => setFields(fields.map((g, j) => (j === i ? next : g)))} />
        ))
      ) : (
        <label className="block text-sm font-bold">
          Draft as JSON
          <textarea
            value={raw}
            onChange={(e) => setRaw(e.target.value)}
            rows={14}
            className="mt-1 w-full rounded-xl border border-border-strong bg-surface font-normal focus-visible:border-primary focus-visible:outline-2 focus-visible:outline-ring p-2 font-mono text-xs"
          />
        </label>
      )}
      {"error" in built && (
        <p role="alert" className="text-sm text-danger">
          {built.error}
        </p>
      )}
      {unchanged && <p className="text-sm text-muted-fg">No changes yet. To accept the draft as it is, approve it.</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy || "error" in built || unchanged}>
          Save and approve
        </Button>
        <Button type="button" variant="ghost" onClick={toggleRaw}>
          {raw === null ? "Edit as JSON" : "Edit as fields"}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
