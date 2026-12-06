"""Tests for the attack range check in bot.strategy.brain.

Run with:  python -m unittest discover -s tests
"""
import unittest

from bot.strategy import brain
from bot.strategy.brain import _chase_target, _is_in_range, decide_action

FIST = None  # no weapon equipped -> fist, range 0
BOW = {"typeId": "bow"}  # range 1


class IsInRangeTests(unittest.TestCase):
    def test_unknown_region_is_out_of_range(self):
        # Regression: this used to return True and waste the turn.
        self.assertFalse(_is_in_range({"id": "a"}, "r1", 0, ["r2"]))
        self.assertFalse(_is_in_range({"id": "a", "regionId": ""}, "r1", 1, ["r2"]))
        self.assertFalse(_is_in_range({"id": "a", "regionId": None}, "r1", 2, ["r2"]))

    def test_unknown_my_region_is_out_of_range(self):
        self.assertFalse(_is_in_range({"regionId": "r1"}, "", 0, []))

    def test_same_region_in_range_for_melee_and_ranged(self):
        self.assertTrue(_is_in_range({"regionId": "r1"}, "r1", 0))
        self.assertTrue(_is_in_range({"regionId": "r1"}, "r1", 2))

    def test_adjacent_region_out_of_range_for_melee(self):
        self.assertFalse(_is_in_range({"regionId": "r2"}, "r1", 0, ["r2"]))

    def test_adjacent_region_in_range_for_ranged(self):
        self.assertTrue(_is_in_range({"regionId": "r2"}, "r1", 1, ["r2"]))
        self.assertTrue(_is_in_range({"regionId": "r2"}, "r1", 1, [{"id": "r2"}]))

    def test_non_adjacent_region_out_of_range(self):
        self.assertFalse(_is_in_range({"regionId": "r9"}, "r1", 1, ["r2", {"id": "r3"}]))
        self.assertFalse(_is_in_range({"regionId": "r2"}, "r1", 1, None))

    def test_alternate_region_field_shapes(self):
        self.assertTrue(_is_in_range({"currentRegionId": "r1"}, "r1", 0))
        self.assertTrue(_is_in_range({"region": "r1"}, "r1", 0))
        self.assertTrue(_is_in_range({"region": {"id": "r1"}}, "r1", 0))


class ChaseTargetTests(unittest.TestCase):
    def setUp(self):
        brain.reset_game_state()

    def test_chases_into_safe_adjacent_region(self):
        self.assertEqual(_chase_target({"regionId": "r2"}, "r1", ["r2"], set()), "r2")
        self.assertEqual(_chase_target({"regionId": "r2"}, "r1", [{"id": "r2"}], set()), "r2")

    def test_no_chase_when_region_unknown_or_same(self):
        self.assertIsNone(_chase_target({"id": "a"}, "r1", ["r2"], set()))
        self.assertIsNone(_chase_target({"regionId": "r1"}, "r1", ["r2"], set()))

    def test_no_chase_into_danger(self):
        self.assertIsNone(_chase_target({"regionId": "r2"}, "r1", ["r2"], {"r2"}))
        self.assertIsNone(_chase_target({"regionId": "r2"}, "r1",
                                        [{"id": "r2", "isDeathZone": True}], set()))

    def test_no_chase_when_not_adjacent(self):
        self.assertIsNone(_chase_target({"regionId": "r9"}, "r1", ["r2"], set()))


def _view(agents=(), monsters=(), weapon=FIST, connections=("r2",), ep=10):
    return {
        "self": {"id": "me", "hp": 100, "ep": ep, "maxEp": 10, "atk": 10,
                 "def": 5, "isAlive": True, "inventory": [],
                 "equippedWeapon": weapon},
        "currentRegion": {"id": "r1", "name": "Bank", "terrain": "plains",
                          "weather": "clear", "connections": list(connections)},
        "connectedRegions": list(connections),
        "visibleRegions": [],
        "visibleAgents": list(agents),
        "visibleMonsters": list(monsters),
        "visibleItems": [],
        "pendingDeathzones": [],
        "aliveCount": 60,
    }


WEAK_ENEMY = {"id": "e1", "hp": 100, "atk": 5, "def": 2, "isAlive": True}


class DecideActionTests(unittest.TestCase):
    def setUp(self):
        brain.reset_game_state()

    def test_no_attack_when_enemy_region_unknown(self):
        # The situation from logs.1776905949118.json: attacking every turn
        # and getting "Target is out of range".
        action = decide_action(_view(agents=[WEAK_ENEMY]), can_act=True)
        self.assertNotEqual((action or {}).get("action"), "attack")

    def test_attacks_enemy_in_same_region(self):
        action = decide_action(_view(agents=[dict(WEAK_ENEMY, regionId="r1")]), can_act=True)
        self.assertEqual(action["action"], "attack")
        self.assertEqual(action["data"]["targetId"], "e1")

    def test_melee_moves_toward_adjacent_enemy(self):
        action = decide_action(_view(agents=[dict(WEAK_ENEMY, regionId="r2")]), can_act=True)
        self.assertEqual(action["action"], "move")
        self.assertEqual(action["data"]["regionId"], "r2")
        self.assertIn("CHASE", action["reason"])

    def test_ranged_attacks_adjacent_enemy(self):
        action = decide_action(_view(agents=[dict(WEAK_ENEMY, regionId="r2")], weapon=BOW),
                               can_act=True)
        self.assertEqual(action["action"], "attack")

    def test_prefers_in_range_target_over_weaker_out_of_range_one(self):
        far_weak = dict(WEAK_ENEMY, id="far", hp=10, regionId="r2")
        near = dict(WEAK_ENEMY, id="near", hp=90, regionId="r1")
        action = decide_action(_view(agents=[far_weak, near]), can_act=True)
        self.assertEqual(action["action"], "attack")
        self.assertEqual(action["data"]["targetId"], "near")

    def test_monster_out_of_range_is_chased_not_attacked(self):
        monster = {"id": "m1", "name": "Wolf", "hp": 30, "regionId": "r2"}
        action = decide_action(_view(monsters=[monster]), can_act=True)
        self.assertEqual(action["action"], "move")
        self.assertEqual(action["data"]["regionId"], "r2")

    def test_no_chase_into_pending_death_zone(self):
        view = _view(agents=[dict(WEAK_ENEMY, regionId="r2")], connections=("r2", "r3"))
        view["pendingDeathzones"] = [{"id": "r2", "name": "x"}]
        action = decide_action(view, can_act=True)
        self.assertFalse(action and action["action"] == "move"
                         and action["data"]["regionId"] == "r2")


if __name__ == "__main__":
    unittest.main()
