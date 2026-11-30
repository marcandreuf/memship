import { NextRequest } from "next/server";
import { proxyToApi } from "@/lib/proxy";

/** Unauthenticated: the accept page has to name the invitee before anyone
 *  signs in. `id` is the invitation token, encoded by the caller. */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;

  return proxyToApi(request, `/auth/invitations/${encodeURIComponent(id)}`);
}
