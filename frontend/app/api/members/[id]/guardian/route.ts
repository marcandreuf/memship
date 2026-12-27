import { NextRequest } from "next/server";
import { proxyToApi } from "@/lib/proxy";

type Context = { params: Promise<{ id: string }> };

async function forward(request: NextRequest, { params }: Context) {
  const { id } = await params;
  const hasBody = request.method === "PUT" || request.method === "PATCH";
  return proxyToApi(request, `/members/${id}/guardian`, {
    method: request.method,
    ...(hasBody && {
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
    }),
  });
}

export { forward as GET, forward as PUT, forward as PATCH, forward as DELETE };
