<!-- source: es/admin-guide/member-cards.md -->
<!-- source-hash: 7005664cf16d -->

# Digital member card and access control

A digital member card with a QR code, verified at access control.

> **In Spanish:** [Carné digital y control de acceso](../../es/admin-guide/member-cards.md).
> **En català:** [Carnet digital i control d'accés](../../ca/admin-guide/member-cards.md).

> **Prerequisite.** Enable member cards in
> [Settings → Members → Member Card](settings.md#other-options).

## Which membership types issue a card

**Two switches have to be on, not one.** The first is the one in Settings, the prerequisite
above, which decides whether the module exists on this installation. The second is per
membership type: under **Members → Membership types**, each type has **Issues a member card**.

That is what lets an organisation with a free tier beside a paid one give the card only to the
paid one.

**The per-type switch arrives off on every type, including the ones you already have.** If you
are coming from a version before 3.1.0, no member is issued a card after upgrading until you
turn it on for the types that should carry one. That is deliberate: a card issued to everybody
is exactly what this switch exists to prevent, so the upgrade does not turn it on for you.

For a member whose type does not issue a card, the card is absent: their card page, its QR, its
PDF, the print-from-member-file route and the menu item all go away. They are not being
refused a card, they do not have one.

**A member with no membership type at all is not issued a card either.** The policy is
expressed per type, and a member with no type has no type whose switch was turned on.

## Member numbering

In the card settings you configure the **numbering**:

- **Number prefix**, e.g. `SCB-` generates `SCB-0001`.
- **Digits**: the length of the zero-padded sequence.
- **Assign numbers** to members who do not have one yet; it shows how many numbers were
  assigned.

## The member's card

Every member has a **digital member card** in their portal, with their member number, their
status and a **QR code**, which they can **download as a PDF**. See the
[member guide → Digital member card](../member-guide/member-card.md).

## Access control (scanning)

The **Scan Member Card** page lets you check a member's status at access
control:

- **Scan with camera** the QR code on the card, or **Enter code manually**.
- The result shows the member **number** and their **status** (Active, Pending, Suspended,
  Cancelled or Expired).
- **Scan another** to check the next one.

If a code is not valid or does not match any member, a warning says so.

> **Switching a type off stops already-issued cards from verifying.** A card's code is signed
> once and never expires, so scanning re-reads the membership type of whoever presents it, not
> just their status. A QR printed or saved while its type still issued cards starts answering
> **"Card is no longer valid"** as soon as that type is switched off. That is the point of the
> switch, but if you scan at events it is worth knowing: printed cards for a type you have just
> switched off no longer work at the door.
