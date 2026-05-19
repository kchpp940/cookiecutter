"""Allow cookiecutter to be executable through `python -m cookiecutter`."""

import sys

from cookiecutter.cli import cache, main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == 'cache':
        sys.argv.pop(1)
        cache(prog_name="cookiecutter cache")
    else:
        main(prog_name="cookiecutter")
