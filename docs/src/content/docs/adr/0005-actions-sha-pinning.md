---
title: "0005: GitHub Actions pinned by SHA"
---

## Status

Accepted, 2026-12-07.

## Context

Tag pinning is not safe: moving tags were used in 2026 supply-chain incidents, including the compromise
of a widely used scanner action. The CI of a project that ships signed images is itself a target. GitHub
also offers workflow lockfiles (GA 2026-10-28), which additionally pin the transitive dependencies of
composite actions.

## Decision

- Every `uses:` in `.github/workflows` is a full 40-hex commit SHA with a trailing `# vX.Y.Z` comment.
- Three layers enforce it: the repository setting `sha_pinning_required`, `zizmor` in CI (unpinned uses,
  template injection, excessive permissions), and a pytest regex over the workflow files.
- Dependabot's `github-actions` ecosystem, with a cooldown, bumps the pins.
- Workflow lockfiles were evaluated and deferred. SHA pins satisfy FND-02; the lockfile covers
  transitive composite dependencies but adds unfamiliar tooling. Revisit when the workflows grow
  composite actions of their own.

## Consequences

- Pins go stale unless Dependabot PRs are merged; they are reviewed like any other change.
- Pin SHAs must be re-resolved from the upstream tag at write time, dereferencing annotated tags.
- Adopting the lockfile later is additive and does not invalidate the pins.
