import unittest

from agent_notch.reducer import Reducer
from agent_notch.usage import cost_inr, uncached_input


class UsageTests(unittest.TestCase):
    def test_sarvam_deepseek_cost_matches_published_rates(self):
        # 1M input (no cache) @14 INR + 1M output @55 INR
        cost, est = cost_inr("deepseekv4.1-flash-1214", "sarvam", 1_000_000, 1_000_000)
        self.assertFalse(est)
        self.assertAlmostEqual(cost, 69.0, places=4)

    def test_bridge_inclusive_cache_input_is_not_double_counted(self):
        # Local Sarvam bridge reports input_tokens inclusive of cache_read.
        self.assertEqual(uncached_input(1000, 800), 200)
        cost, _ = cost_inr("deepseekv4.1-flash-1214", "sarvam", 1_000_000, 0, cache_read=800_000)
        self.assertAlmostEqual(cost, 200_000 * 14 / 1e6 + 800_000 * 0.25 / 1e6, places=6)

    def test_anthropic_exclusive_cache_input(self):
        # Real Anthropic: input_tokens (50) excludes cache_read (950).
        self.assertEqual(uncached_input(50, 950), 50)
        cost, est = cost_inr("claude-opus-5-6", "anthropic", 1_000_000, 1_000_000)
        self.assertFalse(est)
        self.assertAlmostEqual(cost, (4.0 + 20.0) * 88.0, places=2)

    def test_unknown_model_is_flagged_estimated(self):
        _, est = cost_inr("mystery-model", "", 1000, 100)
        self.assertTrue(est)

    def test_provider_inferred_from_model_name(self):
        cost, _ = cost_inr("claude-sonnet-5-6", "", 0, 1_000_000)
        self.assertAlmostEqual(cost, 10.0 * 88.0, places=2)


class EnrichReducerTests(unittest.TestCase):
    def setUp(self):
        self.r = Reducer()
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "claude:a", "source": "claude", "sessionId": "a", "name": "main", "state": "working"}})

    def test_usage_add_accumulates_and_tracks_day(self):
        self.r.apply({"type": "usage.add", "data": {"agentId": "claude:a", "inputTokens": 100, "outputTokens": 20, "costInr": 0.5}})
        self.r.apply({"type": "usage.add", "data": {"agentId": "claude:a", "inputTokens": 50, "outputTokens": 10, "costInr": 0.25}})
        snap = self.r.snapshot()
        a = snap["agents"][0]
        self.assertEqual(a["usage"]["inputTokens"], 150)
        self.assertEqual(a["usage"]["outputTokens"], 30)
        self.assertAlmostEqual(a["usage"]["costInr"], 0.75)
        self.assertAlmostEqual(snap["usage"]["today"]["costInr"], 0.75)

    def test_usage_set_replaces_without_double_counting(self):
        self.r.apply({"type": "usage.set", "data": {"agentId": "claude:a", "inputTokens": 100, "outputTokens": 10, "costInr": 1.0}})
        self.r.apply({"type": "usage.set", "data": {"agentId": "claude:a", "inputTokens": 100, "outputTokens": 10, "costInr": 1.0}})
        self.assertAlmostEqual(self.r.snapshot()["usage"]["today"]["costInr"], 1.0)
        self.r.apply({"type": "usage.set", "data": {"agentId": "claude:a", "inputTokens": 200, "outputTokens": 20, "costInr": 2.5}})
        self.assertAlmostEqual(self.r.snapshot()["usage"]["today"]["costInr"], 2.5)

    def test_budget_percent_and_remaining(self):
        self.r.set_budget(10.0)
        self.r.apply({"type": "usage.add", "data": {"agentId": "claude:a", "costInr": 2.5}})
        b = self.r.snapshot()["budget"]
        self.assertAlmostEqual(b["dailyInr"], 10.0)
        self.assertAlmostEqual(b["spentInr"], 2.5)
        self.assertAlmostEqual(b["remainingInr"], 7.5)
        self.assertAlmostEqual(b["percent"], 25.0)

    def test_pin_sorts_first_and_persists_flag(self):
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "claude:b", "source": "claude", "sessionId": "b", "state": "working"}})
        self.r.apply({"type": "turn.started", "data": {"agentId": "claude:a"}})
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:b"}})
        ids = [a["id"] for a in self.r.snapshot()["agents"]]
        self.assertEqual(ids[0], "claude:a")
        self.assertTrue(self.r.set_pinned("claude:b", True))
        ids = [a["id"] for a in self.r.snapshot()["agents"]]
        self.assertEqual(ids[0], "claude:b")
        self.assertTrue(self.r.snapshot()["agents"][0]["pinned"])
        self.assertTrue(self.r.set_pinned("claude:b", False))
        self.assertEqual([a["id"] for a in self.r.snapshot()["agents"]][0], "claude:a")

    def test_mute_flag_in_snapshot(self):
        self.assertTrue(self.r.set_muted("claude:a", True))
        self.assertTrue(self.r.snapshot()["agents"][0]["muted"])

    def test_tool_and_text_enrichment(self):
        self.r.apply({"type": "turn.started", "data": {"agentId": "claude:a", "prompt": "Fix bug"}})
        self.r.apply({"type": "tool.started", "data": {"agentId": "claude:a", "tool": "Bash", "preview": "ls -la"}})
        a = self.r.snapshot()["agents"][0]
        self.assertEqual(a["currentTool"], "Bash")
        self.assertEqual(a["currentCommand"], "ls -la")
        self.assertEqual(a["lastPrompt"], "Fix bug")
        self.r.apply({"type": "text.updated", "data": {"agentId": "claude:a", "text": "Done, fixed it"}})
        self.assertEqual(self.r.snapshot()["agents"][0]["lastMessage"], "Done, fixed it")
        self.r.apply({"type": "tool.finished", "data": {"agentId": "claude:a", "ok": True}})
        a = self.r.snapshot()["agents"][0]
        self.assertEqual(a["currentTool"], "")
        self.assertEqual(a["currentCommand"], "")


if __name__ == "__main__":
    unittest.main()
