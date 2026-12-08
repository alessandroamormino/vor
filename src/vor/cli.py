import click


@click.group()
@click.version_option(package_name="vor")
def main() -> None:
    """vor: self-hosted retrieval platform."""
