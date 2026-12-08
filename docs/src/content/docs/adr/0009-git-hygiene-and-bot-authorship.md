---
title: "0009: git hygiene and bot authorship"
---

## Status

Accepted, 2026-12-07.

## Context

The owner rule is that commits on `main` are authored only by the owner's global git identity, with no
AI-tool co-author or session trailers, planning and assistant working directories are never tracked, and
pushes are done by the owner. Bots break the literal rule: Dependabot authors its own commits, and
release-please opens PRs and creates tags. Tags and PRs created with the default workflow token do not
trigger other workflows, so a release PR created that way could never receive the required check.

## Decision

- Human commits follow the rule. Commit messages and PR descriptions carry no AI-attribution trailers or
  footers.
- Per D-8, Dependabot PRs are bot-authored and are the one accepted exception. The owner merges them
  with a squash merge whose commit message is the PR title and whose body is blank, so no generated
  trailer lines enter history.
- release-please runs under the owner's fine-grained PAT, stored as the secret `RELEASE_PLEASE_TOKEN`
  (D-2). Its PRs and tags therefore carry the owner's identity and trigger CI normally. Image build,
  signing and SBOM run in the same workflow, gated on the release being created.
- The CI `hygiene` job rejects AI-attribution trailers in the pushed commit range and in the PR body,
  and any tracked path under the planning or assistant working directories.
- Documents that describe this rule name the trailers in prose and never as a line starting with a
  trailer key and a colon, so the check cannot trip on its own documentation.

## Consequences

- History on `main` is owner-authored commits plus squash commits of Dependabot PRs. Every other author
  would be a violation.
- Turning Dependabot off would mean updating pins and lockfiles from a scheduled local task.
- The PAT expires yearly and needs a calendar reminder; an expired token silently stops release PRs
  from running CI.
