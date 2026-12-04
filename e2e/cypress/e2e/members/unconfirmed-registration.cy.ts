/// <reference types="cypress" />

// #653: the approval queue says which applicants cannot be approved yet, and
// offers the way to ask for the confirmation instead of asserting it.
//
// Since #643 approving an unconfirmed registration answers 403, but the queue
// offered Approve for every row, so the admin found out by clicking and
// reading an error — and the only remedy beside the refusal was Confirm,
// which asserts the address on the admin's own authority. Now the row carries
// the state, Approve is disabled where it would be refused, and a resend
// button sends the applicant a fresh link.
//
// Each test registers its own applicant (`Date.now()` address), so nothing
// here depends on, or leaves anything for, another worker. The dev stack has
// no mail transport, which makes the resend refusal the honest answer to
// assert; the sent path is covered by the integration tests.
describe("Unconfirmed registration in the approval queue", () => {
  function registerApplicant() {
    const email = `unconfirmed-${Date.now()}-${Cypress._.random(1e6)}@examplee6e3b1.com`;
    return cy
      .request("POST", "/api/auth/register", {
        first_name: "Not",
        last_name: "Confirmed",
        email,
        password: "Unconfirmed-2026!",
      })
      .its("body.verification_token")
      .then((token) => {
        expect(token, "dev-mode registration returns a verification token").to.be
          .a("string");
        return cy.wrap({ email, token: String(token) });
      });
  }

  function queueRow(email: string) {
    cy.loginAsAdmin();
    cy.visit("/en/members/pending");
    return cy.contains("tr", email);
  }

  it("marks the row, disables Approve, and the resend answers honestly", () => {
    registerApplicant().then(({ email }) => {
      queueRow(email).within(() => {
        cy.contains("Email unconfirmed").should("be.visible");
        cy.contains("button", "Approve").should("be.disabled");
        // No transport on this stack: the admin is told the truth rather
        // than shown a success for a mail that never left (#40).
        cy.contains("button", "Send the link again").click();
      });
      cy.contains("Email is not configured for this club").should("be.visible");
    });
  });

  it("a confirmed applicant has a plain row and a live Approve", () => {
    registerApplicant().then(({ email, token }) => {
      cy.request("POST", "/api/auth/verify-email", { token });
      queueRow(email).within(() => {
        cy.contains("Email unconfirmed").should("not.exist");
        cy.contains("button", "Send the link again").should("not.exist");
        cy.contains("button", "Approve").should("be.enabled");
      });
    });
  });
});
