"""schema skeleton: settings, spaces, sources, principals, ACL, minimal documents, audit"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Convention (ADR 0003): tenant_id NOT NULL everywhere, PKs start with tenant_id, every FK between
# tenant tables is composite on (tenant_id, ...). No RLS here: it lands in Phase 2.
STATEMENTS = [
    """
    CREATE TABLE settings (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      key text NOT NULL,
      value jsonb NOT NULL,
      updated_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, key)
    )
    """,
    """
    CREATE TABLE spaces (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id uuid NOT NULL DEFAULT uuidv7(),
      slug text NOT NULL,
      name text NOT NULL,
      settings jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(settings) = 'object'),
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, slug)
    )
    """,
    """
    CREATE TABLE sources (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id uuid NOT NULL DEFAULT uuidv7(),
      space_id uuid NOT NULL,
      kind text NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_]*$'),
      name text NOT NULL,
      config jsonb NOT NULL DEFAULT '{}',
      sync_state jsonb NOT NULL DEFAULT '{}',
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, id, space_id),
      FOREIGN KEY (tenant_id, space_id) REFERENCES spaces (tenant_id, id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE principals (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id bigint GENERATED ALWAYS AS IDENTITY,
      kind text NOT NULL CHECK (
        kind IN ('user','group','everyone','external_user','external_group','space_token')
      ),
      ref_id uuid,
      source_id uuid,
      external_key text,
      display_name text,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, source_id, kind, external_key),
      CHECK (
        CASE WHEN kind IN ('external_user','external_group')
          THEN source_id IS NOT NULL AND external_key IS NOT NULL
          ELSE source_id IS NULL AND external_key IS NULL
        END
      ),
      CHECK (kind NOT IN ('user','group','space_token') OR ref_id IS NOT NULL),
      FOREIGN KEY (tenant_id, source_id) REFERENCES sources (tenant_id, id) ON DELETE CASCADE
    )
    """,
    # The UNIQUE above is a no-op for kinds whose source_id/external_key are NULL (NULLs are
    # distinct), so local principals get their own uniqueness: one per local entity, one everyone.
    """
    CREATE UNIQUE INDEX principals_local_uq ON principals (tenant_id, kind, ref_id)
      WHERE kind IN ('user','group','space_token')
    """,
    "CREATE UNIQUE INDEX principals_everyone_uq ON principals (tenant_id) WHERE kind = 'everyone'",
    # ACL-01 space roles only. The organisation-level admin lives on the Phase 2 user account.
    """
    CREATE TABLE space_members (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      space_id uuid NOT NULL,
      principal_id bigint NOT NULL,
      role text NOT NULL CHECK (role IN ('space-owner','member','viewer')),
      PRIMARY KEY (tenant_id, space_id, principal_id),
      FOREIGN KEY (tenant_id, space_id) REFERENCES spaces (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, principal_id) REFERENCES principals (tenant_id, id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE group_members (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      group_principal_id bigint NOT NULL,
      member_principal_id bigint NOT NULL,
      PRIMARY KEY (tenant_id, group_principal_id, member_principal_id),
      CHECK (group_principal_id <> member_principal_id),
      FOREIGN KEY (tenant_id, group_principal_id)
        REFERENCES principals (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, member_principal_id)
        REFERENCES principals (tenant_id, id) ON DELETE CASCADE
    )
    """,
    # An unmapped identity (principal_id NULL) has no access.
    """
    CREATE TABLE external_identities (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id bigint GENERATED ALWAYS AS IDENTITY,
      source_id uuid NOT NULL,
      external_id text NOT NULL,
      email text,
      principal_id bigint,
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, source_id, external_id),
      FOREIGN KEY (tenant_id, source_id) REFERENCES sources (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, principal_id)
        REFERENCES principals (tenant_id, id) ON DELETE SET NULL (principal_id)
    )
    """,
    """
    CREATE TABLE acl_sets (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id bigint GENERATED ALWAYS AS IDENTITY,
      hash bytea NOT NULL,
      principals bigint[] NOT NULL,
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, hash)
    )
    """,
    "CREATE INDEX acl_sets_principals_gin ON acl_sets USING gin (principals)",
    # Identity and ACL columns only (ADR 0003): content, chunks and ingest state are Phase 3.
    """
    CREATE TABLE documents (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id uuid NOT NULL DEFAULT uuidv7(),
      space_id uuid NOT NULL,
      source_id uuid NOT NULL,
      external_id text NOT NULL,
      path text NOT NULL,
      title text,
      acl_set_id bigint,
      acl_origin text NOT NULL DEFAULT 'native' CHECK (acl_origin IN ('native','inherited')),
      created_at timestamptz NOT NULL DEFAULT now(),
      deleted_at timestamptz,
      PRIMARY KEY (tenant_id, id),
      UNIQUE (tenant_id, source_id, external_id),
      FOREIGN KEY (tenant_id, source_id, space_id)
        REFERENCES sources (tenant_id, id, space_id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, acl_set_id) REFERENCES acl_sets (tenant_id, id)
    )
    """,
    """
    CREATE TABLE document_acl_entries (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      document_id uuid NOT NULL,
      principal_id bigint NOT NULL,
      source_id uuid NOT NULL,
      origin text NOT NULL CHECK (origin IN ('native','inherited')),
      PRIMARY KEY (tenant_id, document_id, principal_id, origin),
      FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, principal_id) REFERENCES principals (tenant_id, id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, source_id) REFERENCES sources (tenant_id, id) ON DELETE CASCADE
    )
    """,
    # No FK on the actor: audit rows must survive principal deletion. APP_GRANTS_SQL keeps vor_app
    # append-only after every migration run.
    """
    CREATE TABLE audit_log (
      tenant_id uuid NOT NULL REFERENCES tenants(id),
      id bigint GENERATED ALWAYS AS IDENTITY,
      created_at timestamptz NOT NULL DEFAULT now(),
      actor_principal_id bigint,
      action text NOT NULL,
      target_type text,
      target_id text,
      ip inet,
      details jsonb NOT NULL DEFAULT '{}',
      PRIMARY KEY (tenant_id, id)
    )
    """,
    "CREATE INDEX audit_log_created_brin ON audit_log USING brin (created_at)",
]


def upgrade() -> None:
    for stmt in STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    raise NotImplementedError("forward-only migrations")
