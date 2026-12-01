// =============================================================================
// E2E Tests — Section 8: Eligibility Rules
// =============================================================================
//
// Seed member statuses (verified from DB):
//   nuria@examplee6e3b1.com    — active, DOB 1983-12-02 (age ~42), 0 registrations
//   member@examplee6e3b1.com   — active, no DOB, 6 registrations
//   david@examplee6e3b1.com    — pending
//   montse@examplee6e3b1.com   — suspended
//   ferran@examplee6e3b1.com   — expired
//
// Seed activities with restrictions:
//   Kids Dance Party          — max_age: 12
//   Summer Soccer Camp        — min_age: 6, max_age: 17
//   Chess Club Tournament     — no age restriction, open registration
//   Spring Marathon 2026      — registration closed
//   New Year's Gala 2027      — registration not yet open
//   Yoga Workshop             — no restrictions, open registration

const API = Cypress.env("API_URL") || "http://localhost:8003/api/v1";

const PASSWORD = "TestMember1!";

/**
 * Navigate to an activity's registration page by extracting href
 * from the activity card and visiting /register directly.
 */
/**
 * The list by name, not the first page as it falls: it shows 20, newest first,
 * and the seeded Summer Soccer Camp is the 20th. Any activity another worker
 * publishes meanwhile pushed it to page 2, and the test passed only on retry.
 */
function openActivitiesFiltered(activityName: string) {
  cy.visit(`/en/activities?q=${encodeURIComponent(activityName)}`);
}

function visitRegisterPage(activityName: string) {
  openActivitiesFiltered(activityName);
  cy.contains("h3", activityName)
    .closest("a")
    .invoke("attr", "href")
    .then((href) => {
      // Take the path, not the whole href: a list card now carries the return
      // context as a query string (memship#471), so appending a segment to the
      // raw href puts `/register` after `?from=...` and requests a route that
      // does not exist.
      const path = String(href).split("?")[0];
      cy.visit(`${path}/register`);
      cy.url().should("include", "/register");
    });
}

/**
 * Navigate to an activity detail page from the list.
 */
function visitActivityDetail(activityName: string) {
  openActivitiesFiltered(activityName);
  cy.contains("h3", activityName).closest("a").click();
  cy.url().should("match", /\/activities\/\d+/);
}

describe("8. Eligibility Rules — Age Restrictions", () => {
  // Using nuria@examplee6e3b1.com — active, DOB 1983, age ~42, 0 registrations
  it("8.1 — adult rejected from kids-only activity (max_age=12)", () => {
    cy.login("nuria@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Kids Dance Party");

    cy.contains("You are not eligible").should("be.visible");
    cy.contains("The maximum age is 12").should("be.visible");
  });

  it("8.2 — adult rejected from youth activity (max_age=17)", () => {
    cy.login("nuria@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Summer Soccer Camp");

    cy.contains("You are not eligible").should("be.visible");
    cy.contains("The maximum age is 17").should("be.visible");
  });

  // Using member@examplee6e3b1.com — active, no DOB, has available activities
  it("8.3 — eligible member can access registration form", () => {
    cy.login("member@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Chess Club Tournament");

    cy.contains("You are eligible").should("be.visible");
    cy.contains("You are not eligible").should("not.exist");
  });

  // An unknown birth date used to skip the age gate entirely (#291).
  it("8.4 — member with no birth date is stopped by an age restriction", () => {
    cy.login("member@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Summer Soccer Camp");

    cy.contains("You are not eligible").should("be.visible");
    cy.contains("add your date of birth").should("be.visible");
  });
});

