import asyncio
import json
from pathlib import Path

import click
import uvicorn

from vor.api.app import create_app
from vor.core.settings import MissingDatabaseURL, Settings
from vor.db.migrate import head_revision, upgrade


def _dsn(settings: Settings) -> str:
    try:
        return settings.database_dsn()
    except MissingDatabaseURL as exc:
        raise click.ClickException(str(exc)) from exc


@click.group()
@click.version_option(package_name="vor")
def main() -> None:
    """vor: self-hosted retrieval platform."""


@main.command()
def migrate() -> None:
    """Apply database migrations (run as vor_owner)."""
    upgrade(_dsn(Settings()))
    click.echo(f"migrated to {head_revision()}")


@main.command()
def api() -> None:
    """Serve the HTTP API."""
    settings = Settings()
    _dsn(settings)
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=settings.http_host, port=settings.http_port)
    )
    asyncio.run(server.serve())


@main.command()
@click.option("--out", type=click.Path(path_type=Path), default=None, help="Write to a file.")
def openapi(out: Path | None) -> None:
    """Print the deterministic OpenAPI spec (needs no database)."""
    text = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    if out is None:
        click.echo(text, nl=False)
    else:
        out.write_text(text)
