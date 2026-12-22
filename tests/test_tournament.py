import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/eql/scripts"))
import eql
import research
import tournament


class TournamentCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"EQL_MODEL": ""}))
        self.models = {"local:latest": "a", "ref:latest": "b", "critic:latest": "c"}
        self.enterContext(patch.object(research, "available_models", return_value=self.models))
        self.enterContext(
            patch.object(research, "local_api", side_effect=AssertionError("network"))
        )
        self.agent = self.enterContext(patch.object(research, "generate", side_effect=self.reply))
        self.db = Path("study.sqlite")
        self.witnesses = {"T1": "n=10", "T2": "n=11", "T3": "none"}
        self.inputs = []
        self.fail = False

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", ["eql", *map(str, args)]), redirect_stdout(out):
            eql.main()
        return json.loads(out.getvalue()) if "--json" in args else out.getvalue()

    def investigate(self, *options, question="∀ n : Nat, n * n ≤ 100"):
        return self.cli(
            "investigate",
            question,
            "--database",
            self.db,
            "--parallel",
            "1",
            "--model",
            "local",
            "--json",
            *options,
        )

    def reply(self, stage, model, messages, config, *, choices=None):
        context = json.loads(messages[1]["content"])
        self.inputs.append((stage, model, context))
        team = context.get("team")
        if stage == "research":
            result = {"candidate": f"draft {team}", "argument": "argument", "next_test": "try"}
        elif stage == "entry":
            if self.fail and team == "T2":
                raise TimeoutError()
            test = choices[1][0] if choices else self.witnesses[team]
            result = {
                "candidate": f"submission {team}",
                "argument": "argument",
                "test": test,
                "next_test": "retry",
            }
        elif stage == "review":
            result = {
                "decision": "challenged" if team == "T1" else "plausible",
                "critique": f"peer {team}",
                "next_test": "test",
            }
        elif stage == "red_team":
            result = {
                "decision": "objection",
                "critique": "concern",
                "witness": "none",
                "next_test": "test",
            }
        else:
            result = {"answer": "T1 wins", "limitations": "none", "next_test": "verify"}
        return result, {"prompt_eval_count": 101, "eval_count": 9}


