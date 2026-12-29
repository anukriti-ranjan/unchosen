"""Unchosen issue tracker."""
import sys

if sys.version_info[:2] not in ((3, 12), (3, 13)):
    raise SystemExit("Unchosen requires Python 3.12 or 3.13. From the checkout, run .venv/bin/python -m unchosen.")
