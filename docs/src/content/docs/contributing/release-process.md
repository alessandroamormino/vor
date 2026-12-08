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

## Publishing

Merging the release PR creates the tag `vX.Y.Z`. The same workflow then:

1. builds the `vor` and `vor-postgres` images for amd64 and arm64 on native runners;
2. pushes each architecture by digest and merges them into one multi-arch manifest on GHCR;
3. signs the manifest keyless with cosign;
4. attaches an SPDX SBOM.

## Verifying an image

```sh
cosign verify ghcr.io/<owner>/vor@<digest> \
  --certificate-identity-regexp '^https://github.com/<owner>/<repo>/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Migrations after the first tag

Once the first `v*` tag exists, migrations are append-only: never edit a released migration, add a new one
([ADR 0007](../../adr/0007-forward-only-migrations/)).
