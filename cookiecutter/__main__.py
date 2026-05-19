"""Allow cookiecutter to be executable through `python -m cookiecutter`."""

from cookiecutter.cli import cli

if __name__ == "__main__":
    cli(prog_name="cookiecutter")
