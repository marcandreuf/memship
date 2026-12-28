<!-- source: es/admin-guide/members.md -->
<!-- source-hash: f4bf1b2cfcfa -->

# Members

Managing the member life cycle, membership types and groups.

> **In Spanish:** [Socios](../../es/admin-guide/members.md).
> **En català:** [Socis](../../ca/admin-guide/members.md).

## Member list

The list lets you search, filter by **status** and by **membership type**, and paginate the
results. From there you can open each member's record or create a new one with **New member**.

## Creating and editing a member

When a member is registered, the details recorded include, among others:

- **Name**, **Date of birth**, **National ID** and **Gender**.
- **Membership type** (see below).
- **Internal notes**, visible only to administrators.

The **Joined** date is recorded automatically.

### Contacts

In the **Contact Info** tab of the record you can add several means of contact (phone, email,
etc.), each with a **type** and a **label** (e.g. "Personal", "Work").

You can mark one as **primary for its channel**: a primary phone and a primary email at the same
time, but not two primary phones. Types are grouped by channel, so "Home phone" and "Mobile
phone" compete for the same slot. When you mark one as primary, the previous one on that channel
stops being primary: the last one you mark wins.

Each channel allows **up to 5 contacts**. When a channel is full, its types are no longer
offered when adding a new contact.

### Bank details

The member's **IBAN** and **BIC / SWIFT** are recorded on the record, needed for
[SEPA direct debit](sepa.md).

## Member statuses

From the record you can change the status with the **Activate**, **Suspend** and **Cancel**
actions. Memship **does not delete** members permanently in the normal flow: they are cancelled
to keep the history.

## Membership types

Membership types define the categories of members in your organisation (e.g. *Full Member*,
*Student*, *Senior*). Each type has:

- **Name** and **description**.
- **Base price (EUR)** and **billing frequency**.
- An associated **Group** (optional).
- Age restrictions (optional).

Membership types are the basis of [fee generation](payments.md#generate-membership-fees) and of
[recurring billing](settings.md#recurring-billing).

## Groups

Groups let you organise members into sets (by team, category, section…) that can then be used,
for example, to send [communications](communications.md) to a specific audience.

## Minors and guardians

Memship supports minor members with an associated **legal guardian**, for clubs with children's or
youth sections. Being a guardian **gives no account**: it records who is responsible for the minor,
and adds a second address that receives the emails about them. Signing in to the portal still uses
the member's own account, which in many clubs a parent operates.

A member is a minor while, going by their date of birth, they have not turned 18 on today's date in
the club's timezone. Nothing needs editing when they do.
Until then their record and the member list mark them with a **Minor** label.

### Assigning a guardian

On a minor's record, open the **Legal guardian** tab (you need permission to edit members):

- **Someone already on record**: choose an existing person, member or not.
- **New person**: first name, last name, national ID, email and phone. Creating a guardian does
  **not** make them a member, and they are not counted as one.

The same tab lets you correct their details, change them or remove them. A guardian must be a natural
person, not the member themselves, and not a minor. Each minor has one guardian, and the same person
can be the guardian of several siblings.

### Which emails the guardian receives

They receive a copy of the emails about the minor: registrations, bookings, receipts, payment
confirmations and reminders, and announcements. If both have the same address, one message is sent.

- If the minor **has no email of their own**, those emails go to the guardian.
- Emails that give access to the account (verification, password reset, invitation, registration
  approved) are **never** copied or redirected to the guardian.
- If email is switched off on the minor's record, optional emails reach neither of them. Mandatory and
  operational emails are still sent.
- When the member turns 18, the copies stop. The guardian stays on the record until you remove them.

## Audit

The **Audit Log** tab of the record shows the log of changes made to that member.
