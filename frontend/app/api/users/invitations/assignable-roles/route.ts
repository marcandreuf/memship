import { NextRequest } from "next/server";
import { proxyToApi } from "@/lib/proxy";

/** A static segment beside `app/api/users/invitations/[id]/route.ts`, for the
 *  same reason the invitations route sits beside `users/[id]`: Next.js prefers
 *  the static one, so "assignable-roles" is never read as an invitation id. */
export async function GET(request: NextRequest) {
  return proxyToApi(request, "/users/invitations/assignable-roles");
}
