#!/usr/bin/env python3
"""Vérifie la fraîcheur des sources Weather Desk et sort en échec si une
source est périmée — à crontab/launchd pour une surveillance continue
(PLAN.md P4, non fait jusqu'ici : les alertes existantes dans ui.py ne se
déclenchent que si un utilisateur a l'app ouverte).

Usage :
    uv run python scripts/check_freshness.py
    uv run python scripts/check_freshness.py --max-age-ifs-minutes 420 \
        --max-age-wave-minutes 900 --max-age-satellite-minutes 30

Sortie 0 si tout est frais, 1 si au moins une source est périmée ou
inaccessible (message explicite sur stderr dans ce cas — jamais un succès
silencieux). Ne touche à aucun état partagé (lecture seule).
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from weather_desk.data import DATA, parse_time


def _age_minutes(stamp: datetime) -> float:
    return (datetime.now(UTC) - stamp).total_seconds() / 60


def check_ifs(max_age_minutes: float) -> str | None:
    """Retourne un message d'anomalie, ou None si le run IFS est frais.

    Un run IFS récent peut légitimement avoir plusieurs heures de retard de
    publication (latence fournisseur habituelle ~5h) ; au-delà du seuil,
    c'est soit un vrai retard fournisseur soit une panne de notre côté — les
    deux méritent une alerte, qu'on ne distingue pas ici.
    """
    run = parse_time(DATA.latest_run())
    age = _age_minutes(run)
    if age > max_age_minutes:
        return (
            f"IFS atmosphérique : dernier run {run.isoformat()} "
            f"vieux de {age:.0f} min (seuil {max_age_minutes:.0f})"
        )
    return None


def check_wave(max_age_minutes: float) -> str | None:
    """Idem pour la houle — seuil plus large car le flux ne tourne qu'à 00/12 UTC."""
    run = parse_time(DATA.latest_wave_run())
    age = _age_minutes(run)
    if age > max_age_minutes:
        return (
            f"Houle : dernier run {run.isoformat()} "
            f"vieux de {age:.0f} min (seuil {max_age_minutes:.0f})"
        )
    return None


def check_satellite(max_age_minutes: float) -> str | None:
    products = DATA.satellite_catalogue()
    if not products:
        return "Satellite : catalogue EUMETSAT vide ou injoignable"
    latest = max(stamp for product in products for stamp in product.times)
    age = _age_minutes(
        parse_time(latest.replace("Z", "+00:00") if latest.endswith("Z") else latest)
    )
    if age > max_age_minutes:
        return (
            f"Satellite : dernière image {latest} "
            f"vieille de {age:.0f} min (seuil {max_age_minutes:.0f})"
        )
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-age-ifs-minutes", type=float, default=420.0)
    parser.add_argument("--max-age-wave-minutes", type=float, default=900.0)
    parser.add_argument("--max-age-satellite-minutes", type=float, default=30.0)
    args = parser.parse_args(argv)

    problems: list[str] = []
    for label, check, max_age in (
        ("IFS", check_ifs, args.max_age_ifs_minutes),
        ("houle", check_wave, args.max_age_wave_minutes),
        ("satellite", check_satellite, args.max_age_satellite_minutes),
    ):
        try:
            issue = check(max_age)
        except Exception as exc:  # noqa: BLE001 — une source injoignable EST l'alerte
            issue = f"{label} : vérification en échec ({exc!r})"
        if issue:
            problems.append(issue)

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1

    print("OK — toutes les sources sont fraîches.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
