---
title: Release process
description: How pull requests become versions, signed images and an SBOM.
---

## From pull request to release PR

- Pull request titles follow Conventional Commits, for example `feat(api): add health detail`.
- Pull requests are squash-merged, so the title becomes the commit message on `main`.
- release-please reads those commits, opens a release pull request and keeps it up to date with the
  changelog and the next version.

The release workflow authenticates release-please with a fine-grained personal access token stored as the
repository secret `RELEASE_PLEASE_TOKEN`. The default `GITHUB_TOKEN` cannot be used: pull requests and tags
created with it do not trigger other workflows, so the release PR would never receive the required check
`ci-success` and could not be merged ([ADR 0009](../../adr/0009-git-hygiene-and-bot-authorship/)).

The token expires after one year. Set a calendar reminder to renew it before then; an expired token stops
release PRs silently.

## Dependency updates

Dependabot opens weekly pull requests for uv, npm (`web`, `clients/ts`, `docs`), GitHub Actions and the
two Docker base images, each with a 7-day cooldown and a Conventional Commit title (`build(deps): ...`,
`ci(deps): ...`). Merge them with **Squash and merge** and leave the commit body blank: GitHub appends
co-author lines to squash commits by default, and the `hygiene` check rejects those. The repository
setting `squash_merge_commit_message=BLANK` (applied by `scripts/bootstrap-github.sh`) does this for you.

## Publishing

Merging the release PR creates the tag `vX.Y.Z`. The same workflow (`.github/workflows/release.yml`)
then, for `vor` and `vor-postgres`:

1. builds the image natively on an amd64 and an arm64 runner and pushes each by digest;
2. attaches a per-platform SPDX SBOM as a cosign attestation;
3. merges the two into one multi-arch index tagged `X.Y.Z`, `X.Y` and `latest`;
4. signs the index keylessly with cosign and verifies the signature in the same job.

Do not rename the workflow file: its path is part of the signing identity that operators verify.
Tagging freezes every migration it contains, so merging the first release PR is a deliberate owner
decision.

### Trying the pipeline without a release

Run the workflow by hand: `gh workflow run release.yml --ref main`. It performs the same build, SBOM,
sign and verify steps but tags the index `edge-<first 12 characters of the commit sha>` only and creates
no version tag. Check the result with:

```sh
docker buildx imagetools inspect ghcr.io/<owner>/vor:edge-<sha12>
```

## Verifying an image

```sh
cosign verify ghcr.io/<owner>/vor@<digest> \
  --certificate-identity-regexp '^https://github.com/<owner>/<repo>/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

The SBOM of a platform image is an attestation of type `spdxjson`; fetch it with `cosign verify-attestation`
using the same identity flags and `--type spdxjson`.

## Migrations after the first tag

Once the first `v*` tag exists, migrations are append-only: never edit a released migration, add a new one
([ADR 0007](../../adr/0007-forward-only-migrations/)).
