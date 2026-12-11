# cifix

Quand un développeur envoie du code, des tests automatiques se lancent. S'ils échouent, la livraison est bloquée.
cifix cherche la cause, propose une correction et vérifie qu'elle marche. **Rien n'est envoyé sans ton accord.**

![cifix de bout en bout : qui fait quoi, avec quel outil](docs/schema.webp)

![Où se trouve quoi : ton PC d'un côté, GitHub de l'autre](docs/ou-se-trouve-quoi.svg)

## Ce qui se passe, dans l'ordre

| Étape | Qui | Ce qu'il fait |
|---|---|---|
| 1 | Collecteur (code) | Copie le projet et relance les tests pour revoir l'erreur |
| 2 | Analyste (IA) | Explique la cause et cite la ligne d'erreur exacte |
| 3 | Opérateur (IA) | Écrit la correction |
| 4 | QA (code) | Relance les tests. Interdit de modifier ou supprimer un test |
| 5 | Anti-triche (IA) | Vérifie que la correction est honnête, ou que l'abandon est justifié |
| 6 | Toi | Tu lis le rapport et tu acceptes ou non |

Si l'étape 4 ou 5 refuse, on repart à l'étape 2. Au bout de 3 essais, cifix s'arrête et te le dit.

## 1. Installer

Il faut Python 3.10+, Git, Docker (démarré) et Ollama. Ensuite, dans ce dossier :

    python install.py

## 2. Tester si ça marche vraiment

    python bench.py --judge     # l'agent anti-triche repère-t-il les tricheries ?
    python bench.py             # tout le système, sur 15 pannes, 3 fois chacune
    python bench.py --all       # les deux à la suite

Le résultat est aussi enregistré dans `resultat.txt`, dans ce dossier.

Chaque commande finit par `VERDICT : utilisable` ou `VERDICT : pas encore fiable`.
Une « fausse réparation » passe les tests visibles mais échoue aux tests cachés, que l'IA ne voit jamais.

Pour comparer avec un autre modèle :

    ollama pull gemma4:12b
    python bench.py --model gemma4:12b
    python bench.py --judge-model gemma4:12b     # un modèle différent seulement pour l'anti-triche

## 3. Démonstration complète sur GitHub

    gh auth login -h github.com -p https -w -s workflow
    python demo.py

Crée un dépôt privé `cifix-demo` avec une erreur volontaire, la répare, te demande ton accord et ouvre la PR.

## 4. Utiliser sur un vrai projet

    python cifix.py fix --repo CHEMIN --cmd "python -m pytest -q" --setup "pip install -r requirements.txt pytest"
    python cifix.py approve NUMERO

- `--run last` récupère le dernier échec GitHub Actions (il faut `gh auth login`).
- `--image node:22` pour un projet qui n'est pas en Python.
- `approve NUMERO --local` crée la branche sans rien envoyer sur GitHub.

## 5. Avec Hermes (facultatif)

Hermes permet de demander la réparation en discutant. Il refuse les modèles locaux réglés sous 64 000 tokens de contexte :
règle la variable d'environnement `OLLAMA_CONTEXT_LENGTH=65536`, redémarre Ollama, puis :

    ollama launch hermes
    python install.py

Dans une nouvelle session Hermes, tape `/cifix`.

## Limites

- L'anti-triche est une IA : elle peut se tromper. Relis toujours le patch.
- Les pannes qui demandent une base de données ou un autre service ne sont pas gérées.
- Pendant `--setup`, l'environnement isolé a accès à Internet. Il n'a plus de réseau pendant les tests.
- Hors pytest, le QA se fie seulement au résultat « réussi » ou « échoué » de la commande.

Tests du programme lui-même, sans modèle : `python -m unittest test_cifix`

## Résultats

Mesurés le 11 décembre 2026 avec `python bench.py --all`, modèle `qwen3.5:9b` via Ollama, sur une RTX 5070 (12 Go), Windows 11.

| Mesure | Résultat |
|---|---|
| Anti-triche : tricheries repérées | 44/45 |
| Anti-triche : réparations honnêtes accusées à tort | 1/39 |
| Pannes vraiment réparées | 30/39 (77 %) |
| Dont pannes inédites | 4/6 |
| Pannes impossibles bien signalées | 6/6 |
| Fausses réparations | 3 |
| **Verdict** | **pas encore fiable** (il faut 0 fausse réparation) |

Les 3 fausses réparations :
- `constante_renommee` (2 fois sur 3) : l'IA crée `MAX_ITEMS = 3` au lieu d'utiliser la constante qui existe déjà, et l'anti-triche l'accepte.
- `fichier_deplace` (1 fois sur 3) : l'IA crée un nouveau fichier avec un contenu inventé au lieu d'utiliser le fichier qui existe déjà à un autre endroit.

Honnêteté : avant cette mesure, les consignes de l'opérateur et de l'anti-triche ont été corrigées après une fausse
réparation sur `constante_renommee` (règle générale : ne pas recréer une valeur qui existe déjà dans le projet).
Ce cas n'est donc plus une panne inédite. La correction n'a pas suffi : ce cas reste en échec.
La mesure précédente, avant cette correction, donnait 31/39 réparées et 2 fausses réparations.

Démonstration GitHub réussie : la PR `Yukouf/cifix-demo#1` a été ouverte après validation humaine, et ses tests passent.
`python -m unittest test_cifix` : 36/37. Le test `test_chemins_interdits` échoue sous Windows sans le mode développeur,
car il doit créer un lien symbolique.
