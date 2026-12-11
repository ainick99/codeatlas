# ADR-0012: Object storage abstraction

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The product stores raw archives (briefly) and file contents (for the source view and re-analysis).
The plan suggests an S3-compatible interface, with a local storage adapter or MinIO for
development.

## Options considered

1. **Local filesystem adapter for development and tests; S3 adapter for production** (chosen).
2. **MinIO in Docker Compose:** the upstream README now states "THIS REPOSITORY IS NO LONGER
   MAINTAINED", the community edition is distributed as source only with no pre-compiled binaries,
   and the `minio/minio` repository on Docker Hub no longer answered the tags API (404 on
   2026-12-11). Rejected.
3. **Another S3-compatible server in Compose** (for example SeaweedFS, Garage, LocalStack):
   possible later as an optional profile for integration tests.
4. **Store contents in PostgreSQL:** simplest, but bloats the database and its backups with
   hundreds of megabytes per snapshot. Rejected.

## Decision

- A `BlobStore` interface with `put`, `get` (streaming), `delete` and `exists`.
- `LocalFilesystemBlobStore` rooted in a configured directory (`.data/` in development, ignored by
  Git). Keys must match a strict pattern; anything else is rejected before touching the disk.
- `S3BlobStore` using boto3 against any S3-compatible endpoint, with server-side encryption
  configurable.
- Keys are built only from server-side identifiers:
  `orgs/{org_id}/uploads/{upload_id}.zip` and `orgs/{org_id}/blobs/{sha256}`.
- A shared contract test suite runs against both implementations; the S3 implementation is tested
  with moto (an in-process S3 mock), and against the chosen provider in Milestone 13.
- The production provider is chosen in Milestone 13 after checking prices and limits.

## Consequences

- No extra container for development; the API and worker processes on the same machine share the
  local directory.
- Multi-host production deployments must use the S3 adapter; the production settings profile
  refuses the local adapter in that case.
- Per-workspace key prefixes keep deletion and isolation simple.

## Verification

- MinIO README on GitHub (`github.com/minio/minio`), read 2026-12-11.
- Docker Hub tags API for `minio/minio`, 2026-12-11: HTTP 404.
- PyPI, 2026-12-10: boto3 1.44.22, moto 5.2.7.
