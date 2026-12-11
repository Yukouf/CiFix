#!/usr/bin/env python3
"""Démonstration complète sur GitHub, dans un dépôt privé créé pour ça.

1. crée le dépôt privé « cifix-demo » avec une erreur volontaire
2. attend que les tests automatiques échouent sur GitHub
3. lance cifix, qui cherche la réparation
4. te demande ton accord, puis ouvre la PR
5. attend que GitHub confirme que les tests passent
"""
import json
import shutil
import sys
import time
from pathlib import Path

import bench
import cifix
from bench_cases import CASES

NAME = "cifix-demo"
CMD = "python -m pytest -q"
WORKFLOW = """name: tests
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - run: pip install pytest
      - run: python -m pytest -q
"""


def gh(*args, cwd=None, check=True, timeout=300):
    return cifix.sh("gh", *args, cwd=cwd, check=check, timeout=timeout)


def wait(title, probe, minutes=6):
    print(title, end="", flush=True)
    end = time.time() + minutes * 60
    while time.time() < end:
        found = probe()
        if found:
            print(" fait.")
            return found
        print(".", end="", flush=True)
        time.sleep(5)
    raise cifix.CifixError(f"rien après {minutes} minutes, regarde l'onglet Actions du dépôt sur GitHub")


def finished(repo, *filters):
    def probe():
        runs = json.loads(gh("run", "list", "--limit", "1", *filters, "--json", "databaseId,status,conclusion,url", cwd=repo).stdout)
        return runs[0] if runs and runs[0]["status"] == "completed" else None
    return probe


def create(repo):
    user = json.loads(gh("api", "user").stdout)
    if gh("repo", "view", f"{user['login']}/{NAME}", check=False).returncode == 0:
        raise cifix.CifixError(f"le dépôt {user['login']}/{NAME} existe déjà sur GitHub. Supprime-le ou renomme-le, puis relance.")
    repo.mkdir(parents=True)
    bench.write(repo, {**CASES["pagination"]["repo"], ".github/workflows/tests.yml": WORKFLOW,
                       ".gitignore": "__pycache__/\n.pytest_cache/\n",
                       "README.md": "# cifix-demo\n\nDépôt de démonstration avec une erreur volontaire.\n"})
    cifix.sh("git", "init", "-q", "-b", "main", cwd=repo)
    for key, value in (("core.autocrlf", "false"), ("user.name", user["login"]),
                       ("user.email", f"{user['id']}+{user['login']}@users.noreply.github.com")):
        cifix.sh("git", "config", key, value, cwd=repo)
    cifix.sh("git", "add", "-A", cwd=repo)
    cifix.sh("git", "commit", "-q", "-m", "Projet de démonstration", cwd=repo)
    print(f"1. Création du dépôt privé {user['login']}/{NAME}")
    gh("repo", "create", NAME, "--private", "--source", ".", "--remote", "origin", "--push", cwd=repo)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if not sys.stdin.isatty():
        raise cifix.CifixError("demo.py se lance à la main, dans un terminal : c'est toi qui donnes ton accord")
    if not shutil.which("gh"):
        raise cifix.CifixError("il manque gh. Installe-le : winget install -e --id GitHub.cli")
    if gh("auth", "status", check=False).returncode:
        raise cifix.CifixError("connecte-toi d'abord : gh auth login -h github.com -p https -w -s workflow")
    repo = Path.home() / NAME
    if (repo / ".git").exists() and cifix.sh("git", "remote", "get-url", "origin", cwd=repo, check=False).returncode == 0:
        print(f"1. Le dépôt {NAME} existe déjà, je le réutilise")
    elif repo.exists():
        raise cifix.CifixError(f"le dossier {repo} existe déjà mais n'est pas complet. Supprime-le, puis relance.")
    else:
        create(repo)
    run = wait("2. Les tests tournent sur GitHub", finished(repo, "--branch", "main"))
    if run["conclusion"] != "failure":
        raise cifix.CifixError(f"les tests n'échouent pas comme prévu ({run['conclusion']}) : {run['url']}")
    print(f"   Échec confirmé : {run['url']}")
    print("3. cifix cherche la réparation")
    rid, sha, branch, log = cifix.github_run(repo, str(run["databaseId"]))
    state = cifix.fix(repo, CMD, cifix.Ollama(), cifix.Docker(), sha, log, rid, branch)
    if state["status"] != "a_valider":
        print("Pas de réparation cette fois. Relance la même commande pour réessayer.")
        return 2
    print("\n4. À toi de décider\n")
    fixed = cifix.approve(state["id"])
    if not fixed:
        return 0
    run = wait("5. GitHub vérifie la réparation", finished(repo, "--branch", fixed))
    good = run["conclusion"] == "success"
    print(f"   {'RÉUSSI : les tests passent sur GitHub' if good else 'Les tests échouent encore'} : {run['url']}")
    return 0 if good else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except cifix.CifixError as e:
        sys.exit(f"\nErreur : {e}")
