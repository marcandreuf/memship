<!-- source: es/reference/roles-and-permissions.md -->
<!-- source-hash: f58b64557543 -->

# Roles and permissions

What each account can do depends on its **roles**, and each role is a set of **permissions**. An
account can hold several roles and has the permissions of all of them.

> **In Spanish:** [Roles y permisos](../../es/reference/roles-and-permissions.md).
> **En català:** [Rols i permisos](../../ca/reference/roles-and-permissions.md).

## System roles

Memship ships three roles, marked **System**. They cannot be renamed or deleted.

| Role | Scope |
|------|-------|
| **Super Admin** | Everything, including the **reserved permissions**: creating and editing roles, and managing integration credentials (payment gateways, SSO, email). Its permissions cannot be changed. |
| **Administrator** (organisation administrator) | Day-to-day management: **members**, **entities**, **activities**, **payments and receipts**, **SEPA**, **communications**, **bookings**, **reports** and **membership types**. It does not have the reserved permissions and cannot edit profile field definitions. |
| **Member** | The member portal: their **profile**, their **activities**, their **receipts and payment method**, their **digital member card**, their **bookings** and their **communications**. |

The superadmin can adjust which permissions **Administrator** and **Member** have.

## Custom roles

In **Settings → Roles**, the superadmin creates tailored roles, for example a treasurer who
only sees billing, choosing their permissions from a list grouped by area (**Administration**
and **Personal area**). Permissions **reserved to the super admin** cannot be given to a custom
role. A role can only be deleted when no account holds it.

In **Settings → Accounts**, administrators assign roles to existing accounts, under three rules.
Nobody can assign a role with more permissions than they have. Some permissions an administrator
holds but cannot **delegate** (club configuration and the management of accounts and roles), so
roles that include them, such as **Administrator**, are assigned only by a superadmin: an
administrator does not create other administrators. And an account holding a role you cannot
assign (another administrator, or a superadmin) can only be modified by a superadmin, so an
administrator cannot remove roles from another administrator either. The **Super Admin** role is
conferred only by a superadmin, and the last one cannot be removed.

## Invitations

In **Settings → Invitations**, anyone holding the *Manage accounts* permission (`users.write`)
invites a new account with **an email address and a role, nothing else**. The person accepting
chooses their own first name, last name and password, so no credential is ever generated, sent
or seen.

Who may invite whom is the same rule as assigning a role: the **Super Admin** role is conferred
only by a superadmin, nobody can confer permissions they do not hold, and roles with
non-delegable permissions, such as **Administrator**, are likewise conferred only by a
superadmin. So a superadmin
invites superadmins and administrators, and an administrator invites members and any delegable
role they hold.

**Two ways to deliver it.** The invitation is emailed when
[outgoing mail](../self-hosting/email.md) is configured, and the accept link is always shown
with a copy button, the screen saying whether it was also emailed. That is deliberate: the
installation most in need of a second administrator is the one set up an hour ago with no SMTP
yet, and requiring email there would leave shell access as the only route. A copied link has
also been seen and can end up in a chat history, so it is shared the way a temporary password
would be: with that person and nobody else.

The link **expires in 7 days and works once**. **Resend** issues a new link and the previous
one stops working; **Revoke** withdraws an invitation that is still pending. An unknown,
expired, revoked or already-used link gives the same answer, so trying one reveals nothing.

Accepting creates an **active member with a member number**, without passing through the
approval queue, because an administrator already chose that person and their role, and the
address counts as verified because following a link sent to it proves the mailbox is theirs.

If the address **already belongs to a verified account**, the invitation is refused and names
that account: that person can already sign in, so what is wanted is a role change in
**Settings → Accounts**. If it belongs to an **unverified account**, an abandoned sign-up, that
account is deleted and the invitation goes ahead.

## Locking an account

**Settings, Accounts** is where an account's access is locked and unlocked. Locking requires a
**reason**, which only administrators ever see.

The person locked out is told nothing. Signing in gives them the same "Invalid email or password"
they would get from a wrong password, and never the reason. This is deliberate: telling the person
at the form that an account is locked would also tell anyone else that the address is registered.

**A super admin's account cannot be locked from the application**, by an administrator or by
another super admin. It is done from the machine serving the instance:

```bash
docker compose exec -T api python -m app.cli.lock_account \
  --email super@example.org --lock --reason "Handover to the new committee" --yes
```

Authority over the account that owns the instance is therefore shell access to the server, the one
credential memship can neither grant nor revoke. It is the same reasoning that stops a super admin
resetting their password by email. In the account list those rows say so, rather than offering a
button that would always fail.

Nobody can lock their own account.

## Notes

- Access to some areas also depends on the feature being **enabled** in the
  [settings](../admin-guide/settings.md) (communications, member card, profile
  fields, etc.).
- For **custom profile fields**, visibility and editing are controlled per field:
  administrators **can always see** a field and the super admin **can always
  edit it**; for the member, each field can be hidden, read-only or editable. See
  [Profile fields](../admin-guide/custom-fields.md).
- **Which emails the club sends** (Settings → Members → Communications) has a permission of
  its own, *Edit member emails*. It is not reserved: the Administrator holds it and it can be
  given to a custom role. The outgoing mail credentials stay with the super admin.
- Memship is **single-tenant**: one database per organisation.
