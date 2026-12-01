/// <reference types="cypress" />

// The account lock (#518), end to end through the Accounts tab.
//
// The product shipped with two switches for one concept. `users.is_locked` had
// a name, a reason column and three readers and nothing that could set it;
// `users.is_active` had an endpoint and no reason. The endpoint had **no test
// at all**, backend or here, and no guard either, so an ordinary admin could
// switch off the club's only super admin and the way back was a shell on the
// server. This spec is half of closing that; `test_roles_api.py` is the other.
//
// **It only ever touches `lock-target@`**, an account the seed creates for this
// spec and nothing else, exactly as `role-assignment@` exists for #185. A lock
// is per-user state rather than a global setting, so it needs no pinned worker,
// but locking a shared account would stop every other worker signing in as it.
// That is the #185 race in a form that fails harder.
//
// It reads `features.custom_roles` and never writes it, so it is a monotonic
// reader like `invitations.cy.ts`.
describe("Roles — the account lock", { tags: ["@roles"] }, () => {
  const target = "lock-target@examplee6e3b1.com";
  const password = "TestLockTarget1!";
  const reason = "Locked by account-lock.cy.ts";

  const openAccounts = () => {
    cy.visit("/en/settings");
    cy.contains('[role="tab"]', "Accounts").click();
  };

  const unlockIfLocked = () => {
    cy.get(`[data-testid="user-row-${target}"]`).then(($row) => {
      if ($row.find(`[data-testid="unlock-${target}"]`).length) {
        cy.get(`[data-testid="unlock-${target}"]`).click();
        cy.contains("Active").should("exist");
      }
    });
  };

  // Left unlocked whatever the test did, so a reused database does not hand the
  // next run a locked account (#117).
  afterEach(() => {
    cy.loginAsSuperAdmin();
    openAccounts();
    cy.get('[data-testid="user-search"]').type(target);
    unlockIfLocked();
  });

  it("locks an account with a reason, and the reason is shown to staff", () => {
    cy.loginAsSuperAdmin();
    openAccounts();
    cy.get('[data-testid="user-search"]').type(target);

    cy.get(`[data-testid="lock-${target}"]`).click();
    cy.get('[data-testid="lock-reason"]').type(reason);
    cy.get('[data-testid="lock-confirm"]').click();

    cy.get(`[data-testid="user-row-${target}"]`).within(() => {
      cy.contains("Locked").should("exist");
      cy.contains(reason).should("exist");
    });
  });

  it("refuses to lock without a reason", () => {
    cy.loginAsSuperAdmin();
    openAccounts();
    cy.get('[data-testid="user-search"]').type(target);

    cy.get(`[data-testid="lock-${target}"]`).click();
    // The confirm button is the guard: a lock with no recorded cause is the
    // state #518 is about, so the form cannot be submitted empty.
    cy.get('[data-testid="lock-confirm"]').should("be.disabled");
    cy.get('[data-testid="lock-reason"]').type("   ");
    cy.get('[data-testid="lock-confirm"]').should("be.disabled");
  });

  it("a locked account cannot sign in, and is not told why", () => {
    cy.loginAsSuperAdmin();
    openAccounts();
    cy.get('[data-testid="user-search"]').type(target);
    cy.get(`[data-testid="lock-${target}"]`).click();
    cy.get('[data-testid="lock-reason"]').type(reason);
    cy.get('[data-testid="lock-confirm"]').click();
    cy.contains("Locked").should("exist");

    cy.clearCookies();
    cy.visit("/en/login");
    cy.get('input[name="email"]').type(target);
    cy.get('input[name="password"]').type(password);
    cy.get('button[type="submit"]').click();

    // The generic message, identical to a wrong password. The lock and its
    // reason are staff-facing only: answering "account is locked" would tell
    // anyone who can post to this form that the address is registered, which
    // is what the constant-work decoy behind it exists to prevent (#102).
    cy.contains(/invalid email or password/i).should("exist");
    cy.contains(reason).should("not.exist");
    cy.contains(/locked/i).should("not.exist");
    cy.url().should("include", "/login");
  });

  it("unlocking lets the account back in", () => {
    cy.loginAsSuperAdmin();
    openAccounts();
    cy.get('[data-testid="user-search"]').type(target);
    cy.get(`[data-testid="lock-${target}"]`).click();
    cy.get('[data-testid="lock-reason"]').type(reason);
    cy.get('[data-testid="lock-confirm"]').click();
    cy.contains("Locked").should("exist");

    cy.get(`[data-testid="unlock-${target}"]`).click();
    cy.get(`[data-testid="user-row-${target}"]`).within(() => {
      cy.contains("Active").should("exist");
    });

    cy.clearCookies();
    cy.visit("/en/login");
    cy.get('input[name="email"]').type(target);
    cy.get('input[name="password"]').type(password);
    cy.get('button[type="submit"]').click();

    cy.url().should("not.include", "/login");
  });

  it("offers nobody a lock on their own account", () => {
    // Read-only, and as an ordinary admin rather than the super admin, so this
    // is the self rule and not the super-admin one: `admin@` holds
    // `users.write`, is not a super admin, and still gets no control on its own
    // row. The API refuses it too; a button that always answers 403 is the
    // complaint this whole change is about.
    cy.login("admin@examplee6e3b1.com", "TestAdmin1!");
    openAccounts();
    cy.get('[data-testid="user-search"]').type("admin@examplee6e3b1.com");

    cy.get('[data-testid="user-row-admin@examplee6e3b1.com"]').should("exist");
    cy.get('[data-testid="lock-admin@examplee6e3b1.com"]').should("not.exist");
    cy.get('[data-testid="unlock-admin@examplee6e3b1.com"]').should("not.exist");
  });

  it("a super admin's lock is not offered to an ordinary admin", () => {
    // Not a disabled button: there is no caller the API accepts for that
    // target. It is set from the host, with `python -m app.cli.lock_account`,
    // so authority over the account that owns the instance is shell access to
    // the machine running it.
    //
    // Signed in as `admin@`, deliberately. As the super admin this row is the
    // caller's own, so the self rule above matches first and no control and no
    // explanation render at all. The rule under test here is the other one, and
    // the ordinary admin holding `users.write` is who it exists to stop.
    cy.login("admin@examplee6e3b1.com", "TestAdmin1!");
    openAccounts();
    cy.get('[data-testid="user-search"]').type("super@examplee6e3b1.com");

    cy.get('[data-testid="user-row-super@examplee6e3b1.com"]').should("exist");
    cy.contains("Locked only from the server").should("exist");
    cy.get('[data-testid="lock-super@examplee6e3b1.com"]').should("not.exist");
    cy.get('[data-testid="unlock-super@examplee6e3b1.com"]').should("not.exist");
  });
});
