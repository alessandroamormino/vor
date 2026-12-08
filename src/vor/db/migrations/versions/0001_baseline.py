"""baseline: extension assertion, tenants, default tenant"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE ext text;
        BEGIN
          FOREACH ext IN ARRAY ARRAY['vector', 'pg_textsearch', 'pg_trgm', 'unaccent'] LOOP
            IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = ext) THEN
              RAISE EXCEPTION 'extension % missing: use the vor-postgres image', ext;
            END IF;
          END LOOP;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TABLE tenants (
          id uuid PRIMARY KEY DEFAULT uuidv7(),
          slug text NOT NULL UNIQUE,
          name text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("INSERT INTO tenants (slug, name) VALUES ('default', 'Default')")


def downgrade() -> None:
    raise NotImplementedError("forward-only migrations")
