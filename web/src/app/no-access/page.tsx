"use client";

import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";
import { useAuth } from "@/lib/auth";

function NoAccess() {
  const { user } = useAuth();
  return (
    <Shell title="No access yet">
      <p>You are signed in, but this account has no role yet.</p>
      <p className="mt-2 text-sm text-muted-fg">
        An administrator grants roles. Account id: <code data-testid="uid">{user?.uid}</code>
      </p>
    </Shell>
  );
}

export default function NoAccessPage() {
  return (
    <Guarded>
      <NoAccess />
    </Guarded>
  );
}
