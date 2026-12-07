describe("Redsys — Happy Path @smoke", () => {
  const API_URL = Cypress.env("API_URL") || "http://localhost:8003/api/v1";
  // The seeded member these specs raise a receipt against, matched exactly
  // below rather than by position in a substring search (#520).
  const MEMBER_EMAIL = "member@examplee6e3b1.com";
  let emittedReceiptId: number;
  let redsysProviderId: number | null = null;

  before(() => {
    // Ensure a Redsys test provider exists and is active; create an emitted receipt.
    cy.apiLogin("super@examplee6e3b1.com", "TestSuper1!");

    cy.request({
      method: "GET",
      url: `${API_URL}/payment-providers/`,
    }).then((listResp) => {
      expect(listResp.status).to.eq(200);
      const existing = listResp.body.items.find(
        (p: { provider_type: string }) => p.provider_type === "redsys"
      );
      if (existing) {
        redsysProviderId = existing.id;
        // A fresh seed creates Redsys disabled with EMPTY config, so toggling
        // alone leaves /initiate unable to sign (HTTP 500). Write valid test
        // credentials and activate it in one update.
        cy.request({
          method: "PUT",
          url: `${API_URL}/payment-providers/${existing.id}`,
          body: {
            status: "test",
            config: {
              merchant_code: "100000001",
              terminal_id: "1",
              secret_key: "sq7HjrUOBfKmC576ILgskD5srU870gJ7",
              environment: "test",
              currency_code: "978",
              // Off on a real provider, because the bank enables Bizum per
              // terminal (#405). This suite asserts the Bizum path, so it opts
              // in; `hides the Bizum button when the switch is off` turns it
              // back off and restores it.
              enable_bizum: "true",
            },
          },
        }).then((putResp) => {
          expect(putResp.status).to.eq(200);
        });
      } else {
        cy.request({
          method: "POST",
          url: `${API_URL}/payment-providers/`,
          body: {
            provider_type: "redsys",
            display_name: "Redsys Test",
            status: "test",
            config: {
              merchant_code: "100000001",
              terminal_id: "1",
              secret_key: "sq7HjrUOBfKmC576ILgskD5srU870gJ7",
              environment: "test",
              currency_code: "978",
              // Off on a real provider, because the bank enables Bizum per
              // terminal (#405). This suite asserts the Bizum path, so it opts
              // in; `hides the Bizum button when the switch is off` turns it
              // back off and restores it.
              enable_bizum: "true",
            },
            is_default: false,
          },
        }).then((createProv) => {
          expect(createProv.status).to.eq(201);
          redsysProviderId = createProv.body.id;
        });
      }
    });

    cy.apiLogin("admin@examplee6e3b1.com", "TestAdmin1!");

    cy.request({
      method: "GET",
      url: `${API_URL}/members?search=${MEMBER_EMAIL}`,
    }).then((membersResp) => {
      expect(membersResp.status).to.eq(200);
      // Match the address, do not trust the position. `search` is a substring
      // match over names, email and member number (`list_members`), so any
      // account whose address merely *contains* this one comes back too, and
      // `items[0]` then picked whichever the ordering happened to put first.
      // That is how a seeded `card-member@` account silently handed these specs
      // the wrong member, and the failures read as payments defects rather than
      // as a lookup in a `before` hook resolving the wrong account (#520).
      const member = membersResp.body.items.find(
        (m) => m.person.email === MEMBER_EMAIL
      );
      // Named on purpose: a future miss should fail here, saying which account
      // is absent, instead of three specs failing about buttons.
      expect(member, `the seeded member test account ${MEMBER_EMAIL}`).to.exist;

      cy.request({
        method: "POST",
        url: `${API_URL}/receipts`,
        body: {
          party_id: member.party_id,
          description: "Redsys E2E test receipt",
          base_amount: 40.0,
          vat_rate: 21,
          origin: "manual",
          emission_date: new Date().toISOString().slice(0, 10),
        },
      }).then((createResp) => {
        expect(createResp.status).to.eq(201);
        const receiptId = createResp.body.id;

        cy.request({
          method: "POST",
          url: `${API_URL}/receipts/${receiptId}/emit`,
        }).then((emitResp) => {
          expect(emitResp.status).to.eq(200);
          expect(emitResp.body.status).to.eq("emitted");
          emittedReceiptId = receiptId;
        });
      });
    });
  });

  beforeEach(() => {
    cy.loginAsMember();
  });

  it("shows Redsys and Bizum buttons on an emitted receipt", () => {
    cy.visit("/en/my-receipts");
    cy.contains("h1", /my receipts/i).should("be.visible");
    cy.contains("Redsys E2E test receipt")
      .closest("tr")
      .within(() => {
        cy.get('button[aria-label="Card (Redsys)"]').should("be.visible");
        cy.get('button[aria-label="Pay with Bizum"]').should("be.visible");
      });
  });

  it("calls the initiate API and returns signed form params when Card is clicked", () => {
    cy.intercept("POST", "/api/receipts/*/redsys/initiate").as("initiate");

    cy.visit("/en/my-receipts");
    cy.contains("Redsys E2E test receipt")
      .closest("tr")
      .find('button[aria-label="Card (Redsys)"]')
      .click();

    cy.wait("@initiate").then((interception) => {
      expect(interception.response?.statusCode).to.eq(200);
      const body = interception.response?.body;
      expect(body.redirect_url).to.match(/\/sis\/realizarPago$/);
      expect(body.form_params).to.include.keys([
        "Ds_SignatureVersion",
        "Ds_MerchantParameters",
        "Ds_Signature",
      ]);
      expect(body.ds_order).to.have.length(12);
    });
  });

  it("Bizum button passes method=bizum and marks receipt payment_method", () => {
    cy.intercept("POST", "/api/receipts/*/redsys/initiate").as("initiateBizum");

    cy.visit("/en/my-receipts");
    cy.contains("Redsys E2E test receipt")
      .closest("tr")
      .find('button[aria-label="Pay with Bizum"]')
      .click();

    cy.wait("@initiateBizum").then((interception) => {
      expect(interception.response?.statusCode).to.eq(200);
      // Cypress already parses JSON request bodies into an object.
      expect(interception.request.body.method).to.eq("bizum");
    });

    // Receipt should now have payment_method='bizum' even before webhook
    cy.apiLogin("admin@examplee6e3b1.com", "TestAdmin1!");
    cy.request({
      method: "GET",
      url: `${API_URL}/receipts/${emittedReceiptId}`,
    }).then((resp) => {
      expect(resp.status).to.eq(200);
      expect(resp.body.payment_method).to.eq("bizum");
    });
  });

  it("return page shows paid state after backend marks the receipt paid", () => {
    // Simulate the async notification via admin pay endpoint.
    cy.apiLogin("admin@examplee6e3b1.com", "TestAdmin1!");
    cy.request({
      method: "POST",
      url: `${API_URL}/receipts/${emittedReceiptId}/pay`,
      body: {
        // The /pay schema accepts card|cash|bank_transfer|direct_debit|
        // stripe_checkout — "card" represents the completed Redsys card payment.
        payment_method: "card",
        payment_date: new Date().toISOString().split("T")[0],
      },
    }).then((payResp) => {
      expect(payResp.status).to.eq(200);
      expect(payResp.body.status).to.eq("paid");
    });

    cy.loginAsMember();
    cy.visit(
      `/en/payment/redsys/return?receipt_id=${emittedReceiptId}&outcome=ok`
    );
    cy.contains(/payment.*success|payment.*confirmed/i, { timeout: 10000 }).should(
      "be.visible"
    );
    cy.contains("button", /back to my receipts/i).should("be.visible");
  });

  it("my receipts shows paid status and hides Redsys buttons", () => {
    cy.visit("/en/my-receipts");
    cy.contains("Redsys E2E test receipt")
      .closest("tr")
      .within(() => {
        cy.contains(/paid/i).should("be.visible");
        cy.get('button[aria-label="Card (Redsys)"]').should("not.exist");
        cy.get('button[aria-label="Pay with Bizum"]').should("not.exist");
      });
  });
});


