// Where a visitor lands when their browser asks for a language memship does not
// support (#702). Before this, an unsupported `Accept-Language` was given `es`
// from next-intl's static `defaultLocale` — not because the club chose it, so a
// Catalan club whose visitors are Catalan speakers could not change it.
//
// **This spec never writes the club locale.** That setting is the single
// `organization_settings` row every worker shares, and a spec that switched it
// would change the language every other spec reads. It asserts against whatever
// the club is configured to, read from the branding endpoint, so it stays a real
// assertion whatever the seed says rather than hardcoding `es` and passing by
// coincidence.

describe("Locale fallback for an unsupported language", () => {
  const unsupported = "de";

  // Every test here starts from "this visitor has expressed no preference".
  // `NEXT_LOCALE` outranks `Accept-Language` by design — a choice the visitor
  // made beats a guess from their browser — and Cypress keeps one browser
  // cookie jar for the whole run, so without this the cookie another spec left
  // behind answers every request and nothing below is actually tested. That it
  // did so on the first run is the precedence working, not a fault.
  beforeEach(() => {
    cy.clearCookies();
  });

  function landingFor(acceptLanguage: string) {
    return cy.request({
      url: "/",
      headers: { "Accept-Language": acceptLanguage },
      followRedirect: false,
    });
  }

  it("honours a supported language, which is the behaviour that must not change", () => {
    landingFor("ca").its("headers.location").should("match", /\/ca$/);
    landingFor("en").its("headers.location").should("match", /\/en$/);
  });

  it("honours a supported language by its primary subtag", () => {
    // `en-GB` is not in the supported set; `en` is. Matching the primary subtag
    // is why the check cannot be plain set membership.
    landingFor("en-GB,en;q=0.9").its("headers.location").should("match", /\/en$/);
  });

  it("sends an unsupported language through the resolver, not to a constant", () => {
    landingFor(unsupported)
      .its("headers.location")
      .should("include", "/locale-resolve");
  });

  it("resolves an unsupported language to the club's own locale, via the resolver", () => {
    // Both halves are asserted together on purpose. While the club locale is
    // `es` — the seed's value, and the constant this issue removed — the final
    // destination alone proves nothing: the old behaviour reached `/es` too.
    // Checking that the chain *went through the resolver* to get there is what
    // makes this fail on the old code, and it keeps working if the seed's locale
    // ever changes. Verified by reverting the middleware: without the fix this
    // test's resolver assertion fails while its destination assertion passes.
    cy.request("/api/settings/branding").then((branding) => {
      const clubLocale = branding.body.locale;

      cy.request({
        url: "/",
        headers: { "Accept-Language": unsupported },
        followRedirect: true,
      })
        .its("redirects")
        .should((redirects: string[]) => {
          expect(redirects.join(" ")).to.include("/locale-resolve");
          expect(redirects[redirects.length - 1]).to.include(`/${clubLocale}`);
        });
    });
  });

  it("redirects relatively, so a proxied deployment is not sent to the container", () => {
    // The assertion the rest of this spec was missing, and the reason #727
    // shipped. Every check here ran against the frontend served directly on
    // localhost, where an absolute Location built from `request.url` resolves
    // to the same place and nothing looks wrong. Behind a reverse proxy,
    // `request.url` is the container's own bind address, so the header went out
    // as `https://0.0.0.0:3000/es/` and the visitor reached nothing.
    //
    // A relative Location is correct in BOTH topologies, so asserting it is
    // relative catches the defect without needing a proxy in front of the
    // suite. On the pre-fix code this fails here, served directly, which is
    // exactly the property that makes it a regression test.
    cy.request({
      url: "/locale-resolve?next=%2F",
      headers: { "Accept-Language": unsupported },
      followRedirect: false,
    })
      .its("headers.location")
      .should((location: string) => {
        expect(location, "Location must be a same-origin path").to.match(/^\//);
        expect(location, "Location must carry no scheme or host").to.not.include("://");
      });
  });

  it("refuses to redirect off-site through the next parameter", () => {
    // `next` comes back through the visitor's browser, so it is
    // attacker-controlled: without a guard this route is an open redirect
    // wearing a locale's clothes. `//host` is the case a bare "starts with /"
    // check misses, because `new URL()` reads it as a host rather than a path.
    const hostile = ["//evil.test/x", "https://evil.test", "/\\evil.test"];

    hostile.forEach((next) => {
      cy.request({
        url: `/locale-resolve?next=${encodeURIComponent(next)}`,
        followRedirect: false,
      })
        .its("headers.location")
        .should("not.include", "evil.test");
    });
  });

  it("keeps the path the visitor actually asked for", () => {
    cy.request({
      url: "/activities",
      headers: { "Accept-Language": unsupported },
      followRedirect: false,
    })
      .its("headers.location")
      .should("include", "next=%2Factivities");
  });
});
