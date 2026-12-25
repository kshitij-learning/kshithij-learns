"use client";

import { type ConfirmationResult, RecaptchaVerifier, signInWithPhoneNumber } from "firebase/auth";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useMe } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { guard, safeNext } from "@/lib/guard";

function SignIn() {
  const { auth, config, status } = useAuth();
  const me = useMe();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [pending, setPending] = useState<ConfirmationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const roles = useMemo(() => me.data?.roles ?? (me.isError ? [] : null), [me.data, me.isError]);
  useEffect(() => {
    if (status !== "signed-in") return;
    const decision = guard("/sign-in", { status, roles });
    if (decision.kind === "redirect") router.replace(next ?? decision.to);
  }, [status, roles, next, router]);

  // From the config, not `auth`: the server never has an `auth`, and both must render alike.
  if (!config.firebaseApiKey || !config.firebaseProject) {
    return <p className="text-danger">Sign-in is not configured for this environment.</p>;
  }

  async function sendCode(event: FormEvent) {
    event.preventDefault();
    if (!auth) return;
    setBusy(true);
    setError(null);
    try {
      const verifier = new RecaptchaVerifier(auth, "recaptcha", { size: "invisible" });
      setPending(await signInWithPhoneNumber(auth, phone.trim(), verifier));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      await pending.confirm(code.trim());
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="w-full max-w-sm">
      <h1 className="mb-4 text-xl font-semibold">Sign in</h1>
      {config.testNumbersOnly && (
        <p className="mb-4 text-sm text-muted-fg">This environment accepts test phone numbers only.</p>
      )}
      {pending === null ? (
        <form onSubmit={sendCode} className="space-y-3">
          <label className="block text-sm font-medium" htmlFor="phone">
            Phone number
          </label>
          <Input
            id="phone"
            type="tel"
            autoComplete="tel"
            placeholder="+91 98765 43210"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            required
          />
          <Button type="submit" disabled={busy} className="w-full">
            Send code
          </Button>
        </form>
      ) : (
        <form onSubmit={confirm} className="space-y-3">
          <label className="block text-sm font-medium" htmlFor="code">
            Code sent to {phone}
          </label>
          <Input
            id="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            required
          />
          <Button type="submit" disabled={busy} className="w-full">
            Sign in
          </Button>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {error}
        </p>
      )}
      <div id="recaptcha" />
    </Card>
  );
}

function message(e: unknown): string {
  const code = (e as { code?: string }).code ?? "";
  if (code.includes("invalid-verification-code")) return "That code is not right.";
  if (code.includes("invalid-phone-number")) return "Enter the number with its country code, e.g. +91.";
  if (code.includes("too-many-requests")) return "Too many tries. Wait a little and try again.";
  return code ? `Sign-in failed (${code}). Try again.` : "Sign-in failed. Try again.";
}

export default function SignInPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-bg p-4 text-fg">
      <Suspense>
        <SignIn />
      </Suspense>
    </main>
  );
}
