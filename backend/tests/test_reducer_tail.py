import json
import tempfile
import unittest
from pathlib import Path

from agent_notch.reducer import Reducer
from agent_notch.tail import FileTailer


class ReducerTests(unittest.TestCase):
    def setUp(self):
        self.r = Reducer()
        self.r.apply({"type": "source.status", "data": {"source": "opencode", "status": "connected"}})
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "claude:a", "source": "claude", "sessionId": "a", "name": "main"}})

    def test_degraded_source_is_never_green(self):
        self.r.apply({"type": "source.status", "data": {"source": "opencode", "status": "degraded"}})
        self.assertEqual(self.r.snapshot()["overall"], "attention")

    def test_late_transcript_content_does_not_resurrect_idle(self):
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "claude:idle", "source": "claude", "sessionId": "idle", "state": "idle"}})
        self.r.apply({"type": "thinking.updated", "data": {"agentId": "claude:idle", "text": "old thought"}})
        self.r.apply({"type": "text.updated", "data": {"agentId": "claude:idle", "text": "old answer"}})
        a = self.r.agents["claude:idle"]
        self.assertEqual(a.state, "idle")
        self.assertEqual(a.attention, "none")

    def test_late_content_after_stop_keeps_done_attention(self):
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a", "outcome": "succeeded"}})
        self.r.apply({"type": "text.updated", "data": {"agentId": "claude:a", "text": "late final text"}})
        a = self.r.agents["claude:a"]
        self.assertEqual(a.state, "done")
        self.assertEqual(a.attention, "soft")

    def test_working_is_green(self):
        self.r.apply({"type": "turn.started", "data": {"agentId": "claude:a", "prompt": "Do the thing"}})
        self.assertEqual(self.r.snapshot()["overall"], "green")
        self.assertEqual(self.r.agents["claude:a"].user_prompt, "Do the thing")

    def test_finished_is_steady_yellow_until_ack(self):
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a", "outcome": "succeeded"}})
        snap = self.r.snapshot()
        self.assertEqual(snap["overall"], "attention")
        a = self.r.agents["claude:a"]
        self.assertEqual(a.attention, "soft")
        self.assertEqual(a.state, "done")
        self.assertTrue(self.r.ack("claude:a", a.attention_seq))
        self.assertEqual(self.r.snapshot()["overall"], "green")
        self.assertEqual(self.r.agents["claude:a"].state, "idle")

    def test_waiting_beats_attention_and_error_beats_waiting(self):
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a", "outcome": "succeeded"}})
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "opencode:b", "source": "opencode", "sessionId": "b"}})
        self.r.apply({"type": "attention.requested", "data": {"agentId": "opencode:b"}})
        self.assertEqual(self.r.snapshot()["overall"], "waiting")
        self.r.apply({"type": "error.raised", "data": {"agentId": "opencode:b", "headline": "Boom"}})
        self.assertEqual(self.r.snapshot()["overall"], "error")
        self.assertEqual(self.r.snapshot()["counts"]["error"], 1)

    def test_blocked_is_not_cleared_by_ack(self):
        self.r.apply({"type": "attention.requested", "data": {"agentId": "claude:a"}})
        self.assertFalse(self.r.ack("claude:a", 1))
        self.assertEqual(self.r.snapshot()["overall"], "waiting")

    def test_subagent_done_does_not_create_root_attention(self):
        self.r.apply({"type": "agent.upsert", "data": {"agentId": "claude:a:sub1", "source": "claude", "sessionId": "a", "parentId": "claude:a", "role": "subagent"}})
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a:sub1", "outcome": "succeeded"}})
        self.assertEqual(self.r.agents["claude:a:sub1"].attention, "none")
        self.assertEqual(self.r.snapshot()["overall"], "green")

    def test_stale_ack_does_not_clear_new_completion(self):
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a"}})
        old_seq = self.r.agents["claude:a"].attention_seq
        self.r.apply({"type": "turn.started", "data": {"agentId": "claude:a"}})
        self.r.apply({"type": "turn.finished", "data": {"agentId": "claude:a"}})
        self.assertFalse(self.r.ack("claude:a", old_seq))
        self.assertEqual(self.r.agents["claude:a"].attention, "soft")

    def test_snapshot_sort_pins_attention_first(self):
        for i in range(4):
            self.r.apply({"type": "agent.upsert", "data": {"agentId": f"claude:x{i}", "source": "claude", "sessionId": f"x{i}"}})
        self.r.apply({"type": "turn.started", "data": {"agentId": "claude:a"}})
        self.r.apply({"type": "attention.requested", "data": {"agentId": "claude:x2"}})
        ids = [a["id"] for a in self.r.snapshot()["agents"]]
        self.assertEqual(ids[0], "claude:x2")

    def test_history_ignores_reasoning(self):
        self.r.apply({"type": "thinking.updated", "data": {"agentId": "claude:a", "text": "secret thought"}})
        self.assertEqual(len(self.r.history), 0)


class TailerTests(unittest.TestCase):
    def test_partial_line_and_rotation(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.jsonl"
            p.write_text('{"a":1}\n{"b":', encoding="utf-8")
            t = FileTailer(p)
            self.assertEqual(t.hydrate(), ['{"a":1}'])
            with p.open("a", encoding="utf-8") as f:
                f.write('2}\n')
            lines = t.poll()
            self.assertEqual(lines, ['{"b":2}'])
            p.write_text('{"c":3}\n', encoding="utf-8")
            lines = t.poll()
            self.assertEqual(lines, ['{"c":3}'])

    def test_hydrate_starts_at_tail(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.jsonl"
            p.write_text("".join(json.dumps({"i": i}) + "\n" for i in range(1000)), encoding="utf-8")
            t = FileTailer(p, initial_tail=200)
            lines = t.hydrate()
            self.assertLess(len(lines), 50)
            self.assertTrue(lines[-1].endswith("999}"))


if __name__ == "__main__":
    unittest.main()
