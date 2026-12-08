# Changelog

## 0.1.0 (2026-12-08)


### Features

* **01-01:** locked toolchain, test harness and vor-postgres image ([52a0b1b](https://github.com/alessandroamormino/vor/commit/52a0b1bf1e6c32364255ddc4a0feb58fd6528190))
* **01-02:** baseline migration, settings and /v1/health as vor_app ([cfcbc61](https://github.com/alessandroamormino/vor/commit/cfcbc612f6852a8af483e56cabb56cc801f2e0d9))
* **01-02:** migrate, api and openapi roles from the vor entrypoint ([9857fca](https://github.com/alessandroamormino/vor/commit/9857fca1cb77a6bc583eea35ebd5b8e076bed68a))
* **01-04:** heartbeat lease, reaper and lease-loss cancel for the job worker ([72c4000](https://github.com/alessandroamormino/vor/commit/72c40004688ebbb1bc2966aac6de65b2f9e6d6f7))
* **01-04:** jobs table and worker drain a noop job via vor worker, all and jobs ([d9c1520](https://github.com/alessandroamormino/vor/commit/d9c15205fc6cc11500f93d5a3bc939fea620f781))
* **01-04:** LISTEN/NOTIFY wake-up with poll fallback and reaper tick in the worker ([7b243df](https://github.com/alessandroamormino/vor/commit/7b243df1aed2bef2baa6be001ec5aeab11c477d8))
* **01-05:** committed OpenAPI contract, generated @vor/client and drift gate ([0853f98](https://github.com/alessandroamormino/vor/commit/0853f988e96bb52cddccf23bc9b038dcfdbe734f))
* **01-05:** serve a static SPA directory with a safe index.html fallback ([8b00dd8](https://github.com/alessandroamormino/vor/commit/8b00dd8595b520ad5e7ea45d0ca332804c40e94b))
* **01-06:** one vor image in roles, Lite and Standard compose, walking-skeleton smoke ([8d51428](https://github.com/alessandroamormino/vor/commit/8d514283adafbe7915b5a68d800b1e3bdf06f2c6))
* **01-06:** static SvelteKit shell showing live health through @vor/client ([73f1984](https://github.com/alessandroamormino/vor/commit/73f19846703ab47384b3cd186f60d39c5299301a))
* **01-07:** tenant_id guard, stairway upgrade, upgrade-from-base check and start-up schema guard ([ffce0d8](https://github.com/alessandroamormino/vor/commit/ffce0d89cf50d733382eb6f0dd308ab39e276cca))
* **01-07:** tenant-scoped schema skeleton with composite keys, ACL origin and append-only audit ([9d8bf74](https://github.com/alessandroamormino/vor/commit/9d8bf742d7ed18dfa14aa81fc772644c9bf0f87c))
* **01-08:** layered config registry, profiles and resolver with provenance ([bc69389](https://github.com/alessandroamormino/vor/commit/bc693896944327d6629750b69febedb58eddf632))
* **01-08:** vor effective-config CLI and worker on resolved jobs settings ([4fa5947](https://github.com/alessandroamormino/vor/commit/4fa5947e66e0f0ea285fdbaa2a2dc48986032bd3))
* **01-10:** licence gate over the uv env and npm lockfiles with scoped exceptions ([f7078ec](https://github.com/alessandroamormino/vor/commit/f7078ec1d8ae036f7a9741331e46f1b066392529))
* **01-10:** MODELS.md registry with pinned revision and weights hash ([12a8bc8](https://github.com/alessandroamormino/vor/commit/12a8bc81f2cffcf91137fdad45443b98ece07230))


### Bug Fixes

* phase 1 review findings (job queue, licence allowlist, principals, pg  entrypoint, web check) ([#9](https://github.com/alessandroamormino/vor/issues/9)) ([1d8910d](https://github.com/alessandroamormino/vor/commit/1d8910d64636982126a112fefe5fd164800e9759))
* **release:** bump uv.lock in the release PR and take GH_REPO as owner/repo ([#8](https://github.com/alessandroamormino/vor/issues/8)) ([e96d60f](https://github.com/alessandroamormino/vor/commit/e96d60fc4bef2f67e1dbec6690b3ca2291bd5132))


### Documentation

* **01-03:** ADRs 0001-0009 recording the Phase 1 decisions ([34cd373](https://github.com/alessandroamormino/vor/commit/34cd373b727c44cfe5a948ecc9c3cd5d4c3b206f))
* **01-03:** README and CONTRIBUTING ([0f650ab](https://github.com/alessandroamormino/vor/commit/0f650ab100859e54c030aa872fa784e3af4e7369))
* **01-09:** Starlight contributor site with architecture, local dev and release process ([0cb522a](https://github.com/alessandroamormino/vor/commit/0cb522a62d5af314d94de445418630a41bae85e9))