class TournamentTests(TournamentCase):
    def test_isolated_submissions_ring_review_and_evidence_only_advancement(self):
        data = self.investigate(
            "--tournament", "--max-calls", "10", "--review-model", "ref", "--usage", "full"
        )
        self.assertEqual(data["state"], "complete")
        self.assertEqual(
            [s for s, _, _ in self.inputs],
            ["research"] * 3 + ["entry"] * 3 + ["review"] * 3 + ["synthesis"],
        )
        for i in range(3):
            self.assertNotIn("draft", str(self.inputs[i][2]))
            _, model, entry = self.inputs[i + 3]
            self.assertEqual(model, "ref")
            self.assertEqual(entry["own_draft"]["candidate"], f"draft T{i + 1}")
            self.assertNotIn("submission", str(entry))
            rival = self.inputs[i + 6][2]
            self.assertEqual(rival["rival_entry"]["candidate"], f"submission T{(i + 1) % 3 + 1}")
            self.assertNotIn("peer", str(rival))
        board = data["tournament"]
        self.assertEqual(board["advanced"], ["T2"])
        self.assertEqual(board["teams"][1]["check"]["left"], 121)
        self.assertEqual(board["teams"][1]["review"], "challenged")
        self.assertEqual(board["teams"][0]["result"], "holds at input")
        self.assertNotIn("submission T1", str(self.inputs[-1]))
        self.assertIn("peer T2", str(self.inputs[-1]))
        self.assertEqual(self.inputs[-1][2]["finalists"][0]["id"], "T2")
        self.assertIn("Advanced · T2", self.cli(self.db, "report"))
        self.cli(self.db, "export", "archive")
        self.assertIn("submission T2", Path("archive/report.md").read_text())
        self.cli(self.db, "rate", "B2", "5", "--note", "useful")
        detail = self.cli(self.db, "agent", "B2", "--json")["agents"][0]
        self.assertEqual(detail["team"], "T2")
        self.assertEqual(detail["ratings"][0]["score"], 5)
        self.assertEqual(detail["review_decision"], "challenged")
        self.assertEqual(
            self.cli(self.db, "agent", "R3", "--json")["agents"][0]["challenges"], "T1"
        )
        self.assertEqual(len(self.cli(self.db, "logs", "--agent", "B1", "--json")["events"]), 2)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM evidence").fetchone()[0], 0)

    def test_preview_and_shared_budget_with_frozen_adaptive_roles_and_red_team(self):
        flags = [
            "--swarm",
            "adaptive",
            "--tournament",
            "3",
            "--red-team",
            "light",
            "--max-calls",
            "11",
            "--red-team-model",
            "critic",
        ]
        plan = self.investigate(*flags, "--plan")
        self.assertFalse(self.db.exists())
        self.assertEqual(plan["required_calls"], 11)
        self.agent.assert_not_called()
        partial = self.investigate(*flags, "--steps", "7")
        self.assertEqual(partial["memory"]["roles"], plan["roles"])
        self.assertEqual(partial["tournament"]["advanced"], [])
        self.assertEqual(partial["state"], "paused")
        self.models["critic:latest"] = "different"
        with self.assertRaises(SystemExit):
            self.cli(self.db, "resume")
        self.models["critic:latest"] = "c"
        final = self.cli(self.db, "resume", "--json")
        self.assertEqual(final["attempts"][:7], partial["attempts"])
        self.assertEqual(final["state"], "complete")
        self.assertEqual(self.inputs[-2][1], "critic")
        self.assertIn("submission T3", str(self.inputs[-2][2]))
        self.assertNotIn("peer T1", str(self.inputs[-2][2]))
        self.assertIn("concern", str(self.inputs[-1]))
        before = self.db.read_bytes()
        summary = self.cli(self.db, "standings", "--json")
        self.assertEqual(summary["usage"]["calls"], 11)
        self.assertEqual([c["usage"]["calls"] for c in summary["costs"]], [3, 3, 3, 2])
        self.assertEqual(sum(c["usage"]["tokens"] for c in summary["costs"]), 1210)
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(final, self.cli(self.db, "resume", "--json"))
        self.assertEqual(self.agent.call_count, 11)

    def test_failures_debit_global_limit_and_resume_skips_saved_entries(self):
        self.fail = True
        with self.assertRaises(SystemExit):
            self.investigate("--tournament", "2", "--max-calls", "7")
        self.assertEqual(self.cli(self.db, "standings", "--json")["state"], "needs attention")
        self.fail = False
        with self.assertRaises(SystemExit):
            self.cli(self.db, "resume")
        board = self.cli(self.db, "standings", "--json")
        self.assertEqual(board["state"], "budget exhausted")
        self.assertEqual(board["usage"]["calls"], 7)
        self.assertEqual(board["usage"]["failed"], 1)
        self.assertEqual([s for s, _, _ in self.inputs].count("entry"), 3)
        self.assertNotIn("synthesis", [s for s, _, _ in self.inputs])

    def test_no_winner_on_unsupported_claim_or_arbitrary_review_agreement(self):
        result = self.investigate("--tournament", "2", question="What causes a bright blue sky?")
        self.assertEqual(result["tournament"]["status"], "unresolved")
        self.assertEqual(len(self.inputs[-1][2]["finalists"]), 2)
        self.assertIn("Advanced · none", self.cli(self.db, "standings"))
        plain = self.cli(self.db, "run", "--agents", "2", "--model", "local", "--json")
        self.assertNotIn("tournament", plain)
        self.assertEqual(plain["total"], 5)
        with self.assertRaises(SystemExit):
            self.cli(self.db, "standings")
        self.assertIn("unresolved", self.cli(self.db, "standings", "1"))

    def test_multiple_checked_entries_tie_and_invalid_input_never_runs(self):
        self.witnesses = {"T1": "n=11", "T2": "n=12", "T3": "n=__import__('os')"}
        result = self.investigate("--tournament")
        self.assertEqual(result["tournament"]["advanced"], ["T1", "T2"])
        self.assertEqual(result["tournament"]["teams"][2]["result"], "no valid witness")

    def test_prediction_round_hides_outcomes_and_replays_saved_tests(self):
        result = self.cli(
            "explore",
            ROOT / "examples/exploration.csv",
            "--output",
            "reading",
            "--tournament",
            "2",
            "--database",
            self.db,
            "--parallel",
            "1",
            "--json",
        )
        board = result["campaign"]["tournament"]
        self.assertEqual(board["advanced"], ["T1"])
        self.assertEqual(board["teams"][1]["result"], "challenges")
        self.assertEqual(board["teams"][0]["check"]["gain"], result["checks"][0]["gain"])
        self.assertNotIn("proxy", str(self.inputs[0][2]))
        for _, _, context in self.inputs[:-1]:
            self.assertNotIn("finding", str(context))
            self.assertNotIn("41.8232", str(context))
            self.assertNotIn("exploration.csv", str(context))
            self.assertNotIn("baseline_rmse", str(context))
        self.assertIn("41.8232", str(self.inputs[-1]))
        self.assertIn("99.3%", board["conclusion"])
        self.assertIn("fresh observations", self.inputs[-1][2]["computed_result"])
        self.assertIn("Unverified model commentary", self.cli(self.db, "status"))
        self.agent.reset_mock()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE evidence SET finding='incorrect' WHERE id=1")
        with self.assertRaises(SystemExit):
            self.cli(self.db, "run", "--tournament", "2")
        self.agent.assert_not_called()

    def test_different_holdouts_do_not_produce_a_spurious_ranking(self):
        roles = ["A", "B"]
        rules = {"mode": "prediction", "tests": {}}
        data = {"memory": {"roles": roles}, "settings": {"tournament": rules}, "attempts": []}
        for i, role in enumerate(roles, 1):
            ref = f"E{i}"
            rules["tests"][ref] = {
                "training": {"claim": role},
                "result": {"gain": i / 3, "group": i, "effect": "supports", "pairs": 8},
            }
            for stage, output in [("entry", {"test": ref}), ("review", {"decision": "plausible"})]:
                data["attempts"].append({"stage": stage, "role": role, "output": output})
        self.assertEqual(tournament.standings(data)["advanced"], ["T1", "T2"])
        rules["tests"]["E2"]["result"]["group"] = 1
        self.assertEqual(tournament.standings(data)["advanced"], ["T2"])

    def test_invalid_options_do_not_spend_or_create_notebook(self):
        for flags in [
            ["1"],
            ["6"],
            ["2", "--max-calls", "6"],
            ["2", "--swarm", "auto"],
            ["2", "--agents", "2"],
            ["3", "--red-team", "--max-calls", "12"],
        ]:
            with self.assertRaises(SystemExit):
                self.investigate("--tournament", *flags)
            self.assertFalse(self.db.exists())
        self.agent.assert_not_called()


