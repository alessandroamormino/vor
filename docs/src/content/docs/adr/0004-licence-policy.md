---
title: "0004: licence policy and gate"
---

## Status

Accepted, 2026-12-07.

## Context

The product must remain resellable, so runtime dependencies, images and model weights must be
permissively licensed or written in-house. Package metadata alone misses binaries and model weights, and
un-normalised licence strings (for example `MIT; MIT License`) make a plain allow-list brittle. The
owner has not yet chosen the licence of vor itself (D-1).

## Decision

- A stdlib-only gate reads the resolved Python and npm dependency trees and applies a policy file with
  three classes. `deny` fails hard (AGPL, GPL, LGPL, SSPL, BUSL, Elastic, CC-BY-NC, Commons Clause,
  proprietary). `review` fails unless the package is a documented exception (MPL, EPL, CDDL, unknown,
  unlicensed, and any licence string that is not on the `allow` list of permissive SPDX ids). Only
  allow-listed licences pass. An `OR` expression passes if any alternative is clean.
- MPL-2.0 is allowed only for dev and build scope, as exceptions with a written reason (D-7), for
  example `pathspec`, `certifi` while httpx is test-only, and `lightningcss`. Runtime MPL needs a new
  owner decision; the gate fails on it.
- Deny-class packages are never excepted. astro's optional `sharp` pulls LGPL libvips binaries, so the
  docs tree replaces it with an in-repo stub (`sharp` 0.0.0-stub) and uses the passthrough image service.
- The project's own packages are exempt and declare no licence (D-1): no `LICENSE` file, the README says
  "not yet chosen, all rights reserved", npm packages are `UNLICENSED` and private.
- `MODELS.md` is the model registry: id, purpose, SPDX licence, 40-hex revision, weights sha256, source,
  status. Weights are never committed; a repo test rejects weight file extensions and model loaders
  outside `src/vor/models/`.

## Consequences

- Choosing the project licence later is a single decision that touches README, `LICENSE` and package
  metadata, with the gate already exempting own packages.
- A new dependency can be blocked by the gate and needs either a different package or a reasoned exception.
- A new model needs a registry row before it can be referenced in code.
