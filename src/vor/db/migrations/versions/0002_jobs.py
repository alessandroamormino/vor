"""jobs: owned Postgres job queue"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE jobs (
          tenant_id uuid NOT NULL REFERENCES tenants(id),
          id bigint GENERATED ALWAYS AS IDENTITY,
          queue text NOT NULL DEFAULT 'default',
          kind text NOT NULL,
          payload jsonb NOT NULL DEFAULT '{}',
          status text NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'running', 'succeeded', 'dead')),
          priority smallint NOT NULL DEFAULT 0,
          run_at timestamptz NOT NULL DEFAULT now(),
          attempts int NOT NULL DEFAULT 0,
          max_attempts int NOT NULL DEFAULT 5,
          dedupe_key text,
          locked_by text,
          locked_until timestamptz,
          last_error text,
          result jsonb,
          source_id uuid,
          document_id uuid,
          created_at timestamptz NOT NULL DEFAULT now(),
          finished_at timestamptz,
          PRIMARY KEY (tenant_id, id),
          UNIQUE (id)
        ) WITH (fillfactor = 80)
        """
    )
    # Dedupe among queued jobs only: a change arriving while a job runs must enqueue a follow-up.
    op.execute(
        "CREATE UNIQUE INDEX jobs_dedupe ON jobs (tenant_id, queue, dedupe_key) "
        "WHERE dedupe_key IS NOT NULL AND status = 'queued'"
    )
    op.execute(
        "CREATE INDEX jobs_claim ON jobs (queue, priority DESC, run_at, id) WHERE status = 'queued'"
    )
    op.execute("CREATE INDEX jobs_lease ON jobs (locked_until) WHERE status = 'running'")


def downgrade() -> None:
    raise NotImplementedError("forward-only migrations")
