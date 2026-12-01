"use client";

import { useQuery } from "@tanstack/react-query";

import { FixtureBanner } from "@/components/FixtureBanner";
import { Guarded } from "@/components/Guarded";
import { MathText } from "@/components/Math";
import { Shell } from "@/components/Shell";
import { Card } from "@/components/ui/card";
import { useApi, useMe } from "@/lib/api";
import { useAuth } from "@/lib/auth";

/** The student area's shell (B40): who is signed in, and one served question with its maths
 * rendered. The player, report card and probe arrive in B42. */
function StudentHome() {
  const { config } = useAuth();
  const me = useMe();
  const api = useApi();
  const next = useQuery({
    queryKey: ["practice-next", config.shellTopic],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/v1/practice/next", {
        params: { query: { concept_id: config.shellTopic } },
      });
      if (error || !data) throw new Error(`practice ${response.status}`);
      return { question: data.question, version: response.headers.get("x-content-version") };
    },
  });

  return (
    <>
      <FixtureBanner version={next.data?.version} />
      <Shell title="Practice">
        <section className="space-y-4">
          <p className="text-sm text-muted-fg">
            Signed in as a student{me.data?.roles.length ? ` (roles: ${me.data.roles.join(", ")})` : ""}.
          </p>
          <Card>
            <h2 className="mb-3 font-semibold">A question from {config.shellTopic}</h2>
            {next.isPending && <p className="text-muted-fg">Loading…</p>}
            {next.isError && <p className="text-danger">No question could be loaded.</p>}
            {next.data && (
              <div data-testid="question">
                <MathText text={next.data.question.text} className="block leading-relaxed" />
                <ol className="mt-4 space-y-2">
                  {next.data.question.options.map((o) => (
                    <li key={o.label} className="flex gap-2">
                      <span className="font-medium">{o.label}.</span>
                      <MathText text={o.text} />
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </Card>
        </section>
      </Shell>
    </>
  );
}

export default function StudentPage() {
  return (
    <Guarded>
      <StudentHome />
    </Guarded>
  );
}
