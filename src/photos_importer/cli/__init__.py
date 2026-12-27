"""Commandes console de photos-importer."""

import argparse
from datetime import date, datetime


def parse_date_limite(brute: str) -> date:
    """Convertit une date limite YYYY-MM-DD pour argparse."""
    try:
        return datetime.strptime(brute, "%Y-%m-%d").date()
    except ValueError as e:
        raise argparse.ArgumentTypeError("format de date attendu : YYYY-MM-DD") from e
