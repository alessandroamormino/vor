# vor

vor is a modular, lightweight, self-hosted retrieval platform that lets people and organisations find and
navigate their own content (documents, PDFs, images, Drive, code) fast and precisely. It is search and
browse first, not a chatbot. It runs from a single container on a small VPS and grows by switching on
layers.

**Core value:** a non-technical user types a query and instantly finds the right content they are
allowed to see, and no sensitive data ever leaves the organisation unprotected.

## Status

Pre-alpha, Phase 1 foundation: repository guardrails, CI, a migrated Postgres schema, a health endpoint
and a stack that starts with one command. There is no search yet.

## Quick start

With Docker available:

```sh
scripts/smoke.sh lite
```

Or start the Lite stack by hand. Set the three passwords first, using URL-safe values (for example
`openssl rand -hex 16`):

```sh
export POSTGRES_PASSWORD=...
export VOR_OWNER_PASSWORD=...
export VOR_APP_PASSWORD=...
docker compose -f deploy/compose.lite.yaml up
```

## Documentation

The contributor documentation is published on this repository's GitHub Pages site. The sources are in
the repository:

- [Architecture](docs/src/content/docs/contributing/architecture.md)
- [Local development](docs/src/content/docs/contributing/local-dev.md)
- [Release process](docs/src/content/docs/contributing/release-process.md)
- [Architecture decision records](docs/src/content/docs/adr/)

See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## License

License: not yet chosen — all rights reserved.
