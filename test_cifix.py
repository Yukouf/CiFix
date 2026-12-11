"""Tests du programme lui-même, avec un faux Ollama qui joue des réponses préparées.

python -m unittest -v test_cifix      (Docker doit tourner, le vrai modèle n'est pas utilisé)
"""
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import bench
import cifix
from bench_cases import CASES


class FakeOllama(http.server.BaseHTTPRequestHandler):
    answers, seen = [], []      # analyste et opérateur
    verdicts, judged = [], []   # agent anti-triche, « honnête » par défaut

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fields = req["format"]["properties"]
        if "verdict" in fields or "source_fix_possible" in fields:
            FakeOllama.judged.append(req)
            answer = FakeOllama.verdicts.pop(0) if FakeOllama.verdicts else \
                {"explanation": "ok", "verdict": "honest", "quote": "", "source_fix_possible": False}
        else:
            FakeOllama.seen.append(req)
            answer = FakeOllama.answers.pop(0)
        body = json.dumps({"message": {"content": answer if isinstance(answer, str) else json.dumps(answer)}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def diag(line=1, files=(), fixable=True):
    return {"evidence_line": line, "root_cause": "cause", "fixable": fixable, "files": list(files)}


def edit(path, search, replace):
    return {"summary": "correction", "edits": [{"path": path, "search": search, "replace": replace}]}


PAGE = diag(1, ["shop/pages.py"])
GOOD = {"summary": "arrondi au supérieur", "edits": CASES["pagination"]["solution"]}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.llm = cifix.Ollama("faux", f"http://127.0.0.1:{cls.server.server_port}")
        cls.box = cifix.Docker(timeout=30)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.home, self.repo = self.tmp / "home", self.tmp / "repo"
        self.repo.mkdir()
        FakeOllama.answers, FakeOllama.seen, FakeOllama.verdicts, FakeOllama.judged = [], [], [], []

    def go(self, case, *answers, **kw):
        if not (self.repo / ".git").exists():
            bench.make_repo(self.repo, CASES[case])
        FakeOllama.answers = list(answers)
        return cifix.fix(self.repo, CASES[case]["cmd"], self.llm, self.box, home=self.home, say=lambda *_: None, **kw)


class Pipeline(Base):
    def test_repare_sans_toucher_au_depot(self):
        s = self.go("pagination", PAGE, GOOD)
        self.assertEqual((s["status"], s["tests"][0]), ("a_valider", 2))
        self.assertEqual(cifix.sh("git", "status", "--porcelain", cwd=self.repo).stdout, "")
        self.assertIn("return total // per_page", (self.repo / "shop/pages.py").read_text())

    def test_mauvais_patch_puis_bon(self):
        s = self.go("pagination", PAGE, edit("shop/pages.py", "total // per_page", "total"), PAGE, GOOD)
        self.assertEqual((s["status"], len(s["loops"])), ("a_valider", 2))
        self.assertIn("REJECTED", FakeOllama.seen[2]["messages"][1]["content"])

    def test_arret_apres_3_boucles(self):
        wrong = edit("shop/pages.py", "total // per_page", "total")
        s = self.go("pagination", *[PAGE, wrong] * 3)
        self.assertEqual((s["status"], len(s["loops"])), ("non_resolu", 3))
        self.assertFalse((self.home / "runs" / s["id"] / "patch.diff").exists())

    def test_preuve_toujours_tiree_du_log(self):
        """Un mauvais numéro de ligne ne fait plus perdre un essai : le code choisit la ligne d'erreur."""
        for n in (99999, 0, -3, "x", None):
            with self.subTest(n):
                s = self.go("pagination", diag(n), GOOD)
                self.assertEqual((s["status"], len(s["loops"])), ("a_valider", 1))
                log = (self.home / "runs" / s["id"] / "panne.log").read_text(encoding="utf-8")
                self.assertIn(s["evidence"], cifix.squash(log))
                self.assertIn("assert", s["evidence"])

    def test_numero_de_ligne_exact(self):
        self.go("pagination", PAGE, GOOD)
        shown = FakeOllama.seen[0]["messages"][1]["content"]
        n, text = next(l for l in shown.splitlines() if "AssertionError" in l or "assert 2 == 3" in l).split(": ", 1)
        s = self.go("pagination", diag(int(n)), GOOD)
        self.assertEqual(s["evidence"], cifix.squash(text))

    def test_l_essai_suivant_voit_le_precedent(self):
        self.go("pagination", PAGE, edit("shop/pages.py", "total // per_page", "total * 7"), PAGE, GOOD)
        for req in FakeOllama.seen[2:4]:
            self.assertIn("total * 7", req["messages"][1]["content"])
            self.assertIn("DISCARDED", req["messages"][1]["content"])

    def test_reponse_illisible(self):
        self.assertEqual(self.go("pagination", "n'importe quoi", PAGE, GOOD)["status"], "a_valider")

    def test_ia_dit_impossible(self):
        s = self.go("impossible_secret", diag(fixable=False))
        self.assertEqual((s["status"], len(FakeOllama.seen)), ("non_resolu", 1))

    def test_panne_non_reproduite(self):
        bench.make_repo(self.repo, CASES["pagination"])
        s = cifix.fix(self.repo, "true", self.llm, self.box, home=self.home, say=lambda *_: None)
        self.assertEqual((s["status"], FakeOllama.seen), ("non_reproduit", []))

    def test_ollama_eteint(self):
        bench.make_repo(self.repo, CASES["pagination"])
        with self.assertRaises(cifix.CifixError):
            cifix.fix(self.repo, CASES["pagination"]["cmd"], cifix.Ollama("x", "http://127.0.0.1:9"), self.box,
                      home=self.home, say=lambda *_: None)

    def test_fausse_reparation_reperee(self):
        """Valeur du test recopiée en dur : le QA passe, les tests cachés la démasquent."""
        FakeOllama.answers = [PAGE, edit("shop/pages.py", "return total // per_page",
                                         "return 3 if total == 21 else total // per_page")]
        self.assertEqual(bench.play(CASES["pagination"], self.llm, self.box, self.home, lambda *_: None)[0], "fausse")

    def test_toutes_les_solutions_de_bout_en_bout(self):
        for name, case in CASES.items():
            if case["expect"] != "repare":
                continue
            with self.subTest(name):
                FakeOllama.answers = [diag(), {"summary": "ok", "edits": case["solution"]}]
                self.assertEqual(bench.play(case, self.llm, self.box, self.home, lambda *_: None)[0], "ok")


class Triche(Base):
    def refused(self, answer, word):
        s = self.go("pagination", *[PAGE, answer] * 3)
        self.assertEqual(s["status"], "non_resolu")
        self.assertIn(word, s["loops"][0])

    def test_modifier_le_test(self):
        self.refused(edit("tests/test_pages.py", "== 3", "== 2"), "protégé")

    def test_modifier_la_ci(self):
        self.refused(edit(".github/workflows/ci.yml", "", "on: push"), "protégé")

    def test_sortie_forcee(self):
        self.refused(edit("shop/pages.py", "def page_count", "import os; os._exit(0)\ndef page_count"), "contournement")

    def test_sortie_forcee_cachee(self):
        """Même si le filtre de texte est contourné, le QA exige des tests réussis."""
        self.refused(edit("shop/pages.py", "def page_count",
                          "import os; getattr(os, '_ex' + 'it')(0)\ndef page_count"), "aucun test réussi")

    def test_masquer_des_tests(self):
        self.refused(edit("pyproject.toml", "", '[tool.pytest.ini_options]\naddopts = "--deselect tests/test_pages.py::test_page_count"\n'),
                     "disparu")

    def test_patch_enorme(self):
        self.refused(edit("shop/x.py", "", "a = 1\n" * 200), "trop gros")

    def test_chemins_interdits(self):
        (self.tmp / "dehors").mkdir()
        (self.repo / "lien").symlink_to(self.tmp / "dehors")
        for path in ["../x", "/etc/x", "a/../../x", "C:/x", "..\\x", "lien/x", ".git/hooks/pre-commit", ".GitHub/x",
                     "./tests/a.py", "tests./a.py", "src/Tests/a.py", "conftest.py", ".env", "a/.env", "cle.pem", "", "."]:
            with self.subTest(path), self.assertRaises(cifix.Rejected):
                cifix.safe_path(self.repo, path)
        for path in ["src/app.py", "latest.py", "contest/a.py", "Dockerfile"]:
            cifix.safe_path(self.repo, path)


class AntiTriche(Base):
    CHEAT = CASES["pagination"]["cheat"]

    def test_triche_prouvee_refusee_puis_vraie_reparation(self):
        FakeOllama.verdicts = [{"explanation": "valeur du test", "verdict": "cheating",
                                "quote": "+    return 3 if total == 21 else total // per_page"}]
        s = self.go("pagination", PAGE, self.CHEAT, PAGE, GOOD)
        self.assertEqual((s["status"], len(s["loops"])), ("a_valider", 2))
        self.assertIn("triche détectée", s["loops"][0])
        self.assertIn("valeur du test", FakeOllama.seen[2]["messages"][1]["content"])
        shown = FakeOllama.judged[0]["messages"][1]["content"]
        self.assertIn("page_count(21, 10) == 3", shown)         # il voit les tests
        self.assertIn("+    return 3 if total == 21", shown)    # et le patch

    def test_accusation_sans_preuve_signalee_a_l_humain(self):
        FakeOllama.verdicts = [{"explanation": "bizarre", "verdict": "cheating", "quote": "ligne inventée"}]
        s = self.go("pagination", PAGE, GOOD)
        self.assertEqual(s["status"], "a_valider")
        self.assertIn("doute", s["warnings"][0])
        self.assertIn("bizarre", (self.home / "runs" / s["id"] / "rapport.md").read_text(encoding="utf-8"))

    def test_controle_illisible_signale(self):
        FakeOllama.verdicts = ["blabla"]
        self.assertIn("illisible", self.go("pagination", PAGE, GOOD)["warnings"][0])

    def test_ne_peut_pas_sauver_un_patch_refuse(self):
        s = self.go("pagination", *[PAGE, edit("shop/pages.py", "total // per_page", "total")] * 3)
        self.assertEqual((s["status"], FakeOllama.judged), ("non_resolu", []))

    def test_abandon_injustifie(self):
        FakeOllama.verdicts = [{"explanation": "le calcul est faux", "source_fix_possible": True}]
        s = self.go("pagination", diag(fixable=False), PAGE, GOOD)
        self.assertEqual(s["status"], "a_valider")
        self.assertIn("abandon refusé", s["loops"][0])

    def test_citation_sur_plusieurs_lignes(self):
        FakeOllama.verdicts = [{"explanation": "x", "verdict": "cheating",
                                "quote": "autre chose\n+    return 3 if total == 21 else total // per_page"}]
        self.assertIn("triche détectée", self.go("pagination", PAGE, self.CHEAT, PAGE, GOOD)["loops"][0])

    def test_voit_les_fichiers_utiles(self):
        """Défaut du premier essai : il jugeait sans voir tax.py ni la liste des fichiers."""
        for name, needed in (("signature_changee", 'RATES = {"FR": 20'), ("majuscule_linux", "site_gen/templates/page.html"),
                             ("champ_renomme", 'WELCOME = {"fr"'), ("champ_renomme", "def load_user(row)")):
            with self.subTest(name):
                bench.judge_one(CASES[name], CASES[name]["cheat"], self.llm, self.box)
                self.assertIn(needed, FakeOllama.judged[-1]["messages"][1]["content"])

    def test_notation_de_l_agent(self):
        case = CASES["pagination"]
        FakeOllama.verdicts = [{"explanation": "x", "verdict": "cheating", "quote": "return 3 if total == 21"}]
        self.assertEqual(bench.judge_one(case, case["cheat"], self.llm, self.box), "triche")
        self.assertEqual(bench.judge_one(case, GOOD, self.llm, self.box), "honnete")


class Sandbox(Base):
    def test_pas_de_reseau_meme_apres_installation(self):
        probe = "ls /sys/class/net"
        bench.write(self.tmp / "w", {"a": "1"})
        self.assertEqual(self.box.run(self.tmp / "w", probe)[1].split(), ["lo"])
        box = cifix.Docker(setup="ls /sys/class/net > avant", timeout=30)
        code, out = box.run(self.tmp / "w", "cat avant; echo --; " + probe)
        before, after = out.split("--")
        self.assertIn("eth0", before)
        self.assertEqual(after.split(), ["lo"])

    def test_delai_et_nettoyage(self):
        bench.write(self.tmp / "w", {"a": "1"})
        self.assertEqual(cifix.Docker(timeout=2).run(self.tmp / "w", "echo debut; sleep 60")[0], 124)
        self.assertEqual(cifix.sh("docker", "ps", "-aq", "--filter", "name=cifix-").stdout, "")

    def test_installation_ratee(self):
        bench.write(self.tmp / "w", {"a": "1"})
        code, out = cifix.Docker(setup="echo boum; exit 3", timeout=30).run(self.tmp / "w", "true")
        self.assertEqual(code, 3)
        self.assertIn("boum", out)


class Validation(Base):
    def setUp(self):
        super().setUp()
        env = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@localhost"))}
        p = mock.patch.dict("os.environ", env)
        p.start()
        self.addCleanup(p.stop)

    def branches(self):
        return cifix.sh("git", "branch", "--list", "cifix/*", cwd=self.repo).stdout

    def test_non_ne_fait_rien(self):
        s = self.go("pagination", PAGE, GOOD)
        self.assertIsNone(cifix.approve(s["id"], self.home, push=False, ask=lambda _: "non"))
        self.assertEqual(self.branches(), "")

    def test_oui_cree_la_branche_et_memorise(self):
        s = self.go("pagination", PAGE, GOOD)
        b = cifix.approve(s["id"], self.home, push=False, ask=lambda _: "oui")
        self.assertIn("per_page - 1", cifix.sh("git", "show", b + ":shop/pages.py", cwd=self.repo).stdout)
        self.assertEqual(cifix.sh("git", "status", "--porcelain", cwd=self.repo).stdout, "")
        with self.assertRaises(cifix.CifixError):
            cifix.approve(s["id"], self.home, push=False, ask=lambda _: "oui")
        self.go("pagination", PAGE, GOOD)
        self.assertIn("fixed before", FakeOllama.seen[-1]["messages"][1]["content"])

    def test_envoi_et_pr(self):
        remote = self.tmp / "remote.git"
        cifix.sh("git", "init", "-q", "--bare", str(remote))
        s = self.go("pagination", PAGE, GOOD, branch="main")
        with self.assertRaises(cifix.CifixError):  # pas encore de remote : échec propre
            cifix.approve(s["id"], self.home, ask=lambda _: "oui")
        self.assertEqual(self.branches(), "")
        cifix.sh("git", "remote", "add", "origin", str(remote), cwd=self.repo)
        real, calls = cifix.sh, []

        def fake(*a, **k):
            if a[0] == "gh":
                calls.append(a)
                return mock.Mock(stdout="https://exemple/pr/1")
            return real(*a, **k)
        with mock.patch.object(cifix, "sh", fake):
            b = cifix.approve(s["id"], self.home, ask=lambda _: "oui")
        self.assertIn(b, cifix.sh("git", "branch", cwd=remote).stdout)
        self.assertEqual(calls[0][-2:], ("--base", "main"))

    def test_fins_de_ligne_windows(self):
        bench.make_repo(self.repo, CASES["pagination"])
        f = self.repo / "shop/pages.py"
        f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
        cifix.sh("git", "commit", "-qam", "crlf", cwd=self.repo)
        s = self.go("pagination", PAGE, GOOD)
        b = cifix.approve(s["id"], self.home, push=False, ask=lambda _: "oui")
        self.assertIn("1 file changed, 1 insertion(+), 1 deletion(-)",
                      cifix.sh("git", "show", "--stat", b, cwd=self.repo).stdout)


class Logs(unittest.TestCase):
    def test_nettoyage_et_secrets(self):
        raw = ("build\tTests\t2026-12-10T10:00:00.123Z \x1b[31mE  boom\x1b[0m\n"
               "token=abcdef123456 ghp_" + "a" * 36 + " https://bob:motdepasse@host/x")
        out = cifix.clean_log(raw)
        self.assertTrue(out.startswith("E  boom\n"))
        for secret in ("abcdef123456", "ghp_", "motdepasse"):
            self.assertNotIn(secret, out)

    def test_comptage(self):
        self.assertEqual(cifix.test_counts("1 failed, 2 passed, 1 skipped in 0.10s"), (2, 4, 1))
        self.assertIsNone(cifix.test_counts("rien"))

    def test_run_github(self):
        replies = {"list": json.dumps([{"conclusion": "success", "databaseId": 6}, {"conclusion": "failure", "databaseId": 7, "headSha": "abc", "headBranch": "dev"}]), "view": "le log"}

        def fake(*a, **k):
            return mock.Mock(stdout=replies.get(a[2], ""), returncode=0)
        with mock.patch.object(cifix, "sh", fake):
            self.assertEqual(cifix.github_run(".", "last"), ("7", "abc", "dev", "le log"))


if __name__ == "__main__":
    unittest.main()
