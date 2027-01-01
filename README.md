🌐 **English** | [Español](README.es.md) | [Català](README.ca.md)

# Memship

> **Memship is ready to deploy in production.** It runs in production on the maintainer's own instance, installs and upgrades through scripts that check before they act, and its payment paths (SEPA direct debit, and cards through Stripe and Redsys) have each been driven through a real payment by hand. Development is active and [issues and feature requests](https://github.com/marcandreuf/memship/issues/new/choose) are welcome; the first entities to deploy it get support directly from the maintainer.

**Membership management for everyone.**

Memship is a self-hosted membership management system, open source under the [GNU AGPL v3](LICENSE), designed for professional associations, sports clubs, cultural organizations, and any member-based entity. Deploy it on your own infrastructure, own your data, and manage your community with modern tooling.

---

## What we're building

Most membership tools are either expensive SaaS platforms or outdated legacy software. Memship aims to change that, a modern, full-featured solution that you control. No vendor lock-in, no per-member pricing, no data leaving your servers.

- **Self-hosted**, runs on any server with Docker
- **Single-tenant**, one database per organization, complete data isolation
- **Multi-language**, Spanish, Catalan, and English from day one. Extensible to any language via community contributions
- **GDPR-ready**, built-in legal terms templates and consent management

## Quick Start (Docker)

> **For trying memship out, not for running it.** This is the fastest path to a
> working instance on your own machine: published images, throwaway volumes, and
> a fixed database password. To run memship for a real organization, follow
> [Installation](docs/en/getting-started/installation.md) instead, same product,
> set up so it can be backed up, upgraded and kept.

Try memship with a single command, no cloning required:

```bash
mkdir -p "$HOME/memship-quickstart" && cd "$HOME/memship-quickstart"
curl -fsSL https://raw.githubusercontent.com/marcandreuf/memship/main/docker-compose.quickstart.yml -o docker-compose.yml
docker compose pull        # fetch the latest published images
PORT=8324 docker compose up -d
```

On an Apple Silicon Mac, run `export DOCKER_DEFAULT_PLATFORM=linux/amd64` first, because
memship's images are published for x86 only ([#599](https://github.com/marcandreuf/memship/issues/599)). On Windows, run
these in a WSL2 shell. The [quick start](docs/en/getting-started/quickstart.md) covers both.

Then run the setup, which walks you through three questions:

```bash
docker compose exec -it demo-memship-api python -m app.cli.seed
```

1. **Super admin**, you choose the address and password. Nothing is preset.
2. **Club data**, offered only if there is any, so it is a no-op on a fresh install.
3. **Club setup**, enter your organization's real details, or generate a demo club.

Choose the demo club to look around: it creates a full year of realistic sample
data, ~60 members across all statuses, activities, receipts in every state
spread across the months, SEPA mandates and dashboard reminders. It also
generates logins for a club admin and two members and **prints those passwords
once**, so keep the output. Safe to re-run (idempotent).

Open http://localhost:8324 and log in as your super admin. Change `PORT=8324` to
any port you prefer (default is 80).

Once you are done evaluating, re-run the same command and answer *yes* to the
club-data question: it clears the demo club while keeping your super admin and
any payment providers you configured. See
[First-time setup](docs/en/getting-started/first-setup.md).

## Releases

