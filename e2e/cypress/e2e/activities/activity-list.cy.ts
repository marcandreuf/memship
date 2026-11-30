describe("Activity List — Admin", () => {
  beforeEach(() => {
    cy.loginAsAdmin();
    cy.visit("/en/activities");
  });

  it("shows activity list page with title", () => {
    cy.contains("h1", "Activities").should("be.visible");
  });

  it("shows create activity button for admin", () => {
    cy.contains("button", /new activity/i).should("be.visible");
  });

  it("shows activity table with data", () => {
    cy.get("table thead").should("be.visible");
    cy.get("table tbody tr").should("have.length.greaterThan", 0);
  });

  it("displays seeded activities", () => {
    cy.get('input[placeholder*="Search"]').type("Soccer");
    cy.contains("Summer Soccer Camp").should("be.visible");
  });

  it("shows all statuses for admin via filter", () => {
    // Admin can filter to see draft activities.
    // Scope to the dropdown option: "Draft" also appears as a status badge in
    // the table, and the open select puts pointer-events:none on the body, so
    // an unscoped cy.contains can match the badge and never be clickable.
    cy.get("select, [role='combobox']").first().click();
    cy.get("[role='option']").contains("Draft").click();
    cy.contains("Annual Gala Dinner").should("be.visible");
  });

  it("filters by search", () => {
    cy.get('input[placeholder*="Search"]').type("Soccer");
    cy.contains("Summer Soccer Camp").should("be.visible");
    cy.contains("Yoga Workshop").should("not.exist");
  });

  it("navigates to activity detail on row click", () => {
    cy.get('input[placeholder*="Search"]').type("Soccer");
    cy.contains("Summer Soccer Camp").click();
    cy.url().should("match", /\/activities\/\d+/);
    cy.contains("h1", "Summer Soccer Camp").should("be.visible");
  });
});

describe("Activity List — Member", () => {
  beforeEach(() => {
    cy.loginAsMember();
    cy.visit("/en/activities");
  });

  it("shows published activities as cards", () => {
    // Filtered by name, for the reason #461 documents. The unfiltered list
    // shows 20 newest-first and the seeded Summer Soccer Camp is exactly the
    // 20th, so any activity another worker publishes for the length of its
    // spec pushes it to page 2 and this fails on correct behaviour. The same
    // fix was applied to `registrations/eligibility-rules.cy.ts` 8.2 and never
    // here; the admin test above already searches before asserting.
    cy.get('input[placeholder*="Search"]').type("Soccer");
    cy.contains("Summer Soccer Camp").should("be.visible");
  });

  it("does not show draft activities", () => {
    cy.contains("Annual Gala Dinner").should("not.exist");
  });

  it("does not show create button", () => {
    cy.contains("button", /new activity/i).should("not.exist");
  });
});