describe("Redsys — Visibility gate @smoke", () => {
  // Stubbed rather than written, the way dashboard/spaces-card.cy.ts covers its
  // off state. These tests used to disable the shared Redsys provider and flip
  // its Bizum switch for real, restoring inline afterwards — a window every
  // other worker could land in, a restore any failed assertion skipped, and
  // `payment_providers` survives `seed --test --reset-club-data`, so a skipped
  // restore poisoned the following runs too (#117). What is under test here is
  // the frontend's gate on what /active-methods answers; the backend's
  // derivation of that answer from the provider row is held by
  // test_pay_to_confirm_methods.py.
  const RECEIPT = {
    id: 999100,
    receipt_number: "REC-VIS-001",
    description: "Redsys visibility stub receipt",
    base_amount: 25.0,
    vat_rate: 21,
    vat_amount: 5.25,
    total_amount: 30.25,
    status: "emitted",
    origin: "manual",
    emission_date: "2026-04-15",
    due_date: null,
    payment_date: null,
    payment_method: null,
    return_date: null,
    return_reason: null,
    discount_amount: null,
    discount_type: null,
    is_batchable: false,
    transaction_id: null,
    billing_period_start: null,
    billing_period_end: null,
    notes: null,
    is_active: true,
    created_at: null,
    updated_at: null,
    party_id: 1,
    concept_id: null,
    registration_id: null,
    remittance_id: null,
    created_by: null,
  };

  function visitMyReceipts(activeMethods: object[]) {
    cy.intercept("GET", "/api/payment-providers/active-methods", activeMethods).as("methods");
    cy.intercept("GET", "/api/members/me/receipts*", {
      statusCode: 200,
      body: {
        items: [RECEIPT],
        meta: { page: 1, per_page: 20, total: 1, total_pages: 1 },
      },
    }).as("myReceipts");
    cy.loginAsMember();
    cy.visit("/en/my-receipts");
    cy.wait(["@methods", "@myReceipts"]);
  }

  it("hides Redsys buttons when no active Redsys provider is configured", () => {
    visitMyReceipts([]);
    cy.contains("tr", RECEIPT.receipt_number).within(() => {
      cy.get('button[aria-label="Card (Redsys)"]').should("not.exist");
      cy.get('button[aria-label="Pay with Bizum"]').should("not.exist");
    });
  });

  it("hides the Bizum button, but not Card, when the switch is off", () => {
    // The switch is what a club whose bank has not enabled Bizum needs (#405):
    // card payments keep working and the button that would fail is simply not
    // drawn. Asserting both halves is the point — hiding Bizum by turning
    // Redsys off would "pass" a Bizum-only assertion and break card payments.
    visitMyReceipts([{ provider_type: "redsys", status: "test", methods: ["card"] }]);
    cy.contains("tr", RECEIPT.receipt_number).within(() => {
      cy.get('button[aria-label="Card (Redsys)"]').should("exist");
      cy.get('button[aria-label="Pay with Bizum"]').should("not.exist");
    });
  });
});
