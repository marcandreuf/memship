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

// One declaration per method: check-proxy-routes reads only this form.
export async function GET(request: NextRequest, context: Context) {
  return forward(request, context);
}

export async function PUT(request: NextRequest, context: Context) {
  return forward(request, context);
}

export async function PATCH(request: NextRequest, context: Context) {
  return forward(request, context);
}

export async function DELETE(request: NextRequest, context: Context) {
  return forward(request, context);
}
