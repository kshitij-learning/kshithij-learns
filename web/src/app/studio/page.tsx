import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";

export default function StudioPage() {
  return (
    <Guarded>
      <Shell title="Faculty Studio">
        <p className="text-muted-fg">The review queue arrives in B41.</p>
      </Shell>
    </Guarded>
  );
}
