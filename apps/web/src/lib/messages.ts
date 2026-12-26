import { ApiError } from "./api/client";

// Short explanations for the API's stable error codes; anything else shows the API's own message.
const MESSAGES: Record<string, string> = {
  network_error: "The service can't be reached. Check your connection and retry.",
  invalid_credentials: "That email and password don't match an account.",
  sign_in_locked: "Too many failed attempts. Reset your password to sign in again.",
  invalid_token: "This link is invalid, already used or expired. Ask for a new one.",
  last_owner: "A workspace needs at least one owner. Make someone else an owner first.",
  already_member: "That person is already a member.",
  email_not_verified: "Confirm your own email address before inviting people.",
  invitation_email_mismatch:
    "This invitation was sent to a different email address than the one you're signed in with.",
  rate_limited: "Too many requests. Wait a moment and try again.",
  forbidden: "Your role in this workspace doesn't allow this.",
  not_found: "This page doesn't exist, or you don't have access to it.",
  snapshot_not_ready: "This analysis hasn't finished yet.",
  query_timeout: "That query took too long. Narrow it and retry.",
  upload_too_large: "The archive is larger than 50 MiB, the upload limit.",
  archive_invalid: "The file isn't a valid ZIP archive.",
  archive_too_many_entries: "The archive has more than 20,000 entries.",
  archive_too_large_uncompressed: "The archive expands to more than 512 MiB.",
  archive_suspicious_ratio: "An entry compresses suspiciously well (more than 200:1).",
  archive_unsafe_path: "An entry's path is unsafe (absolute, or leaving the archive).",
  archive_duplicate_entry: "Two entries have the same path.",
  archive_encrypted: "Encrypted archives aren't supported.",
  archive_unsupported_compression: "Only Stored and Deflate compression are supported.",
  ai_not_configured: "AI explanations aren't set up on this server.",
  ai_key_missing: "AI explanations are selected on this server, but its API key isn't set.",
  ai_disabled: "A workspace owner hasn't enabled AI explanations.",
  disclosure_outdated: "What AI explanations send has changed; an owner has to review it again.",
  ai_budget_exhausted: "This workspace has used its AI budget for the month.",
  not_explainable: "Only files that were parsed can be explained.",
};

export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    return MESSAGES[error.code] ?? error.message;
  }
  return "Something went wrong. Try again.";
}
