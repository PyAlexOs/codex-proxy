"""The Typer application object and console-script entrypoint."""

import typer

app = typer.Typer(
    help="Codex Proxy — Use ChatGPT Codex models via an OpenAI-compatible API.",
    no_args_is_help=True,
    add_completion=False,
)


def main() -> None:
    """Console-script entrypoint (see [project.scripts] in pyproject.toml)."""
    app()