describe("8. Eligibility Rules — Member Status", () => {
  // A pending member no longer reaches the eligibility check at all: the
  // portal layout short-circuits to the approval screen before any page
  // renders, so the block happens earlier and harder than this section's
  // other cases. Asserted here to keep the pending status covered alongside
  // suspended and expired.
  it("8.7a — pending member is stopped by the approval gate", () => {
    cy.login("david@examplee6e3b1.com", PASSWORD);

    cy.contains("Awaiting approval").should("be.visible");
    cy.contains("david@examplee6e3b1.com").should("be.visible");

    // The portal itself is unreachable — no sidebar, no activities list.
    cy.visit("/en/activities");
    cy.contains("Awaiting approval").should("be.visible");
    cy.contains("h3", "Yoga Workshop").should("not.exist");
  });

  it("8.7b — suspended member is not eligible", () => {
    cy.login("montse@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Yoga Workshop");

    cy.contains("You are not eligible").should("be.visible");
    cy.contains("Your membership is not active").should("be.visible");
  });

  it("8.7c — expired member is not eligible", () => {
    cy.login("ferran@examplee6e3b1.com", PASSWORD);
    visitRegisterPage("Yoga Workshop");

    cy.contains("You are not eligible").should("be.visible");
    cy.contains("Your membership is not active").should("be.visible");
  });
});

describe("8. Eligibility Rules — Registration Window", () => {
  it("8.6a — closed registration shows Closed badge", () => {
    cy.login("nuria@examplee6e3b1.com", PASSWORD);
    visitActivityDetail("Spring Marathon 2026");

    cy.contains(/closed/i).should("be.visible");
  });

  it("8.6b — not-yet-open registration shows Not Yet Open badge", () => {
    cy.login("nuria@examplee6e3b1.com", PASSWORD);
    visitActivityDetail("New Year's Gala 2027");

    cy.contains(/not yet open/i).should("be.visible");
  });
});

describe("8. Eligibility Rules — Duplicate Registration", () => {
  it("8.5 — already registered member sees Registered status", () => {
    cy.login("member@examplee6e3b1.com", PASSWORD);

    cy.visit("/en/my-activities");
    cy.get("a[href*='/activities/']").should("have.length.greaterThan", 0);

    // The seat is chosen from the member's own registrations rather than by
    // scanning the rendered list, and that is the fix for a real failure.
    //
    // Picking "the first confirmed card on the page" assumed the seeded
    // confirmed seats were still on it. The pay-to-confirm specs register this
    // same shared member on activities they create, so under the right worker
    // scheduling the list is topped by their pending seats and the seeded
    // confirmed ones are pushed out of view — the spec then found no
    // confirmed card and failed all three attempts, while passing alone on a
    // fresh database. Same shape as the page-20 flake #461 fixed in 8.2.
    //
    // **Choosing a confirmed row is not enough on its own**, which cost a
    // second failure. Those same specs cancel the activity they built in their
    // `after` hook, and `cancelActivity` is a status change rather than a
    // delete, so the registration row survives as `confirmed` while the
    // activity behind it stops being something a member may open. The spec took
    // the first confirmed seat, got activity 467, and `GET /activities/467`
    // answered 404 for this member while the seeded 479 to 481 sat right behind
    // it in the same list.
    //
    // So the row has to be chosen by what it still points at, not only by its
    // own status. Probing the activity is what makes this correct under any
    // scheduling and whatever else the member has been registered to since.
    cy.request(`${API}/members/me/registrations?per_page=100`).then((r) => {
      const confirmed = (r.body.items as { status: string; activity_id: number }[])
        .filter((reg) => reg.status === "confirmed");
      expect(confirmed, "the seeded member holds a confirmed seat").to.not.be.empty;

      const visitFirstOpenable = (i: number) => {
        expect(
          i,
          "one of the confirmed seats points at an activity this member can open",
        ).to.be.lessThan(confirmed.length);
        const id = confirmed[i].activity_id;
        cy.request({
          url: `${API}/activities/${id}`,
          failOnStatusCode: false,
        }).then((activity) => {
          if (activity.status === 200) {
            cy.visit(`/en/activities/${id}`);
          } else {
            visitFirstOpenable(i + 1);
          }
        });
      };

      visitFirstOpenable(0);
    });

    cy.contains(/confirmed|waitlisted|registered/i).should("be.visible");
  });
});
