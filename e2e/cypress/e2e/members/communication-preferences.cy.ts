// The member's own email opt-out, on the profile **preferences** tab (#230,
// moved there by #701). Before #230 the preference had no write path at all —
// the column existed and the announcement audience read it, so the only way to
// set one was raw SQL.
//
// The switch saves on change rather than behind a Save button: the edit tab's
// button posts to /members/me/profile, and this lives on the member record.
//
// #701 moved this off the edit tab, and the language selector with it. Both are
// settings about how the product behaves rather than member data the club
// holds, and the edit tab now carries the club's own questions instead. Every
// test here therefore opens the tab first; reaching straight for the switch is
// what #701 broke.

describe("Communication Preferences", () => {
  beforeEach(() => {
    cy.loginAsMember();
    cy.visit("/en/profile");
    cy.contains('[role="tab"]', /preferences/i).click();
  });

  it("shows the club email toggle on the preferences tab", () => {
    cy.contains(/receive club emails/i).should("be.visible");
  });

  it("is not on the edit tab any more", () => {
    // The move is the point of #701, so assert it rather than assuming it. The
    // edit tab holds member data the club keeps; a product setting there sat
    // under a Save button that did not cover it.
    cy.contains('[role="tab"]', /edit profile/i).click();
    cy.get('[data-testid="email-opt-in"]').should("not.exist");
    cy.get('[data-testid="language-select"]').should("not.exist");
  });

  it("carries the language selector too", () => {
    cy.get('[data-testid="language-select"]').should("be.visible");
  });

  it("says what the toggle does not cover", () => {
    // Account and billing mail keep arriving, and the copy has to say so —
    // the preference reads as a blanket "don't email me" otherwise.
    cy.contains(/account emails/i).should("be.visible");
    cy.contains(/billing emails/i).should("be.visible");
  });

  it("switches club email off and keeps it off across a reload", () => {
    cy.get('[data-testid="email-opt-in"]')
      .invoke("attr", "data-state")
      .then((initial) => {
        const flipped = initial === "checked" ? "unchecked" : "checked";

        cy.get('[data-testid="email-opt-in"]').click();
        cy.contains(/saved/i).should("be.visible");
        cy.get('[data-testid="email-opt-in"]').should(
          "have.attr",
          "data-state",
          flipped
        );

        cy.reload();
        // The reload lands on the default tab, so the preference has to be
        // reached again the way a member would reach it.
        cy.contains('[role="tab"]', /preferences/i).click();
        cy.get('[data-testid="email-opt-in"]').should(
          "have.attr",
          "data-state",
          flipped
        );

        // Leave the seeded member as it was found — the suite shares it.
        cy.get('[data-testid="email-opt-in"]').click();
        cy.get('[data-testid="email-opt-in"]').should(
          "have.attr",
          "data-state",
          initial
        );
      });
  });
});
