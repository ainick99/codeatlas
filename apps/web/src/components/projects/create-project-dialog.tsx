"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { FormError } from "@/components/auth/auth-layout";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { TextField } from "@/components/ui/field";
import { Spinner } from "@/components/ui/states";
import { isApiError } from "@/lib/api/client";
import { useCreateProject } from "@/lib/api/queries";
import { describeError } from "@/lib/messages";

export function CreateProjectDialog({
  workspaceId,
  open,
  onClose,
}: {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const create = useCreateProject(workspaceId);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(
      { name: name.trim(), description: description.trim() || null },
      { onSuccess: (project) => router.push(`/w/${workspaceId}/p/${project.id}`) },
    );
  }

  const nameError =
    isApiError(create.error) && create.error.code === "project_exists"
      ? "A project with this name already exists in the workspace."
      : null;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New project"
      description="A project holds one repository and its analysis history."
    >
      <form onSubmit={submit} className="flex flex-col gap-4">
        <FormError message={create.isError && !nameError ? describeError(create.error) : null} />
        <TextField
          label="Name"
          required
          maxLength={100}
          value={name}
          error={nameError}
          onChange={(event) => setName(event.target.value)}
        />
        <TextField
          label="Description (optional)"
          maxLength={500}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending || !name.trim()}>
            {create.isPending && <Spinner />}
            Create project
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
