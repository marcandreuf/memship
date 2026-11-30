import { NextRequest } from "next/server";
import { proxyToApi } from "@/lib/proxy";

/** Unauthenticated, and it establishes no session: the invitee is sent to the
 *  login form afterwards, which keeps the API's `_set_session_cookie` the one
 *  place a session is minted. `id` is the invitation token. */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const body = await request.json();

  return proxyToApi(
    request,
    `/auth/invitations/${encodeURIComponent(id)}/accept`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
}
