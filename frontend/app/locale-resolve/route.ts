import { NextRequest, NextResponse } from "next/server";
import { locales, defaultLocale, type Locale } from "@/lib/i18n/config";

const API_BASE_URL = process.env.API_BASE_URL || "http://localhost:8003";

/**
 * Where a visitor goes when their browser asks for a language memship does not
 * support (#702).
 *
 * next-intl 4 takes `defaultLocale` as static configuration, so an unsupported
 * `Accept-Language` landed on `es` from a constant — not because the club chose
 * it. A Catalan club whose visitors are Catalan speakers could not change that.
 *
 * This route exists so the branding fetch happens **here and not in
 * middleware**. `middleware.ts` matches every non-asset path, so resolving the
 * club locale there would be a fetch on every request in the application to
 * serve a case that only arises for a language the product does not support.
 * #686's decision 7 rejected that by name. The cost of this shape is one extra
 * hop, paid only by the requests this issue is about; a supported
 * `Accept-Language` never reaches here.
 *
 * Deliberately not cached. A memoised club locale would be stale for the length
 * of its TTL after an administrator changes the setting, and would need a
 * decided answer for the first request after a cold start, which resolves before
 * the fetch returns. This pays one fetch per unsupported-language landing
 * instead.
 *
 * It also does not set `NEXT_LOCALE`. Making the resolved locale sticky would
 * mean a visitor whose browser language later changes to a supported one keeps
 * being served the club's, because the cookie outranks the header — and
 * "a supported `Accept-Language` keeps winning" is the scope line this issue
 * draws.
 */
export async function GET(request: NextRequest) {
  const next = safeNextPath(request.nextUrl.searchParams.get("next"));
  const locale = await clubLocale();
  // A RELATIVE Location, deliberately, and not `NextResponse.redirect`, which
  // requires an absolute URL and would take its origin from `request.url`
  // (#727). Behind a reverse proxy that is the address the container was
  // reached on, not the one the visitor typed, so the header went out as
  // `https://0.0.0.0:3000/es/` and no browser could follow it. Every real
  // deployment is proxied and no test topology is, which is why this shipped.
  //
  // Relative costs nothing here: `safeNextPath` has already reduced `next` to a
  // same-origin absolute path, and the middleware hop into this route is
  // relative too. Reading `X-Forwarded-Host` would make a redirect that never
  // needed an origin depend on the operator's proxy configuration.
  return new NextResponse(null, {
    status: 307,
    headers: { Location: `/${locale}${next}` },
  });
}

/**
 * The `next` parameter, reduced to something that can only point back into this
 * application.
 *
 * It arrives from a redirect this application issued, but it arrives through the
 * visitor's browser, so it is attacker-controlled: without this, `?next=` is an
 * open redirect wearing a locale's clothes. A protocol-relative `//evil.test`
 * is the case a bare "starts with /" check misses, because `new URL()` reads it
 * as a host rather than a path.
 */
function safeNextPath(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//")) return "/";
  // A backslash is a path separator to some browsers but not to `new URL`,
  // which is the other way `//` sneaks past.
  if (raw.includes("\\")) return "/";
  return raw;
}

async function clubLocale(): Promise<Locale> {
  try {
    const res = await fetch(`${API_BASE_URL}/api/v1/settings/branding`, {
      cache: "no-store",
    });
    if (!res.ok) return defaultLocale;
    const data = await res.json();
    return isSupported(data?.locale) ? data.locale : defaultLocale;
  } catch {
    // An instance whose API is not answering still has to serve a page rather
    // than fail the navigation, and the static default is the only answer
    // available without it.
    return defaultLocale;
  }
}

function isSupported(value: unknown): value is Locale {
  return typeof value === "string" && (locales as readonly string[]).includes(value);
}