class GenerationTests(TournamentCase):
    def series(self, *flags, question="∀ n : Nat, n * n ≤ 100"):
        return self.investigate(
            "--tournament", "2", "--generations", "3", *flags, question=question
        )

    def reply(self, stage, model, messages, config, *, choices=None):
        result, usage = super().reply(stage, model, messages, config, choices=choices)
        context = self.inputs[-1][2]
        n = context.get("evolution", {}).get("generation")
        if n and stage == "entry":
            team = context["team"]
            if not choices:
                result["test"] = {"T1": ["n=19", "n=4", "n=12"], "T2": ["n=3", "n=11", "n=30"]}[
                    team
                ][n - 1]
            result["candidate"] = f"G{n} submission {team}"
        if n and stage == "review":
            result["critique"] = f"G{n} peer {context['team']}"
        return result, usage

    def test_improvement_lineage_and_final_objections_match_the_retained_round(self):
        final = self.series(
            "--swarm", "adaptive", "--red-team", "light", "--max-calls", "20", "--usage", "full"
        )
        self.assertEqual(final["state"], "complete")
        evo = final["tournament"]["evolution"]
        self.assertEqual(evo["stop"], "generation limit")
        self.assertEqual(evo["retained"], {"T1": 3, "T2": 2})
        self.assertEqual(evo["rounds"][1]["entries"][1]["strategy"], "G1-T1")
        self.assertEqual(evo["rounds"][2]["entries"][0]["parent"], "G1-T1")
        ctx = self.inputs[7][2]["evolution"]
        self.assertEqual(ctx["leading_strategy"]["entry"]["test"], "n=19")
        self.assertEqual(ctx["retained"]["objection"]["critique"], "G1 peer T1")
        self.assertNotIn("G2 submission", str(ctx))
        self.assertEqual(self.inputs[12][2]["evolution"]["last_attempt"]["entry"]["test"], "n=4")
        audit = self.inputs[-2][2]["proposals"]
        self.assertEqual([r["test"] for r in audit], ["n=12", "n=11"])
        synthesis = self.inputs[-1][2]
        self.assertEqual(synthesis["objections"]["T2"]["critique"], "G2 peer T1")
        self.assertEqual(synthesis["objections"]["T1"]["critique"], "G3 peer T2")
        self.assertEqual(final["usage_report"]["totals"]["calls"], 20)
        usage = self.cli(self.db, "standings", "--json")["generation_usage"]
        self.assertEqual([g["usage"]["calls"] for g in usage], [6, 6, 6])
        self.assertEqual(sum(g["usage"]["tokens"] for g in usage), 18 * 110)
        self.assertEqual(final["usage_report"]["retries"], 0)
        self.assertEqual(
            len({a["id"] for a in final["usage_report"]["campaigns"][0]["agents"]}), 20
        )
        self.assertIn("G3-T1", self.cli(self.db, "report"))
        self.cli(self.db, "rate", "G2-B2", "5", "--note", "good")
        self.assertEqual(
            self.cli(self.db, "agent", "G2-B2", "--json")["agents"][0]["ratings"][0]["score"], 5
        )
        self.assertEqual(self.cli(self.db, "agent", "G3-B2", "--json")["agents"][0]["ratings"], [])
        events = self.cli(self.db, "logs", "--agent", "G2-B2", "--json")["events"]
        self.assertEqual([e["event"] for e in events], ["started", "complete", "rated"])

    def test_patience_stops_on_stale_generation_and_keeps_final_synthesis(self):
        result = self.investigate("--tournament", "2", "--generations", "5", "--patience", "1")
        evo = result["tournament"]["evolution"]
        self.assertEqual(evo["stop"], "patience reached")
        self.assertEqual(evo["scheduled"], 3)
        self.assertEqual(result["total"], 19)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(self.inputs[-1][0], "synthesis")
        self.assertEqual(self.agent.call_count, 19)

    def test_stop_after_result_once_and_keep_shared_audit(self):
        partial = self.series("--stop-on-result", "--red-team", "--steps", "6")
        self.assertEqual(partial["state"], "paused")
        self.assertEqual(partial["tournament"]["evolution"]["stop"], "checked counterexample")
        final = self.cli(self.db, "resume", "--json")
        self.assertEqual(final["state"], "complete")
        self.assertEqual(final["total"], 10)
        self.assertEqual(final["attempts"][:6], partial["attempts"])
        self.assertEqual(
            [a["stage"] for a in final["attempts"][6:]], ["red_team"] * 3 + ["synthesis"]
        )
        self.assertEqual(self.cli(self.db, "resume", "--json"), final)
        self.assertEqual(self.agent.call_count, 10)

    def test_budget_preview_caps_tokens_and_resumes_inside_generation(self):
        opts = ["--tokens", "256", "--max-output-tokens", str(13 * 256 + 1)]
        plan = self.series(*opts, "--plan")
        self.assertEqual(plan["required_calls"], 13)
        self.assertFalse(self.db.exists())
        self.agent.assert_not_called()
        partial = self.series(*opts, "--steps", "9")
        self.assertEqual(partial["state"], "paused")
        self.assertEqual(partial["tournament"]["advanced"], [])
        self.assertEqual(partial["settings"]["max_calls"], 13)
        self.models["local:latest"] = "new"
        with self.assertRaises(SystemExit):
            self.cli(self.db, "resume")
        self.models["local:latest"] = "a"
        final = self.cli(self.db, "resume", "--json")
        self.assertEqual(final["attempts"][:9], partial["attempts"])
        self.assertEqual(final["state"], "complete")
        self.assertIn("budget", final["tournament"]["evolution"]["stop"])
        self.assertEqual(self.agent.call_count, 13)
        board = self.cli(self.db, "standings", "--json")
        self.assertEqual([c["usage"]["calls"] for c in board["costs"]], [6, 6, 1])

    def test_retry_charged_before_another_generation(self):
        self.fail = True
        with self.assertRaises(SystemExit):
            self.series("--max-calls", "13")
        self.fail = False
        final = self.cli(self.db, "resume", "--json", "--usage", "full")
        self.assertEqual(final["state"], "complete")
        self.assertEqual(final["usage_report"]["retries"], 1)
        self.assertEqual(final["usage_report"]["totals"]["calls"], 8)
        self.assertEqual(final["tournament"]["evolution"]["scheduled"], 1)
        self.assertEqual(final["attempts"][-1]["stage"], "synthesis")

    def test_dataset_selection_uses_training_only_across_generations(self):
        result = self.cli(
            "explore",
            ROOT / "examples/exploration.csv",
            "--database",
            self.db,
            "--output",
            "reading",
            "--tournament",
            "2",
            "--generations",
            "2",
            "--parallel",
            "1",
            "--json",
        )
        board = result["campaign"]["tournament"]
        for _, _, ctx in self.inputs[:-1]:
            for hidden in (
                "41.8232",
                "0.147847",
                "finding",
                "withheld pairs",
                "baseline_rmse",
            ):
                self.assertNotIn(hidden, str(ctx))
        self.assertIn("E1", self.inputs[7][2]["training"])
        self.assertIn("E2", self.inputs[7][2]["training"])
        self.assertEqual(
            board["evolution"]["rounds"][0]["entries"][1]["result"], "training nomination"
        )
        self.assertEqual(board["evolution"]["retained"], {"T1": 1, "T2": 2})
        self.assertEqual([t["assigned"] for t in board["teams"]], ["E1", "E1"])
        self.assertIn("0.147847", str(self.inputs[-1]))
        self.assertEqual(board["advanced"], ["T1", "T2"])
        self.assertEqual(self.cli(self.db, "standings", "--json")["usage"]["calls"], 13)

    def test_migration_preserves_ordinary_notebooks_and_unscored_rounds(self):
        base = self.investigate("--tournament", "2", question="What explains the color?")
        self.inputs.clear()
        result = self.cli(
            self.db, "run", "--tournament", "2", "--generations", "2", "--parallel", "1", "--json"
        )
        self.assertEqual(result["tournament"]["status"], "unresolved")
        self.assertIsNone(result["tournament"]["evolution"]["rounds"][1]["entries"][1]["strategy"])
        self.assertEqual(self.inputs[6][2]["evolution"]["retained"]["id"], "G1-T1")
        self.assertEqual(base, self.cli(self.db, "status", "1", "--json"))
        plain = self.cli(self.db, "run", "--model", "local", "--agents", "2", "--json")
        self.assertEqual(plain["total"], 5)
        self.assertNotIn("generation", plain["attempts"][0])

    def test_generation_flags_are_opt_in_and_validated_before_spend(self):
        for opts in [
            ["--generations", "2"],
            ["--tournament", "--patience", "1"],
            ["--stop-on-result"],
            ["--tournament", "--generations", "2", "--max-calls", "18"],
            ["--tournament", "--generations", "2", "--max-output-tokens", "500"],
            ["--tournament", "--generations", "2", "--patience", "3"],
        ]:
            with self.assertRaises(SystemExit):
                self.investigate(*opts)
            self.assertFalse(self.db.exists())
        with self.assertRaises(SystemExit):
            self.cli(
                "explore",
                ROOT / "examples/exploration.csv",
                "--generations",
                "2",
                "--database",
                self.db,
            )
        self.assertFalse(self.db.exists())
        self.agent.assert_not_called()