Memship follows [semantic versioning](https://semver.org/), and **version numbers are assigned at release time, never reserved in advance.** A few lines per version below, three at most; the full notes for each are on the [releases page](https://github.com/marcandreuf/memship/releases). What is coming next is under [Roadmap](#roadmap), and [Choosing a version](CONTRIBUTING.md#choosing-a-version) covers how a number is picked.

| Version | Milestone | Status |
|---------|-----------|--------|
| v0.1.0 | Member Management MVP: auth, RBAC, member CRUD, membership types, i18n, Docker, CI | Done |
| v0.1.1 | Email sending (SMTP): welcome emails, password reset emails | Done |
| v0.1.2 | Groups, guardian/minor support, restricted role (schema) | Done |
| v0.1.3 | Caddy reverse proxy, backup/restore scripts, self-hosted polish | Done |
| v0.1.4 | Organization settings management (API + frontend) | Done |
| v0.1.5 | Activity CRUD: models, modalities, pricing, admin frontend | Done |
| v0.1.6 | Strong entity pattern: unified list/detail/tabs across all entities | Done |
| v0.2.0 | Activity Management: registration, eligibility, waitlist, discounts, consents, attachments | Done |
| v0.2.1 | UX refactor: Shadcn sidebar, dark mode, brand colors, compact tables, quick start | Done |
| v0.2.2 | E2E test foundation (Cypress): auth, members, activities, registrations | Done |
| v0.2.3 | Error handling & validation hardening: toast notifications, global error handler, backend schema validation, StrEnum, 76 validation tests, 16 E2E tests | Done |
| v0.2.4 | Bug fixes: dark mode sidebar, form error display, route guards, member list cancelled visibility, member delete removed | Done |
| v0.2.5 | Activity UX: member activity card redesign, cover image upload, registration status badges, activity list thumbnails, My Activities grid, Docker storage volume | Done |
| v0.2.6 | Bug fixes & testing: Shadcn confirm dialogs (replaced 13 browser alerts), seed discount code fix, self-cancellation deadline check, re-registration after cancel, 21 new API tests, 9 new E2E eligibility tests | Done |
| v0.2.7 | Activity polish: loading skeletons, nuqs URL state | Done |
| v0.2.9 | Payment prerequisites: org address & banking, logo upload, contact info tab, member IBAN, Celery/Redis, email notifications (Jinja2 + SMTP/Resend) | Done |
| v0.3.0 | Basic Payments & Invoicing: receipts, PDF generation, VAT, fee generation, member payment history | Done |
| v0.3.1 | Bug fixes: failing tests and translated readme files | Done |
| v0.3.2 | Bug fixes: frontend build pipeline fix | Done |
| v0.3.3 | CI improvements: faster test execution | Done |
| v0.3.4 | Bug fixes: warning cleanup and integration test optimizations | Done |
| v0.3.5 | Bug fixes: failing integration tests | Done |
| v0.3.6 | CI optimization: setup-uv v7, cached password hashing, pytest-xdist parallel workers, automated version hooks | Done |
| v0.4.0 | SEPA Direct Debit: mandate management, remittance batches, pain.008 XML, member payment method | Done |
| v0.4.1 | Payment provider settings: super admin configurable payment gateway management | Done |
| v0.4.2 | Webhook infrastructure + Stripe Checkout: provider webhooks, real-time payment status, member "Pay Now" flow | Done |
| v0.4.3 | Redsys integration: Spanish bank gateway with 3D Secure + Bizum | Done |
| v0.4.4 | Recurring billing: scheduled fee generation | Done |
| v0.4.5 | Payment reminders: overdue email notifications | Done |
| v0.5.0 | Simple Communications: admin announcements to all/group/membership type | Done |
| v0.5.1 | Communications sent view: recipient tracking + in-app "Seen" | Done |
| v0.7.0 | Digital Member Card + QR Check-in: PDF card, auto member numbers | Done |
| v0.7.1 | Member card polish: admin card view on member page, member profile photo upload, profile page redesign | Done |
| v1.0.0 | Stabilization & Release: CSV exports, finance dashboard, notes & reminders, annual summary, demo seed, docs polish | Done |
| v1.0.1 | Patch: fix Celery scheduled billing/reminder task registration; CI guard against image tag overwrite | Done |
| v1.1.0 | Custom profile fields: org-configurable member data (text, number, date, select, …) with per-field validation and per-field visibility/editability | Done |
| v1.1.1 | Patch: settings navigation reorganised: payment and member settings grouped under Payments and Members tabs | Done |
| v1.2.2 | SSO and mailing configuration: public registration with email verification and an admin approval flow, Google / Apple sign-in, and Resend / Google SMTP setup from an Integrations tab | Done |
| v1.3.0 | Simple Bookings: member reservations of shared spaces on a week calendar, with per-slot capacity and a FIFO waitlist | Done |
| v1.4.0 | Flexible roles & permissions: multi-role assignment and granular per-permission checks in place of the four fixed roles. Also repairs deployment stacks that ran no Celery worker and mounted no volume on the API service | Done |
| v2.0.0 | Self-hosting overhaul: host-visible bind mounts under one `MEMSHIP_DATA_ROOT`, backend containers running as the operator's uid, and a one-command `install.sh`. **Security:** PostgreSQL and the API are no longer published to the internet. **Breaking:** `uv run` no longer works in the containers, and existing installs need a one-off `chown` | Done |
| v2.1.0 | Setup without published credentials: the same interactive setup on every environment, with no accounts whose passwords ship in this repository, plus unattended flags for scripted installs | Done |
| v2.2.0 | Super admin recovery from the host: a super admin's password is reset with `python -m app.cli.seed` on the server rather than by email. **Security:** mailbox access was equivalent to owning the instance | Done |
| v2.3.0 | Uploaded files behind authentication, and sign-in that cannot be guessed at forever: the storage directory was served by a static-file mount, reset tokens came back in API responses, and the published placeholder signing key was the Compose default. **Breaking:** installs on that key get a fresh one, signing everyone out | Done |
| v2.3.1 | Money paths that were wrong quietly: a SEPA file no longer drops receipts whose mandate was cancelled, a payment webhook no longer records a mismatched amount as paid in full, and an activity can no longer be over-booked by two people registering at once. | Done |
| v2.4.0 | Sign-in requires a confirmed email address, and invoice numbers are sequential and unbroken. **Breaking:** an account that never confirmed its address can no longer sign in. **Migration:** receipt numbering moves to a counter per year, seeded from the numbers already issued. | Done |
| v2.5.0 | Every outbound email in one branded layout: the organisation's name, logo and colour come from the settings row, every message carries a plain-text alternative alongside the HTML, and receipt delivery and the recurring-billing summary become templates rather than inline markup. | Done |
| v2.6.0 | A super admin chooses which emails the system sends: a Settings screen with a switch per template, and all 17 senders routed through one gate. **Breaking:** optional email defaults to off, so an existing installation goes quiet on upgrade until a super admin enables what it wants. | Done |
| v2.7.0 | Sessions that slide rather than expiring mid-task: an active session renews itself halfway through its window, and says so and returns you to sign-in when it does run out. **Self-hosting:** a release deploys to a VPS holding no git and no source checkout, from a release tarball rather than a clone. | Done |
| v2.7.1 | A first install now leaves a `POST-INSTALL.md` on the server listing what the installer cannot do for you: copy `.env` off the host, create the organization and super admin, schedule backups, configure email, with every path filled in. The v2.7.0 warning was correct and unread. | Done |
| v2.8.0 | Membership a member buys, and can lose: a plan is bought from the member's own portal at a prorated, tax-inclusive price, granted when the money arrives by any route, and given up 21 days after an unpaid fee falls due, with the tier that was lost recorded so paying restores it. | Done |
| v2.9.0 | The screen a member buys their plan on: v2.8.0 could take the money but left no way to ask for it. A **My plan** page lists the plan held and those available, and shows the prorated first charge before anything is confirmed. Buying raises a receipt; the plan activates when it is paid. | Done |
| v2.9.1 | A first install that can follow its own instructions: every fix here was found running the guide end to end on a fresh server. `vps-bootstrap.sh` aborted part-way on Ubuntu's boot-time apt lock, leaving a host with no firewall and no fail2ban after output that read like success. | Done |
| v2.10.0 | Thirteen fixes to the paths that handle money, personal data and load: no new screens. Reset tokens are stored as digests, the full IBAN stops being returned beside its masked form, and CSV exports neutralise formula-leading cells. **Breaking:** outstanding reset and verification links stop working on upgrade. | Done |
| v2.11.0 | Staff are not members of the club: a super admin or club admin now administers the instance without belonging to it, instead of carrying a member number and a place in every member count, export and billing run. **Migration, not reversible:** staff accounts lose their member record. | Done |
| v2.12.0 | Sign-in, mail, payments and the upgrade itself: the paths a club trips over in its first weeks on a fresh install. Addresses are stored and compared lower-cased, and `upgrade.sh` asks the new API about the data before replacing the stack. **Migration:** existing addresses are lower-cased. | Done |
| v2.13.0 | The audit release: seventeen defects found by reading the code against its own documentation, none of them a feature. Resetting a password now ends every session it opened, the login throttles key on the caller rather than locking every member out, and billing stamps its dates in the club's timezone. | Done |
| v2.14.0 | The bug-bash release: sixteen reported defects and a build that could ship an image unable to start, no new features. Builds install `uv.lock` with `--locked` and every RC image is booted before it is pushed; activity prices stop returning VAT zeroed; and age limits and booking windows bind at last. | Done |
| v2.15.0 | Reachability and the upgrade path: three shipped features that could not be used, and the guards that would have caught them. | Done |
| v2.16.0 | The money-path release: the SEPA collection flow a club runs every month, found by working through it by hand rather than by reading it. | Done |
| v2.17.0 | The review release: eleven defects found by reading the tree and working the screens, none of them reported by anybody, and the build pipeline that was quietly shipping mismatched images. | Done |
| v2.18.0 | The SEPA validation release: sixteen defects found by driving the collection flow on a deployed instance. A return against a paid receipt no longer reads as handled, and a generated bank file is never overwritten. **Breaking:** `import-returns` reports named buckets. **Migration:** duplicate active mandates are cancelled, newest kept. | Done |
| v2.19.0 | The payment-provider release: Bizum can be offered separately from card, a stored secret can no longer be erased by a blank save, and a sent SEPA batch names the receipt the bank returned rather than only counting it. **Breaking:** Bizum defaults to off. **Migration:** `remittance_receipts` records what each batch carried. | Done |
| v3.0.1 | The party identity release: every identity in the system is now a **party**, so a receipt, a mandate, an address or a contact can belong to somebody who is not a member. Adds **Entidades** for companies and donors with no membership, so a donation is recorded without inventing a socio. Also: any **SMTP server** is configurable from Settings, with a Gmail preset and a test send required before a provider can be activated, and the documentation moves to one directory per language. **Breaking:** the API's identity fields are `party_id` rather than `member_id`; the organisation's own name, tax id, logo and bank details move onto its party row; a new `entities.*` permission pair is granted by migration. **Migration:** persons, users, members, receipts, mandates, registrations, addresses and contacts all repoint to a party; bank details become `bank_accounts`; the organisation's phone and website become contact rows; duplicate primary contacts are demoted, keeping the first per channel. The whole chain is reversible, and the pre-upgrade checks run whatever version the database is on. | Done |
| v3.0.2 | Navigation keeps its place: the open tab is in the URL, the breadcrumb returns to the record you came through, and a filtered, paged list comes back filtered. Also: the receipt API returns the Redsys order and authorisation code, a quick-start instance reports a version rather than a build sha, and the pre-upgrade gate names the check that could not run. **No migration**, and no breaking change. | Done |
| v3.1.0 | The AGPL release: Memship is now free software under the GNU AGPL v3, with the licence and a link to the source in the footer of every screen. Also: an activity price can apply to only some membership types, the member card is issued per membership type rather than once for the whole instance, an administrator can see the payment notifications a gateway sent that were refused and can record a gateway payment by hand with its reference, the receipt email says how to pay it, and a donation has its own origin so the dunning run never chases one. Auth throttles now count in Redis, so two API processes share one limit instead of allowing twice it. **Breaking:** the member card is off on every membership type after the upgrade, existing ones included, and is switched on per type in Settings; an unrecognised key in `features` is now refused rather than stored and ignored. **Migration:** `activity_prices.membership_type_ids` and `membership_types.issues_card` are added, and `donation` joins the receipt-origin and concept-type checks. | Done |
| v3.2.0 | The self-hosting release: Memship can run behind a reverse proxy you already operate instead of the bundled Caddy, and a scheduled job pushes the dump, `.env` and uploads off the server to SSH or S3 so a lost host is not lost data. Restoring is fixed in three ways that each left an instance down: the database password is set from `.env`, so a restore onto a new server can log in; every service that uses the database is stopped first, so the drop is not refused; and "complete" now waits for the API to answer. The whole documentation set is translated, 33 pages each in Spanish, Catalan and English, with a CI check that fails when one language drifts. Also: an emptied number field means absent rather than zero, a retried announcement resumes instead of emailing everyone again, the Stripe webhook URL is shown on the payment provider form, and an explicit null is refused where the API cannot return one. **Breaking:** the invoice prefix is restricted to letters and digits; an existing prefix keeps numbering until the next save of the payments form, which then asks for a valid one. The Celery worker now runs two processes rather than one per CPU, configurable with `CELERY_CONCURRENCY`. **No migration.** | Done |
| v3.3.0 | The mail delivery release: SendPulse joins Resend and SMTP as a mail provider, sending over its HTTP API so an instance whose host blocks outgoing SMTP can still deliver, and SMTP itself now offers implicit TLS on port 465 beside STARTTLS, chosen from one encryption selector rather than a switch that could not say which was meant. Also: a member can donate from their own portal, off by default behind `member_donations_enabled` and bounded by a configurable minimum and maximum; a receipt names its recipient rather than assuming a member; the issue templates are rewritten; and the payment and integration guides now say which collection is automatic and what needs a custom extension. **Migration:** `receipts.donation_self_service` and `organization_settings.donation_message` are added, both nullable, so every existing receipt reads NULL and the abandonment sweep matches nothing already recorded. **No breaking change.** | Done |
| v3.3.1 | The first-hour release: three defects that all met a new install before it had done anything. A scheduled billing run now **emails the receipts it issues**, so a member hears about a receipt when it is raised instead of when it is overdue. **SendPulse can be configured at all**: the mail settings screen accepted an API key and never sent it to the server, and when another provider was edited in the same save it reported success and discarded the key. Saving any settings screen **before the organization has been set up** now answers 404 with `organization_not_configured` rather than 500 with an empty body, which is reachable on a fresh install because the setup command asks for the super admin and the club as separate answers. Also: the production compose file refuses to start when `PORT` is set and names `docker-compose.quickstart.yml` instead, because the quick start's own command, run inside a clone, silently started the production stack on port 80; and the quick start's documented ports move from 8081 and 8025 to 8324 and 8325, which are less likely to be in use. **No migration**, and no breaking change, though a host that exports a bare `PORT` for an unrelated reason is now refused rather than served somewhere it was not asked for. | Done |
| v3.4.0 | The pay-to-confirm release: a place in a paid activity is now **held, not given**. Registering reserves the place and leaves the registration **pending payment**, and paying the receipt from the member's own portal confirms it, through the one path every payment already takes. Each activity chooses which methods it accepts, card, Bizum, transfer or cash, and the member is offered only those. The organiser sees who has paid, can record a transfer or a cash payment as received, can confirm a place without charging for it, and can cancel a pending one to free the seat. Optional **automatic cancellation** releases a place left unpaid past its deadline, warns the member first, and is refused outright while the emails that carry that warning are switched off. A promoted waitlist entry also lands pending, and a payment arriving after its place was released recovers the place when there is room and tells both sides when there is not, recording the amount as owed back. **Existing activities are untouched**: they are marked legacy and keep confirming on registration. Also: an activity can be **VAT-exempt**, and amounts in emails are written the way the recipient reads them, `36,30 €` rather than `36.30 EUR`. **Breaking:** an activity's tax rate of 0 used to mean "use the club's rate" and now means exempt, with an empty rate inheriting instead; and the `admin` role gains `settings.communications.write`, so choosing which emails the club sends is no longer super-admin only. **Migration:** six revisions add the payment flow, the pending place and its deadline sweep, late payment and refund status, and every existing tax rate of 0 becomes empty, so each activity keeps billing exactly the rate it billed before. | Done |
| v3.5.0 | The paid-spaces release: a booking of a paid space is now **held until it is paid**, as a place in a paid activity already is. Each space chooses which methods it accepts, a pending booking always carries a deadline before its slot starts, optional automatic cancellation releases it unpaid after warning the member, and a freed place goes to the waiting list as a pending booking when there is time to pay for it, or is offered to every waitlister when there is not. A waitlister promoted to a place they must pay for, in a space or an activity, is now always told, by a mail the club cannot switch off while it matters. Also: dialogs taller than the screen scroll on mobile. **Existing spaces are untouched**: they are marked legacy and keep booking at once, and can be switched to pay-to-confirm, never back; new spaces start pay-to-confirm. **Migration:** one revision adds the space's payment flow, methods and auto-cancel override, and the booking's pending status, deadline, late-payment and refund columns. | Done |
| v3.6.0 | The accounts release: an administrator can now **invite the next account from Settings**, with an email address and a role, nothing else. Whoever accepts chooses their own name and password, so no credential is ever generated, sent or seen, and a second super admin can be added the same way, so a club that loses its only one no longer needs shell access to the server. Deactivating an account is now a single **lock**, taken with a reason only administrators see; the person locked out keeps getting the ordinary "Invalid email or password", and a super admin can be locked only from the host itself. A member can **fix the address the club writes to** from their own profile, because the contact address and the sign-in address are now two addresses doing two jobs; an abandoned sign-up nobody ever confirmed no longer reserves its address, a sign-in verified by an identity provider replaces such an account instead of inheriting its password, and approving a registration now requires a verified address. Paid activity seats and space bookings can carry a **cancellation policy**, shown to the member before they register and in the pending-payment email. The `custom_roles` feature flag is **retired**: the Roles and Accounts screens are always on, like members and receipts, and an install that had the flag off will find the Accounts tab back after upgrading. Also: the member's Register button sits in the activity header, the price an activity marks as default comes preselected, signing in returns to the page a link asked for, and the hottest read paths gained the indexes the reports and billing runs were missing. **Migration:** seven revisions add the invitations table, the mail-address split, the single lock column, the cancellation policy, one default price per activity and the new indexes, and scrub the retired flag from stored settings. | Done |
| v3.7.0 | The delegation release: an administrator now assigns and invites only inside what they hold, and **an administrator no longer creates other administrators**. Six permission keys are non-delegable, the seeded `admin` role among the roles that carry one, so those are assigned and invited by a super admin alone. A role edit is also refused when the target holds something the caller could not grant back, which closes a path where a `[member]` payload demoted another administrator through the API while the interface merely hid the button. Every refusal now travels as a code the interface translates rather than as an English sentence the server wrote, and the approval queue says in advance what approval would refuse: a member whose address is unconfirmed is marked, Approve is disabled with the reason instead of vanishing, and an administrator can reissue the confirmation mail from the member's own page. An upgrade from 3.5.0 or earlier now refuses on an account that is switched on and locked at once rather than resolving the contradiction silently. **Breaking:** an administrator can no longer assign or invite a role carrying `settings.read`, `settings.write`, `settings.custom_fields.write`, `users.read`, `users.write` or `roles.read`; every write endpoint now refuses an unknown field with 422 instead of answering 200 and ignoring it; and a non-boolean in a gate or policy feature flag is refused when settings are saved. **No migration.** | Done |
| v3.8.0 | The guardian release: a minor member can be given a legal guardian, who is copied on the mail about them and receives it when the minor has no address of their own. Minors are labelled, and stop being treated as minors at 18. Also: an administrator can invite a member who has no account, an invitation now attaches to the member the club already has instead of creating a second one, and `upgrade.sh` checks that the deployment directory belongs to the account running it and that `scripts/` matches the release. **For upgraders:** refresh `scripts/` along with the Compose file, and run the upgrade as the account that owns the deployment, not as root. **No migration.** | Done |
| v3.8.1 | Data a club holds stops being lost — a member's phone is no longer discarded on a new installation, a secondary email no longer erases the address the club already holds, custom profile fields moved to where members look for them, and the sign-in pages fall back to the club's own language instead of a fixed one. **Migration:** the contact types an installation is missing are created, so a saved phone number is kept. | Done |
| v3.8.2 | A visitor whose browser asks for a language memship does not support can reach the site again. On an instance behind a reverse proxy, which is every real deployment, the fallback added in 3.8.1 redirected to the frontend container's own internal address, so such a visitor reached nothing at all. The redirect is now relative. A browser asking for a supported language was never affected. **No migration.** | Done |

## Roadmap

Priority-ordered, not yet versioned. Each becomes a versioned release when it ships, and the release claims the next semver number in order. Each item has an issue carrying its summary and current thinking, see the [`roadmap` issues](https://github.com/marcandreuf/memship/labels/roadmap).

- **Data backups**, download a full backup from the admin area, covering the database and the uploaded files, with a documented and tested restore
- **Convocations**, formal General Assembly calls with token-based member RSVP
- **Document library**, statutes, minutes, forms with per-group visibility
- **Events calendar + RSVP**, calendar view and participation tracking
- **Integrations**, connect memship to the tools a club already runs on, instead of asking it to move. Instant messaging first (WhatsApp, Telegram, Signal, Instagram), since that is where most clubs actually communicate; then calendar subscriptions, accounting and e-invoicing exports, sports-federation licence submissions, and outbound webhooks as the generic escape hatch. Each connector has its own cost and constraints and ships on its own

Complex variations are built on demand, when a real deployment needs them: GoCardless e-mandates, PayPal, Stripe Invoice flow, bulk receipt actions, custom report builder, surveys, family group billing, paid & recurring bookings, equipment rental, convocation voting & document attachments, and similar deeper cuts of the features above.

**Deferred, extensions as a modules/plugins system.** Optional add-ons such as photo albums, a forum, a guestbook, a weblinks directory, inventory/lending and portal widgets need a module system designed into the architecture rather than added on top of it. This waits for a future revision of that architecture instead of shipping as a feature.

---

## Features

**Member Management** (available now)
- Full member lifecycle: registration, onboarding, status changes, cancellation
- Membership types with groups, pricing, and age restrictions
- Guardian/minor support
- Role-based access: super admin, org admin, member
- Invitations by email address and role, with a copyable link where no email is configured; the invitee sets their own name and password
- Organization settings with branding (color, logo upload), address, banking (IBAN/BIC), invoice series
- Member contact info management (phone, email, with contact types)
- Member bank details (IBAN/BIC) for SEPA direct debit
- Multi-language interface (ES, CA, EN) with locale selector in profile
- Admin dashboard with status charts (recharts)
- Unified entity pattern: list → detail → tabs for all entities
- Email notifications (registration confirmation, cancellation, waitlist promotion) via Celery/Redis
- Dual email transport: SMTP (self-hosted) or Resend API (managed)
- Jinja2 email templates with locale support (ES/CA/EN)

**Activities & Events** (available now)
- Activity creation with lifecycle management (draft → published → archived)
- Cover image upload per activity (admin upload, member-visible thumbnails)
- Modalities (variants with independent capacity, pricing, and deadlines)
- Pricing tiers with time-based validity (early bird pricing)
- Online registration with eligibility checks (membership type, age, status)
- Capacity management with automatic waiting list and promotion
- Self-cancellation with configurable deadlines
- Discount codes (percentage/fixed, max uses, validity dates)
- Per-activity legal consents (mandatory/optional)
- Per-activity required attachments with file upload
- Member portal: activity browsing with thumbnails, registration status badges, "My Activities" grid
- Admin portal: registration management with status changes

**Payments & Invoicing** (available now)
- Receipt management with 7-status lifecycle (new → emitted → paid / returned / cancelled / overdue)
- PDF receipt generation (WeasyPrint) with org header, member details, VAT breakdown, 3 locales (ES/CA/EN)
- Bulk membership fee generation from membership types
- Auto-receipt on activity registration (emitted on confirmation, cancelled on cancellation)
- Manual receipt creation from member detail page
- VAT/IVA calculation with configurable default rate per organization
- Invoice numbering with configurable prefix and optional annual reset (e.g., FAC-2026-0001)
- European currency formatting (1.234,56 €) based on org locale
- Member self-service: "My Receipts" page with PDF download
- Admin dashboard: receipt status chart + pending/paid/overdue amount cards
- Receipt email notification with PDF attachment (via Celery + Resend or SMTP)
- Settings → Payments tab for invoicing and banking configuration

**SEPA Direct Debit** (available, v0.4.0)
- SEPA mandate management (create, PDF, upload signed, cancel)
- Remittance batch processing with SEPA XML (pain.008.001.02)
- Bank return file import and receipt status tracking
- Member self-service payment method page

**Payment Providers** (in progress, v0.4.x)
- Configurable payment gateway management (super admin settings)
- Stripe Checkout, member self-service "Pay Now" for pending receipts
- Redsys SIS (TPV Virtual), Spanish bank gateway with hosted 3D Secure V2 and Bizum (v0.4.3)
- Webhook infrastructure for real-time payment status updates (POST /webhooks/{provider})
- Extensible adapter pattern for regional providers (GoCardless, MercadoPago, Razorpay, etc.)

**Bookings & Spaces** (available now)
- Bookable spaces with daily opening hours and admin-defined dated slots
- Repeat rules that materialize a dated series (selected weekdays, every N weeks), plus whole-day slots
- Per-slot capacity with a FIFO waitlist and automatic promotion on cancellation
- Member week calendar with live occupancy, self-cancellation up to a configurable deadline
- Confirmation, waitlist, promotion and admin-cancellation emails

**Communications** (planned)
- Email campaigns with templates and audience targeting
- Direct messaging between admins and members
- Multi-language email templates

**Reports & Dashboards** (planned)
- Membership statistics and trends
- Financial summaries
- Data exports (CSV, PDF)

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.12+ / FastAPI / SQLAlchemy / Alembic |
| Frontend | Next.js / React / Tailwind CSS / Shadcn/ui |
| Database | PostgreSQL 15 |
| Background jobs | Celery worker + beat, Redis as the broker |
| Reverse proxy | Caddy, obtains and renews TLS certificates itself |
| Containers | Docker + Docker Compose |
| CI | GitHub Actions |
| Registry | GitHub Container Registry (ghcr.io) |

## Development

Backend in Docker, frontend locally with pnpm hot reload, driven by `scripts/dev.sh`:

```bash
./scripts/dev.sh start all      # backend (Docker) + frontend (local)
./scripts/dev.sh status
./scripts/dev.sh test           # backend suite
```

Full setup, every command, service URLs, seeding and the test suites are in
**[Local development environment](docs/en/development/local-environment.md)**.

See [CONTRIBUTING](CONTRIBUTING.md) for branching, versioning and how a release is cut.

## Installation (Docker)

Production self-hosting lives in the docs, so there is one copy of it to keep correct:

- **[What you need to run Memship](docs/en/getting-started/what-you-need.md)**, a 2 vCPU / 4 GB /
  40 GB server, a domain and a way to send email, at about 8–12 € a month. Read this before
  deciding; the figures are measured, not estimated
- **[Installation](docs/en/getting-started/installation.md)**, `vps-bootstrap.sh` on a bare server,
  then `install.sh`, which generates real secrets, pins a version and puts your data under one
  backed-up directory
- **[First-time setup](docs/en/getting-started/first-setup.md)**, create the super admin and the
  organization
- **[Configuration reference](docs/en/self-hosting/configuration.md)**, every environment variable
- **[Backups & restore](docs/en/self-hosting/backups-and-restore.md)**, set this up before going live
- **[Upgrading](docs/en/self-hosting/upgrading.md)**, moving to a new release
- **[Troubleshooting](docs/en/self-hosting/troubleshooting.md)**, when something will not start

The [Quick Start](#quick-start-docker) above is for evaluation only: published images, throwaway
volumes and a fixed database password.


## Contributing

Code contributions are welcome. The foundation (infrastructure, CI/CD and the core architecture) is in place, and [CONTRIBUTING](CONTRIBUTING.md) covers the branching model, the commit and pull-request conventions, versioning and how a release is cut. The short version: take a short-lived `feature/*` branch off `main`, and open a pull request back into it. To get set up, start with [Local development environment](docs/en/development/local-environment.md).

Not writing code? [Open an issue](https://github.com/marcandreuf/memship/issues/new/choose), bug reports, feature requests and an account of how you would use Memship are all welcome, and the picker has a template for each of the first two. Questions and conversations about where the project is going belong in [Discussions](https://github.com/marcandreuf/memship/discussions) instead.

Security vulnerabilities go through a private channel rather than a public issue, see [SECURITY](SECURITY.md). Everyone taking part is covered by the [Code of Conduct](CODE_OF_CONDUCT.md).

[Accessibility](ACCESSIBILITY.md) covers what the project aims for, what contributors are expected to check, and how to report a barrier, including what has and has not actually been tested. If you hit one, that page has the reporting path and an email route for when GitHub itself is in the way.

## License

Memship is free software under the [GNU Affero General Public License v3](LICENSE).
You may use, modify and self-host it, for yourself or as a service for others.
If you modify it and let other people use it over a network, you must offer them
the source of your modified version (AGPL section 13).

Releases up to and including v3.0.2 remain under the Elastic License 2.0 they were
published under; relicensing is not retroactive. Copyright is held by the authors listed in [AUTHORS](AUTHORS).
