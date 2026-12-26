"use client";

import { Mail } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { FormError } from "@/components/auth/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { SelectField, TextField } from "@/components/ui/field";
import { ErrorState, LoadingState, Notice } from "@/components/ui/states";
import {
  type Member,
  useChangeMemberRole,
  useInvitations,
  useInvite,
  useMembers,
  useRemoveMember,
  useRevokeInvitation,
  useSession,
} from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import { describeError } from "@/lib/messages";
import { canManageMembers, type Role } from "@/lib/workspace";

const ROLES: { value: Role; label: string }[] = [
  { value: "viewer", label: "Viewer: can look at everything" },
  { value: "member", label: "Member: can add projects and analyses" },
  { value: "admin", label: "Admin: can also manage people" },
  { value: "owner", label: "Owner: full control" },
];

/** Only owners hand out ownership; the API enforces the same rule. */
function rolesFor(role: Role | undefined) {
  return ROLES.filter((item) => role === "owner" || item.value !== "owner");
}

/** Who belongs to the workspace, with invitations for owners and admins. */
export function MemberSettings({
  workspaceId,
  role,
}: {
  workspaceId: string;
  role: Role | undefined;
}) {
  const manages = canManageMembers(role);
  return (
    <Card aria-labelledby="member-settings-title">
      <CardHeader
        id="member-settings-title"
        title="Members"
        description="Everyone here can see the workspace's projects. Roles decide what else they can do."
      />
      <div className="flex flex-col gap-6">
        <MemberList workspaceId={workspaceId} role={role} />
        {manages && <InviteForm workspaceId={workspaceId} role={role} />}
        {manages && <OpenInvitations workspaceId={workspaceId} role={role} />}
      </div>
    </Card>
  );
}

const ROW =
  "flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm dark:border-slate-800";

