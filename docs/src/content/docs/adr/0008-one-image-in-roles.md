---
title: "0008: one image, several roles"
---

## Status

Accepted, 2026-12-07.

## Context

vor must run from a single container on a 2 vCPU / 4 GB VPS and scale up to a split deployment. Each
future embedding model copy costs RAM, so the number of Python processes matters. Building separate
images per component would multiply the CI, signing and SBOM work for no benefit at this stage.

## Decision

- One image (`vor`), entrypoint `vor`, selecting a role by argument: `migrate` (one-shot, exits), `api`,
  `worker`, `all`, and utility commands such as `openapi`.
- `all` runs uvicorn (the API and the built web app) and the job worker in one process and one asyncio
  loop. Lite deployments use it. `all` never migrates.
- The Standard deployment splits `api` and `worker` into separate services using the same image.
- Migrations run in a dedicated one-shot `migrate` service as `vor_owner`; the `vor` service starts only
  after `service_completed_successfully`. The API and worker connect as `vor_app`.
- `create_app()` does not touch the database at construction, so the OpenAPI export works without a
  server.

## Consequences

- One artefact to build, scan, sign and release, with a smaller Lite footprint.
- CPU-bound parsing in later phases will run in its own isolated process, so `all` stays a convenience
  profile and not a scaling story.
- Healthy Postgres does not mean migrated; the compose ordering and the revision check cover that gap.
