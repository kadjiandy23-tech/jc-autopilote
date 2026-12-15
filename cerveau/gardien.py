"""Gardien : lancé à la fin de chaque fabrication / analyse (et utilisable partout). Si la veille de publication
ne tourne plus (fin prévue dépassée de 15 min et aucun passage en cours), il la relance. Ainsi chaque partie du
système surveille les autres : aucune panne ne reste plus de quelques heures sans réparation."""
import os
import subprocess
from datetime import datetime, timedelta

import etat
import publication
import surveillance


def main():
    if not (os.environ.get("CI") and os.environ.get("GITHUB_TOKEN")):
        return
    subprocess.run(["git", "pull", "-q", "--rebase", "-X", "theirs"], cwd=etat.RACINE, capture_output=True)
    v = etat.lire("veille.json", {})
    fin = v.get("fin_prevue")
    if fin and datetime.fromisoformat(fin) + timedelta(minutes=15) > etat.maintenant():
        print("Veille en vie jusqu'à", fin); return
    runs = surveillance._api("actions/workflows/publication.yml/runs?per_page=5").get("workflow_runs", [])
    if any(r["status"] != "completed" for r in runs):
        print("Un passage de publication est déjà en cours ou en attente."); return
    publication.lancer_workflow("publication.yml")
    etat.journal("Gardien : la veille de publication était arrêtée, elle a été relancée", "alerte")
    etat.enregistrer("Gardien : veille relancée")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Gardien :", e)
