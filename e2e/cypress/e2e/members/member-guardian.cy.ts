// A youth club records who answers for a minor member, and copies them on the
// member's mail (#708). The guardian is not a member.
const API = Cypress.env("API_URL") || "http://localhost:8003/api/v1";

describe("Member — legal guardian", () => {
  let memberId: number;
  let stamp: number;
  let surname: string;

  const yearsAgo = (years: number) => {
    const born = new Date();
    born.setFullYear(born.getFullYear() - years);
    return born.toISOString().slice(0, 10);
  };

  beforeEach(() => {
    stamp = Date.now();
    surname = `Guardian ${stamp}`;
    cy.loginAsAdmin();
    cy.request("POST", `${API}/members/`, {
      first_name: "Minor",
      last_name: surname,
      date_of_birth: yearsAgo(10),
    }).then((r) => {
      expect(r.status).to.eq(201);
      memberId = r.body.id;
    });
  });

  it("creates, corrects and removes a guardian", () => {
    cy.visit(`/en/members/${memberId}`);
    cy.get('[data-testid="minor-badge"]').should("be.visible");
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.contains("button", "Add guardian").click();

    cy.get('[role="dialog"]').within(() => {
      cy.get('[data-testid="guardian-mode-new"]').click();
      cy.contains("label", "First name").parent().find("input").type("Pat");
      cy.contains("label", "Last name").parent().find("input").type(surname);
      cy.contains("label", "Email")
        .parent()
        .find("input")
        .type(`pat-${stamp}@examplee6e3b1.com`);
      cy.contains("label", "Phone").parent().find("input").type("600111222");
      cy.contains("button", "Save").click();
    });

    cy.get('[data-testid="guardian-tab"]')
      .should("contain", `Pat ${surname}`)
      .and("contain", "600111222");

    cy.get('[data-testid="guardian-tab"]').contains("button", "Edit").click();
    cy.get('[role="dialog"]').within(() => {
      cy.contains("label", "Phone").parent().find("input").clear().type("600999888");
      cy.contains("button", "Save").click();
    });
    cy.get('[data-testid="guardian-tab"]').should("contain", "600999888");

    cy.get('[data-testid="guardian-tab"]').contains("button", "Delete").click();
    cy.get('[role="alertdialog"]').contains("button", "Delete").click();
    cy.get('[data-testid="guardian-tab"]').should("contain", "No guardian recorded.");
    cy.request(`${API}/members/${memberId}`).its("body.guardian").should("be.null");
  });

  it("picks a person already on record", () => {
    cy.request("POST", `${API}/members/`, {
      first_name: "Existing",
      last_name: `Parent ${stamp}`,
      email: `existing-${stamp}@examplee6e3b1.com`,
    });

    cy.visit(`/en/members/${memberId}`);
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.contains("button", "Add guardian").click();
    cy.get('[role="dialog"]').find("input").type(`Parent ${stamp}`);
    cy.contains("button", `Existing Parent ${stamp}`).click();
    cy.get('[role="dialog"]').contains("button", "Save").click();

    cy.get('[data-testid="guardian-tab"]').should(
      "contain",
      `existing-${stamp}@examplee6e3b1.com`,
    );
  });

  // The list of results used to float over a dialog too short to hold it, which
  // clipped it after the first entry.
  it("shows every search result inside the dialog", () => {
    [1, 2, 3, 4, 5].forEach((n) => {
      cy.request("POST", `${API}/members/`, {
        first_name: `Adult${n}`,
        last_name: `Homonym ${stamp}`,
      });
    });

    cy.visit(`/en/members/${memberId}`);
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.contains("button", "Add guardian").click();
    cy.get('[role="dialog"]').find("input").type(`Homonym ${stamp}`);
    [1, 2, 3, 4, 5].forEach((n) => {
      cy.contains("button", `Adult${n} Homonym ${stamp}`).should("be.visible");
    });
  });

  it("refuses a minor as guardian", () => {
    cy.request("POST", `${API}/members/`, {
      first_name: "Sibling",
      last_name: `Young ${stamp}`,
      date_of_birth: yearsAgo(12),
    });

    cy.visit(`/en/members/${memberId}`);
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.contains("button", "Add guardian").click();
    cy.get('[role="dialog"]').find("input").type(`Young ${stamp}`);
    cy.contains("button", `Sibling Young ${stamp}`).click();
    cy.get('[role="dialog"]').contains("button", "Save").click();

    // Read from the toast, not by visibility: with the dialog still open Cypress
    // takes the toast to be covered (see bookings-flow.cy.ts).
    cy.get("[data-sonner-toast]").should("contain.text", "A guardian cannot be a minor.");
    cy.request(`${API}/members/${memberId}`).its("body.guardian").should("be.null");
  });

  it("warns when the guardian has no email address", () => {
    cy.request("PUT", `${API}/members/${memberId}/guardian`, {
      person: { first_name: "Silent", last_name: surname },
    });

    cy.visit(`/en/members/${memberId}`);
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.get('[data-testid="guardian-tab"]').should(
      "contain",
      "The guardian has no email address, so no copies are sent.",
    );
  });

  it("stops treating the member as a minor once of age", () => {
    cy.request("PUT", `${API}/members/${memberId}/guardian`, {
      person: {
        first_name: "Pat",
        last_name: surname,
        email: `of-age-${stamp}@examplee6e3b1.com`,
      },
    });
    cy.request("PUT", `${API}/members/${memberId}`, { date_of_birth: yearsAgo(19) });

    cy.visit(`/en/members/${memberId}`);
    cy.get('[data-testid="minor-badge"]').should("not.exist");
    cy.contains('[role="tab"]', "Legal guardian").click();
    cy.get('[data-testid="guardian-tab"]')
      .should("contain", "This member is no longer a minor")
      .and("not.contain", "Change guardian");
  });

  it("offers neither the label nor the tab for an adult", () => {
    cy.request("PUT", `${API}/members/${memberId}`, { date_of_birth: yearsAgo(30) });

    cy.visit(`/en/members/${memberId}`);
    cy.contains('[role="tab"]', "Contact").should("be.visible");
    cy.contains('[role="tab"]', "Legal guardian").should("not.exist");
    cy.get('[data-testid="minor-badge"]').should("not.exist");
  });

  it("labels minors in the member list, on a desktop and on a phone", () => {
    cy.request("POST", `${API}/members/`, {
      first_name: "Grown",
      last_name: surname,
      date_of_birth: yearsAgo(30),
    });

    cy.visit(`/en/members?search=${encodeURIComponent(surname)}`);
    cy.contains("td", `Minor ${surname}`)
      .find('[data-testid="minor-badge"]')
      .should("be.visible");
    cy.contains("td", `Grown ${surname}`)
      .find('[data-testid="minor-badge"]')
      .should("not.exist");

    cy.viewport(390, 844);
    cy.contains("a p", `Minor ${surname}`)
      .find('[data-testid="minor-badge"]')
      .should("be.visible");
    cy.contains("a p", `Grown ${surname}`)
      .find('[data-testid="minor-badge"]')
      .should("not.exist");
  });
});
