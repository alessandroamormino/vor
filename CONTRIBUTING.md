# Contributing

Thanks for helping. The rules below are enforced by CI and by the ruleset on `main`; the decisions behind
them are written down as [ADRs](docs/src/content/docs/adr/).

## Pull requests

- `main` is protected: every change arrives through a pull request.
- PR titles follow Conventional Commits: `type(scope)!: summary`, where type is one of `feat`, `fix`,
  `docs`, `chore`, `ci`, `build`, `refactor`, `test`, `perf` or `revert`. Scope and `!` are optional.
- PRs are squash-merged and the PR title becomes the commit message, which is what release-please reads
  to build the changelog and choose the next version.
- One check is required: `ci-success`. It aggregates every other job, so adding or renaming jobs never
  changes the ruleset.

## Running the checks locally

Install dependencies and run lint, types and tests as described in
[Local development](docs/src/content/docs/contributing/local-dev.md). The same commands run in CI.

## Commit hygiene

- Commits are authored by your own identity. Commit messages and PR descriptions carry no AI-tool
  attribution (no co-author or session trailers, no "generated with" footers); CI rejects them.
  Dependabot PRs are the one recorded exception; see
  [ADR 0009](docs/src/content/docs/adr/0009-git-hygiene-and-bot-authorship.md).
- Planning notes and assistant working directories are never committed. CI fails if such a path is tracked.

## Dependencies and models

- A new dependency must pass the licence gate, which passes only allow-listed permissive licences and fails everything else; see
  [ADR 0004](docs/src/content/docs/adr/0004-licence-policy.md).
- New model weights need a row in `MODELS.md` (licence, pinned revision, checksum). Weights themselves are
  never committed.

## Database migrations

New migrations are appended and never edited after the first release; they are forward-only. See
[ADR 0007](docs/src/content/docs/adr/0007-forward-only-migrations.md).

## Licence

The project licence has not been chosen yet; all rights are reserved until it is (see the README).
