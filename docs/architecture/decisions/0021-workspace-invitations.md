# ADR-0021: Workspace invitations by email, bound to the invited address

- **Status:** Accepted — approved by the owner on 2026-12-25 (proposed in Milestone 10).
- **Date:** 2026-12-25

## Context

PRD J9 asks for team access: invite by email, accept, role-limited access. The recipient may not
have an account, isn't a member yet (so row-level security hides the workspace from them), and the
email goes to an address someone else typed in. Billing is postponed, so nothing here depends on
plans or seats.

## Decision

1. **Possession of the link and of the address.** The email carries a random 256-bit token;
   accepting also needs a signed-in account whose address is the invited one. A forwarded or leaked
   link is not enough. Links work for 7 days (`CODEATLAS_INVITATION_TTL_DAYS`).
2. **The worker creates the token while sending**, like password resets: the database holds only
   its SHA-256. An `email_outbox` row names the invitation and its workspace, and the worker reads
   it inside that workspace's context.
3. **One open invitation per address and workspace.** Inviting again renews it and stops the old
   link at once. Accepting or revoking deletes the row (and any unsent email); the audit log keeps
   `member.invited`, `invitation.revoked` and `member.joined`.
4. **The rule for roles is the rule for members:** owners and admins invite; only owners invite,
   replace or revoke an owner invitation.
5. **An invitation is only as good as its sender.** It stops working when the inviter leaves the
   workspace or loses the right to invite, so a removed admin can't return through a second address.
6. **One narrow row-level security exception.** To find an invitation before membership exists, the
   API sets `app.invitation_token_hash`, and may then *read* the single row with that hash. All
   writes happen in the workspace's own context.
7. **Against abuse:** inviters need a confirmed address; 20 invitations per user and 5 per
   recipient address an hour; the email names the inviter but not the workspace (the worker can't
   read workspace names, and it leaves one less field for a spammer's text).
8. **The token stays in the URL fragment** through sign-in and sign-up, and is posted in request
   bodies: never in a requested URL, a server log or web storage.

## Consequences

- An invitee who follows another route (for example "Forgot your password?") opens the email's link
  again to continue.
- When an inviter legitimately leaves, their open invitations have to be sent again by someone else;
  they stay listed until then.
- Inviting an existing member answers `already_member`, which reveals nothing new: managers see the
  member list. Nothing tells an inviter whether an address has an account.
- Expired invitations stay listed so they can be sent again. Deleting old ones belongs to the
  retention jobs (Milestone 11).
