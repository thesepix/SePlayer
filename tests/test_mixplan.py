"""Mix-Pläne: Reihenfolge, Speichern, Namen."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from seplayer import mixplan
from seplayer.mixplan import Plan, Plans


class TestMixPlan(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="seplayer_mix_")
        self.addCleanup(shutil.rmtree, folder, True)
        p = mock.patch.dict(os.environ, {"SEPLAYER_CONFIG_DIR": folder})
        p.start()
        self.addCleanup(p.stop)

    def test_add_moves_what_is_already_there(self):
        plan = Plan(paths=list("abcd"))
        plan.add(["d"], 0)
        self.assertEqual(plan.paths, list("dabc"))
        plan.add(["d", "b"], 4)
        self.assertEqual(plan.paths, list("acdb"))
        plan.add(["x", "a"], 2)  # vor „d“
        self.assertEqual(plan.paths, list("cxadb"))
        plan.add(["y"])
        plan.remove(["c", "b"])
        self.assertEqual(plan.paths, list("xady"))
        self.assertIn("x", plan)

    def test_plans_survive_restart(self):
        plans = Plans()
        plans.current.add(["a", "b"])
        plans.new(Plan("Zwei", ["c"], "pl-1", ["tr-1"], ["Zwei", "c"]))
        self.assertEqual(len(Plans().plans), 2)
        self.assertEqual(Plans().current, plans.current)
        self.assertFalse(Plans().current.unsaved)
        plans.moved({"c": "d"})
        self.assertEqual((Plans().current.paths, Plans().current.unsaved), (["d"], False))
        plans.delete()
        plans.delete()
        self.assertEqual(Plans().plans, [Plan()])

    def test_broken_file_is_put_aside(self):
        with open(Plans._file(), "w") as fh:
            fh.write("{kaputt")
        self.assertEqual(Plans().plans, [Plan()])
        self.assertTrue(os.path.exists(Plans._file() + ".defekt"))
        with open(Plans._file(), "w") as fh:
            json.dump({"at": 7, "plans": [{"name": "A", "paths": ["x"], "neu": 1}]}, fh)
        self.assertEqual(Plans().current, Plan("A", ["x"]))

    def test_names(self):
        self.assertEqual(mixplan.suggest_name("Breakcore", ["Rundown 9", "Rundown 23", "Sonst"]), "Breakcore Rundown 24")
        self.assertEqual(mixplan.suggest_name("Breakcore", ["Rundown 04"]), "Breakcore Rundown 05")
        self.assertEqual(mixplan.mixed_tag("Breakcore Rundown 5", "Breakcore"), "Breakcore/Mixed/Rundown 05")
        self.assertEqual(mixplan.suggest_name("Breakcore", []), mixplan.NEW_NAME)
        self.assertEqual(mixplan.mixed_tag("braindance Roundup 19", "Breakcore"), "Braindance/Mixed/Roundup 19")
        self.assertEqual(mixplan.mixed_tag("Sommer / 1;2", "Breakcore"), "Breakcore/Mixed/Sommer 1 2")


if __name__ == "__main__":
    unittest.main()
