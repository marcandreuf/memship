describe("Payment Providers — Super Admin", () => {
  beforeEach(() => {
    cy.loginAsSuperAdmin();
    cy.visit("/en/settings");
    cy.settingsTab("Payments", "Payment Providers");
  });

  it("shows Payment Providers tab and list", () => {
    cy.contains("SEPA Direct Debit").should("be.visible");
  });

  it("shows provider status", () => {
    cy.contains("SEPA Direct Debit")
      .closest("[class*='rounded-lg border']")
      .should("be.visible");
    // Should show a status label (Active, Test, or Disabled)
    cy.contains("SEPA Direct Debit")
      .parent()
      .invoke("text")
      .should("match", /Active|Test|Disabled/);
  });

  it("can toggle provider status, and restores it", () => {
    // Restored because the SEPA row is shared, durable state: it is the seeded
    // default provider, and `payment_providers` is instance configuration that
    // survives `seed --test --reset-club-data` — a toggle left flipped used to
    // alternate the instance's config between runs (#117). Each write is
    // awaited before the next click: the switch disables itself while the
    // write is in flight, and a click on a disabled control is swallowed (the
    // in-flight-save lesson in CLAUDE.md's E2E notes).
    cy.intercept("POST", "/api/payment-providers/*/toggle").as("toggle");
    const sepaSwitch = () =>
      cy
        .contains("SEPA Direct Debit")
        .closest("[class*='rounded-lg border']")
        .find("button[role='switch']");

    sepaSwitch()
      .invoke("attr", "aria-checked")
      .then((initial) => {
        const flipped = initial === "true" ? "false" : "true";

        sepaSwitch().click();
        cy.wait("@toggle").its("response.statusCode").should("eq", 200);
        sepaSwitch().should("have.attr", "aria-checked", flipped);

        sepaSwitch().should("not.be.disabled").click();
        cy.wait("@toggle").its("response.statusCode").should("eq", 200);
        sepaSwitch().should("have.attr", "aria-checked", initial);
      });
  });

  it("can test provider connection", () => {
    cy.contains("SEPA Direct Debit")
      .closest("[class*='rounded-lg border']")
      .find("button[title='Test Connection']")
      .click();
    cy.contains("Configuration is valid").should("be.visible");
  });

  it("shows Add Provider button and type selector", () => {
    cy.contains("button", "Add Provider").click();
    // Should show type selector with at least SEPA and Stripe
    cy.contains("Stripe").should("be.visible");
  });
});

describe("Payment Providers — Admin (non-super)", () => {
  beforeEach(() => {
    cy.loginAsAdmin();
    cy.visit("/en/settings");
  });

  it("does not show Payment Providers tab", () => {
    cy.contains("button", "Payment Providers").should("not.exist");
  });
});
