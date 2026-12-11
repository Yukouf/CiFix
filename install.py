#!/usr/bin/env python3
"""Installe tout ce qu'il faut. À relancer sans risque."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = os.environ.get("CIFIX_MODEL", "qwen3.5:9b")


def step(title, *cmd):
    print(f"\n== {title}", flush=True)
    if subprocess.run(cmd, cwd=HERE).returncode:
        sys.exit(f"ÉCHEC à l'étape « {title} ». Corrige puis relance install.py.")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.version_info < (3, 10):
        sys.exit("Il faut Python 3.10 ou plus récent.")
    missing = [t for t in ("git", "docker", "ollama") if not shutil.which(t)]
    if missing:
        sys.exit("À installer d'abord : " + ", ".join(missing))
    if subprocess.run(["docker", "info"], capture_output=True).returncode:
        sys.exit("Docker est installé mais pas démarré. Lance-le, puis recommence.")
    if not shutil.which("gh"):
        print("Note : « gh » est absent. Il ne sert que pour lire GitHub et ouvrir les PR.")
    step(f"Téléchargement du modèle {MODEL}", "ollama", "pull", MODEL)
    step("Création de l'environnement isolé", "docker", "build", "-q", "-t", "cifix-python", ".")
    step("Vérification des pannes de test", sys.executable, "bench.py", "--check")
    if os.environ.get("HERMES_HOME"):
        home = Path(os.environ["HERMES_HOME"])
    elif os.name == "nt":
        home = Path(os.environ["LOCALAPPDATA"]) / "hermes"
    else:
        home = Path.home() / ".hermes"
    if home.is_dir():
        dest = home / "skills" / "cifix"
        dest.mkdir(parents=True, exist_ok=True)
        call = f'"{Path(sys.executable).as_posix()}" "{(HERE / "cifix.py").as_posix()}"'
        text = (HERE / "hermes" / "SKILL.md").read_text(encoding="utf-8").replace("{{CIFIX}}", call)
        (dest / "SKILL.md").write_text(text, encoding="utf-8")
        print(f"\nCommande /cifix ajoutée à Hermes ({dest}).")
    else:
        print("\nHermes n'est pas installé : ce n'est pas bloquant. Relance install.py après l'avoir installé.")
    print("\nTout est prêt. Étape suivante : python bench.py --judge")


if __name__ == "__main__":
    main()
