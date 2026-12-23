"""Ridgeline quote approvals."""


def main() -> int:
    from .cli import main as cli_main  # imported here so that using one service stays light

    return cli_main()
