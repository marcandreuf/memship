/// <reference types="cypress" />

// Invitations (#63): the only in-app way to onboard a second administrator.
// Before this, an install with `public_registration` off had no path at all,
// and a club that lost its only super admin needed shell access to the server.
//
// **Every invited address is unique per run** (`Date.now()`), and that is
// load-bearing rather than tidiness. Accepting creates a real verified
// account, and decision 12 refuses to invite an address a verified account
// already holds. A fixed address would therefore pass on a fresh database and
// 409 on every run after it, which is #117's shape exactly: a spec that
// depends on what an earlier run left behind.
//
// This spec reads `features.custom_roles` (the role picker is populated from
// the roles API) but never writes it, so it is a monotonic reader and needs no
// pinned worker. It lives under `roles/` because that is where the pinned
// worker runs, beside `roles-feature-flag.cy.ts`, which turns that flag off
// inside its tests.
//
// Only the copy-link delivery path is exercised. The dev stack has no mail
// transport, which is the state decision 4 was written for, and asserting an
// actual send needs a mailbox the suite does not have — the integration tests
// cover the emailed branch.
describe("Roles — invitations", { tags: ["@roles"] }, () => {
  const invited = `invitee-${Date.now()}@examplee6e3b1.com`;

  const openInvitations = () => {
    cy.visit("/en/settings");
    cy.contains('[role="tab"]', "Invitations").click();
  };

  // `filter(":visible")` is load-bearing, not defensive. `TabsNav` renders the
  // settings tab bar *and* its narrow-container select into the DOM together,
  // one hidden by a container query, so a bare `[role="option"]` query on this
  // page can resolve to an option nobody can click. The same pattern is in
  // `bookings/pay-to-confirm-flows.cy.ts` for the same reason.
  const pickRole = (name: string) => {
    cy.get('[data-testid="invitation-role"]').click();
    cy.get('[role="option"]').filter(":visible").contains(name).click();
  };

  it("invites, accepts, and the new account can sign in", { tags: ["@smoke"] }, () => {
    cy.loginAsSuperAdmin();
    openInvitations();

    cy.get('[data-testid="invitation-email"]').type(invited);
    pickRole("Administrator");
    cy.get('[data-testid="invitation-submit"]').click();

    // The link is shown whether or not the mail went out, because on an
    // install with no transport it is the whole delivery mechanism.
    cy.get('[data-testid="invitation-issued"]').should("be.visible");
    cy.get('[data-testid="invitation-link"]')
      .invoke("val")
      .then((value) => {
        const token = new URL(String(value)).searchParams.get("token");
        expect(token, "the accept URL carries a token").to.be.a("string");

        cy.get(`[data-testid="invitation-${invited}"]`)
          .should("contain", "Pending")
          .and("contain", "Administrator");

        cy.logout();

        // Visited in `en` rather than through the returned URL, which is built
        // in the organization's locale so the mail reads in the club's
        // language. The token is what matters here.
        cy.visit(`/en/invitation?token=${token}`);
        cy.contains(invited).should("be.visible");

        cy.get('[data-testid="invitation-first-name"]').type("Nova");
        cy.get('[data-testid="invitation-last-name"]').type("Admin");
        cy.get('[data-testid="invitation-password"]').type("TestInvited1!");
        cy.get('[data-testid="invitation-confirm"]').type("TestInvited1!");
        cy.get('[data-testid="invitation-accept"]').click();

        cy.contains("Account created", { timeout: 15000 }).should("be.visible");

        // No session was established by accepting, deliberately: the API's
        // `_set_session_cookie` stays the one place a session is minted.
        cy.login(invited, "TestInvited1!");
        cy.logout();

        // Asserted here rather than in an `it` of its own, which would have
        // depended on this one having run. A spec whose tests only pass in
        // order is the same defect as one depending on another spec's
        // leftovers, just at a smaller scale.
        cy.loginAsSuperAdmin();
        openInvitations();
        cy.get(`[data-testid="invitation-${invited}"]`)
          .should("contain", "Accepted")
          .within(() => {
            // It is an account now. Nothing to resend or withdraw, so the
            // actions are gone rather than failing on click.
            cy.contains("button", "Resend").should("not.exist");
            cy.contains("button", "Revoke").should("not.exist");
          });
      });
  });

  it("revokes a pending invitation and kills its link", () => {
    const doomed = `revoked-${Date.now()}@examplee6e3b1.com`;
    cy.loginAsSuperAdmin();
    openInvitations();

    cy.get('[data-testid="invitation-email"]').type(doomed);
    pickRole("Administrator");
    cy.get('[data-testid="invitation-submit"]').click();

    cy.get('[data-testid="invitation-link"]')
      .invoke("val")
      .then((value) => {
        const token = new URL(String(value)).searchParams.get("token");

        cy.get(`[data-testid="invitation-${doomed}"]`)
          .contains("button", "Revoke")
          .click();
        cy.get(`[data-testid="invitation-${doomed}"]`)
          .should("contain", "Revoked");

        cy.logout();
        cy.visit(`/en/invitation?token=${token}`);
        // The same message a never-existing token gets: the API answers one
        // 404 for unknown, expired, revoked and accepted (decision 8), and the
        // page must not add a distinction the API refused to make.
        cy.contains("not valid").should("be.visible");
      });
  });

  it("refuses to invite an address that already has an account", () => {
    cy.loginAsSuperAdmin();
    openInvitations();

    cy.get('[data-testid="invitation-email"]').type("member@examplee6e3b1.com");
    pickRole("Administrator");
    cy.get('[data-testid="invitation-submit"]').click();

    // Decision 12: that person has a way in already, so what is wanted is a
    // role change. The toast carries the server's own sentence.
    cy.contains("already has an account").should("be.visible");
  });
});
