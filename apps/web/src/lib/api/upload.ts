import { ApiError, getCsrfToken, type Problem, type Schemas } from "./client";

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024; // PRD §9: the API refuses larger uploads
const ZIP_SIGNATURES = ["PK\u0003\u0004", "PK\u0005\u0006"]; // a local header, or an empty archive

export type UploadAccepted = Schemas["UploadAcceptedOut"];

/** Checks that can be made before sending anything; the API checks everything again. */
export async function checkArchive(file: File): Promise<string | null> {
  if (!file.name.toLowerCase().endsWith(".zip")) {
    return "Choose a ZIP archive (.zip).";
  }
  if (file.size === 0) {
    return "The file is empty.";
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return "The archive is larger than 50 MiB, the upload limit.";
  }
  const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  const signature = String.fromCharCode(...head);
  if (!ZIP_SIGNATURES.includes(signature)) {
    return "The file isn't a ZIP archive.";
  }
  return null;
}

/**
 * Send the archive as the raw request body (the API counts and hashes bytes as they arrive),
 * with an Idempotency-Key so a retried request can't create a second upload. XMLHttpRequest is
 * used because fetch can't report upload progress.
 */
export function uploadArchive(
  workspaceId: string,
  projectId: string,
  file: File,
  onProgress: (fraction: number) => void,
  idempotencyKey: string = crypto.randomUUID(),
): { promise: Promise<UploadAccepted>; abort: () => void } {
  const request = new XMLHttpRequest();
  const url =
    `/api/v1/orgs/${encodeURIComponent(workspaceId)}/projects/${encodeURIComponent(projectId)}` +
    `/uploads?filename=${encodeURIComponent(file.name)}`;
  const promise = new Promise<UploadAccepted>((resolve, reject) => {
    request.open("POST", url);
    request.setRequestHeader("Content-Type", "application/zip");
    request.setRequestHeader("Idempotency-Key", idempotencyKey);
    const token = getCsrfToken();
    if (token) request.setRequestHeader("X-CSRF-Token", token);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      let body: unknown = null;
      try {
        body = request.responseText ? JSON.parse(request.responseText) : null;
      } catch {
        body = null;
      }
      if (request.status >= 200 && request.status < 300 && body) {
        resolve(body as UploadAccepted);
      } else {
        reject(new ApiError(request.status, body as Partial<Problem> | null));
      }
    };
    request.onerror = () =>
      reject(new ApiError(0, null, "The upload failed. Check your connection and retry."));
    request.onabort = () =>
      reject(new ApiError(0, { code: "aborted" }, "The upload was cancelled."));
    request.send(file);
  });
  return { promise, abort: () => request.abort() };
}
