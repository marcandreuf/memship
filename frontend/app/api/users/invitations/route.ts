import { NextRequest } from "next/server";
import { proxyToApi } from "@/lib/proxy";

/** Deliberately a static segment beside `app/api/users/[id]/route.ts`.
 *
 *  Next.js prefers a static segment over a dynamic one, so this claims
 *  `/api/users/invitations` rather than letting it fall into `[id]` and be
 *  proxied to `/users/invitations` as though "invitations" were a user id.
 *  The API has the mirror image of this ordering problem, solved there by
 *  mounting the invitations router before the users router (#63). */
export async function GET(request: NextRequest) {
  return proxyToApi(request, "/users/invitations");
}

export async function POST(request: NextRequest) {
  const body = await request.json();

  return proxyToApi(request, "/users/invitations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
