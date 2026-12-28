import createMiddleware from "next-intl/middleware";
import { NextRequest, NextResponse } from "next/server";
import { routing } from "@/lib/i18n/routing";
import { locales } from "@/lib/i18n/config";

const intlMiddleware = createMiddleware(routing);

const LOCALE_COOKIE = "NEXT_LOCALE";
const RESOLVER_PATH = "/locale-resolve";

/**
 * next-intl's middleware, with one case taken away from it (#702).
 *
 * A request that names no supported language, and carries no prior choice, is
 * sent to `/locale-resolve` instead of being given the static `defaultLocale`.
 * That route reads the club's own locale and redirects on. Everything else is
 * delegated untouched, which is the scope line: **a supported
 * `Accept-Language` must keep winning**, because a Catalan speaker visiting a
 * Spanish club is better served in Catalan.
 *
 * The branding fetch is in the route rather than here on purpose. This matcher
 * runs on every non-asset path, so resolving the club locale here would be a
 * fetch on every request in the application — rejected by name as #686's
 * decision 7.
 */
export default function middleware(request: NextRequest) {
  if (shouldResolveClubLocale(request)) {
    const url = new URL(RESOLVER_PATH, request.url);
    url.searchParams.set(
      "next",
      request.nextUrl.pathname + request.nextUrl.search
    );
    return NextResponse.redirect(url);
  }
  return intlMiddleware(request);
}

function shouldResolveClubLocale(request: NextRequest): boolean {
  // Already prefixed: next-intl owns it, and the visitor has said which one.
  if (hasLocalePrefix(request.nextUrl.pathname)) return false;
  // A prior choice outranks both the header and the club's setting.
  if (request.cookies.has(LOCALE_COOKIE)) return false;
  return !headerNamesSupportedLocale(request.headers.get("accept-language"));
}

function hasLocalePrefix(pathname: string): boolean {
  return locales.some(
    (locale) => pathname === `/${locale}` || pathname.startsWith(`/${locale}/`)
  );
}

/**
 * Whether `Accept-Language` names a language the product supports.
 *
 * Matches on the primary subtag, so `en-GB` counts as `en` — the same widening
 * next-intl does, and the reason this cannot be a plain set membership test.
 * A missing header, and a bare `*`, both name nothing supported and therefore
 * belong to the club: `*` says "any", and the club's own locale is a better
 * answer to that than a constant.
 *
 * `q=0` is an explicit refusal of a language rather than a preference for it,
 * so a tag carrying it does not count as naming that language.
 */
function headerNamesSupportedLocale(header: string | null): boolean {
  if (!header) return false;

  return header.split(",").some((part) => {
    const [tag, ...params] = part.trim().split(";");
    const quality = params
      .map((p) => p.trim())
      .find((p) => p.startsWith("q="));
    if (quality && Number(quality.slice(2)) === 0) return false;

    const primary = tag.trim().toLowerCase().split("-")[0];
    return (locales as readonly string[]).includes(primary);
  });
}

export const config = {
  // `locale-resolve` is excluded so next-intl never prefixes the route whose
  // whole job is to work out what the prefix should be. Without it the resolver
  // would be redirected to `/es/locale-resolve` and never run.
  matcher: ["/((?!api|locale-resolve|_next|_vercel|.*\\..*).*)"],
};
