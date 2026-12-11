# ADR-0001: Record architecture decisions

- **Status:** Accepted — approved by the owner on 2026-12-11
- **Date:** 2026-12-11

## Context

The build plan requires architecture decision records in `docs/architecture/decisions/`, and the
project is built in gated milestones where the owner approves direction. Decisions need to be
reviewable later, including the evidence they were based on, because package versions and
compatibility change quickly.

## Decision

- Each significant decision gets a numbered Markdown file `NNNN-short-title.md` with: status, date,
  context, options considered, decision, consequences, and **verification** (sources and dates for
  every version or compatibility claim).
- Status values: `Proposed`, `Accepted`, `Rejected`, `Superseded by ADR-NNNN`. A decision becomes
  `Accepted` only after the owner approves it.
- Accepted ADRs are not rewritten; a change of direction is a new ADR that supersedes the old one.
- [README.md](README.md) in this folder is the index.

## Consequences

- Reviewers can see why a choice was made and whether its evidence is still current.
- Writing an ADR costs a little time per decision; minor choices stay in code comments or the
  system design instead.