function MemberList({ workspaceId, role }: { workspaceId: string; role: Role | undefined }) {
  const router = useRouter();
  const members = useMembers(workspaceId);
  const ownId = useSession().data?.user.id;
  const change = useChangeMemberRole(workspaceId);
  const remove = useRemoveMember(workspaceId);
  const [removing, setRemoving] = useState<Member | null>(null);
  const leaving = removing?.user_id === ownId;

  if (members.isPending) return <LoadingState label="Loading members…" />;
  if (members.isError)
    return <ErrorState error={members.error} onRetry={() => members.refetch()} />;

  return (
    <div className="flex flex-col gap-3">
      <ul aria-label="Members" className="flex flex-col gap-2">
        {members.data.map((member) => {
          const own = member.user_id === ownId;
          const editable = canManageMembers(role) && (role === "owner" || member.role !== "owner");
          return (
            <li key={member.user_id} className={ROW}>
              <span className="min-w-0">
                <span className="block font-medium break-words">
                  {member.display_name}
                  {own && " (you)"}
                </span>
                <span className="block text-xs break-all text-slate-600 dark:text-slate-400">
                  {member.email}
                </span>
              </span>
              <span className="flex items-center gap-2">
                {editable ? (
                  <SelectField
                    label={`Role of ${member.display_name}`}
                    hideLabel
                    value={member.role}
                    disabled={change.isPending}
                    onChange={(event) =>
                      change.mutate({ userId: member.user_id, role: event.target.value as Role })
                    }
                  >
                    {rolesFor(role).map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.value}
                      </option>
                    ))}
                  </SelectField>
                ) : (
                  <Badge>{member.role}</Badge>
                )}
                {(own || editable) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      remove.reset();
                      setRemoving(member);
                    }}
                    aria-label={own ? "Leave this workspace" : `Remove ${member.display_name}`}
                  >
                    {own ? "Leave" : "Remove"}
                  </Button>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      {change.isError && <FormError message={describeError(change.error)} />}
      <Dialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title={leaving ? "Leave this workspace?" : `Remove ${removing?.display_name ?? "member"}?`}
        description={
          leaving
            ? "You'll lose access to its projects. Someone has to invite you to come back."
            : "They lose access to its projects right away. You can invite them again later."
        }
      >
        <div className="flex flex-col gap-3">
          {remove.isError && <FormError message={describeError(remove.error)} />}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setRemoving(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              disabled={remove.isPending}
              onClick={() =>
                removing &&
                remove.mutate(removing.user_id, {
                  onSuccess: () => {
                    setRemoving(null);
                    if (leaving) router.replace("/app");
                  },
                })
              }
            >
              {leaving ? "Leave" : "Remove"}
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}

function InviteForm({ workspaceId, role }: { workspaceId: string; role: Role | undefined }) {
  const invite = useInvite(workspaceId);
  const [email, setEmail] = useState("");
  const [invitedRole, setInvitedRole] = useState<Role>("member");

  function submit(event: FormEvent) {
    event.preventDefault();
    invite.mutate({ email, role: invitedRole }, { onSuccess: () => setEmail("") });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate aria-label="Invite someone">
      <h3 className="text-sm font-medium">Invite someone</h3>
      <div className="flex flex-wrap items-end gap-3">
        <TextField
          label="Email"
          type="email"
          autoComplete="off"
          required
          className="min-w-56 flex-1"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <SelectField
          label="Role"
          className="min-w-56 flex-1"
          value={invitedRole}
          onChange={(event) => setInvitedRole(event.target.value as Role)}
        >
          {rolesFor(role).map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </SelectField>
        <Button type="submit" disabled={!email.trim() || invite.isPending}>
          <Mail aria-hidden className="size-4" />
          Send invitation
        </Button>
      </div>
      {invite.isError && <FormError message={describeError(invite.error)} />}
      <div role="status">
        {invite.isSuccess && <Notice>An invitation is on its way to {invite.data.email}.</Notice>}
      </div>
    </form>
  );
}

function OpenInvitations({ workspaceId, role }: { workspaceId: string; role: Role | undefined }) {
  const invitations = useInvitations(workspaceId);
  const resend = useInvite(workspaceId);
  const revoke = useRevokeInvitation(workspaceId);
  const problem = resend.error ?? revoke.error;

  if (invitations.isPending) return <LoadingState label="Loading invitations…" />;
  if (invitations.isError)
    return <ErrorState error={invitations.error} onRetry={() => invitations.refetch()} />;
  if (invitations.data.length === 0) return null;

  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">Waiting for an answer</h3>
      <ul aria-label="Open invitations" className="flex flex-col gap-2">
        {invitations.data.map((item) => {
          const expired = new Date(item.expires_at) <= new Date();
          return (
            <li key={item.id} className={ROW}>
              <span className="min-w-0">
                <span className="block font-medium break-all">{item.email}</span>
                <span className="block text-xs text-slate-600 dark:text-slate-400">
                  {item.invited_by && `Invited by ${item.invited_by} · `}
                  {expired ? "expired" : "expires"} {formatDate(item.expires_at)}
                </span>
              </span>
              <span className="flex items-center gap-2">
                <Badge tone={expired ? "warning" : "neutral"}>{item.role}</Badge>
                {(role === "owner" || item.role !== "owner") && (
                  <>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={resend.isPending}
                      onClick={() => resend.mutate({ email: item.email, role: item.role })}
                      aria-label={`Send the invitation to ${item.email} again`}
                    >
                      Send again
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={revoke.isPending}
                      onClick={() => revoke.mutate(item.id)}
                      aria-label={`Cancel the invitation to ${item.email}`}
                    >
                      Cancel
                    </Button>
                  </>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      {problem && <FormError message={describeError(problem)} />}
      <p role="status" className="text-xs text-slate-600 dark:text-slate-400">
        {resend.isSuccess && `A new link is on its way to ${resend.data.email}.`}
      </p>
    </div>
  );
}
