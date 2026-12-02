import { upstream } from "@/lib/config";
import { forward } from "@/lib/proxy";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ path: string[] }> };

async function handle(request: Request, { params }: Context): Promise<Response> {
  const path = (await params).path;
  return forward(request, upstream(path), path);
}

export { handle as DELETE, handle as GET, handle as PATCH, handle as POST, handle as PUT };
