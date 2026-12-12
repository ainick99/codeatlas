"use client";

import { useRouter } from "next/navigation";

import { Badge } from "@/components/ui/badge";
import { SelectField } from "@/components/ui/field";
import { useCurrentWorkspace } from "@/lib/workspace";

export function WorkspaceSwitcher() {
  const router = useRouter();
  const { workspaceId, workspace, workspaces } = useCurrentWorkspace();
  if (!workspaces.data || workspaces.data.length === 0) return null;
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2 sm:flex-none">
      <SelectField
        label="Workspace"
        hideLabel
        className="min-w-0 flex-1 sm:w-60 sm:flex-none"
        value={workspaceId || ""}
        onChange={(event) => router.push(`/w/${event.target.value}`)}
      >
        {!workspaceId && <option value="">Choose a workspace</option>}
        {workspaces.data.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name}
          </option>
        ))}
      </SelectField>
      {workspace && (
        <Badge className="hidden sm:inline-flex" title="Your role in this workspace">
          {workspace.role}
        </Badge>
      )}
    </div>
  );
}
