# syntax=docker/dockerfile:1
# vor-postgres: PostgreSQL + pgvector (PGDG apt) + pg_textsearch (release zip, sha256-pinned per PG major and arch).
ARG PG_MAJOR=18
FROM postgres:${PG_MAJOR}-trixie
ARG PG_MAJOR
ARG TARGETARCH
ARG PG_TEXTSEARCH_VERSION=1.6.1
ARG PG_TEXTSEARCH_SHA256_PG18_AMD64=752454dbdd822042320ed8476d40b1607ef5ec8b3c38dcb869828eee603a4994
ARG PG_TEXTSEARCH_SHA256_PG18_ARM64=23748b2e143ae73d209ee8a6d199e333d73173efd56b4cbd90b3ccba514c5b58
ARG PG_TEXTSEARCH_SHA256_PG19_AMD64=d8001c7a8e314670434135e955416e3ed33838168db4e7052845b3746280b3ac
ARG PG_TEXTSEARCH_SHA256_PG19_ARM64=4552cae7e54a6125679d2162a7051c6c2c761537b5f02c4752961dde3611c204
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends "postgresql-${PG_MAJOR}-pgvector" ca-certificates curl unzip; \
    case "${PG_MAJOR}-${TARGETARCH}" in \
      18-amd64) sha="${PG_TEXTSEARCH_SHA256_PG18_AMD64}";; \
      18-arm64) sha="${PG_TEXTSEARCH_SHA256_PG18_ARM64}";; \
      19-amd64) sha="${PG_TEXTSEARCH_SHA256_PG19_AMD64}";; \
      19-arm64) sha="${PG_TEXTSEARCH_SHA256_PG19_ARM64}";; \
      *) echo "no pinned pg_textsearch sha256 for PG ${PG_MAJOR}/${TARGETARCH}" >&2; exit 1;; \
    esac; \
    zip="pg-textsearch-v${PG_TEXTSEARCH_VERSION}-pg${PG_MAJOR}-${TARGETARCH}.zip"; \
    curl -fsSLO "https://github.com/timescale/pg_textsearch/releases/download/v${PG_TEXTSEARCH_VERSION}/${zip}"; \
    echo "${sha}  ${zip}" | sha256sum -c -; \
    unzip -q "${zip}"; dpkg -i ./*.deb; rm -f ./*.deb "${zip}"; \
    apt-get purge -y --auto-remove curl unzip; rm -rf /var/lib/apt/lists/*
COPY vor-entrypoint.sh /usr/local/bin/vor-entrypoint.sh
COPY initdb/ /docker-entrypoint-initdb.d/
ENTRYPOINT ["vor-entrypoint.sh"]
CMD ["postgres"]
