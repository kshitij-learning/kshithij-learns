import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";

export default function OpsPage() {
  return (
    <Guarded>
      <Shell title="Ops Console">
        <p className="text-muted-fg">Runs, cost and decisions arrive in B44.</p>
      </Shell>
    </Guarded>
  );
}
