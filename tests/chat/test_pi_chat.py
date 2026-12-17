"""Pi chat selection, reasoning and explicit-Q&A isolation."""
import copy
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from easyread.app import config
from easyread.chat import chat, chat_models
from easyread.engines import engines, pi_cli, qa_capabilities


class PiChatTest(unittest.TestCase):
    def test_selection_reasoning_qa_and_translation_isolation(self):
        cfg = copy.deepcopy(config.DEFAULTS)
        cfg.update(engine="pi", chat={"models": [
            {"id": "lean", "engine": "pi", "model": "one/shared", "reasoning_effort": "off"},
            {"id": "full", "engine": "pi", "model": "two/shared", "reasoning_effort": "max"}]},
            qa_cli={"pi": {"mode": "full"}},
            qa_model_policies={"lean": {"engine": "pi", "settings": {"mode": "default"}}})
        before = copy.deepcopy(cfg)
        calls = []
        report = Mock()

        def fake_stream(pi_cfg, *args):
            calls.append(pi_cfg)
            yield "ans"
            yield "wer"

        with patch.object(chat.netcheck, "problem", return_value=None), \
                patch.object(pi_cli, "stream", side_effect=fake_stream):
            for mid in ("lean", "full"):
                options, _ = chat_models.engine_cfg(cfg, mid)
                self.assertEqual(options["_qa_model_id"], mid)
                self.assertNotIn("_qa_policy", options["pi"])
                self.assertEqual(list(chat.stream(options, "question", Path("."), threading.Event(), report, qa=True)), ["ans", "wer"])
        self.assertEqual(calls[0]["_qa_policy"]["mode"], "default")
        self.assertEqual(calls[0]["reasoning_effort"], "off")
        self.assertEqual(calls[1]["_qa_policy"]["mode"], "full")
        self.assertIs(calls[1]["_report_model"], report)
        translated = engines.for_translation({"engine": "pi", "_qa_model_id": "full", "pi": calls[1]})
        self.assertNotIn("_qa_policy", translated["pi"])
        self.assertNotIn("_qa_model_id", translated)
        self.assertEqual(cfg, before)

    def test_pi_chat_streams_live_deltas_and_library_scope_stays_lean(self):
        cfg = copy.deepcopy(config.DEFAULTS)
        cfg.update(engine="pi", chat={"models": [{"id": "pi-main", "engine": "pi", "model": "one/shared"}]})
        options, _ = chat_models.engine_cfg(cfg, "pi-main")
        seen_run = []
        with patch.object(chat.netcheck, "problem", return_value=None), \
                patch.object(engines, "run", side_effect=lambda opts, *args: seen_run.append(opts) or "library answer"):
            self.assertEqual(list(chat.stream(options, "question", Path("."), threading.Event(), qa=False, library_scope=True)),
                             ["library answer"])
        self.assertTrue(seen_run[0]["pi"]["lean"])

    def test_sanitize_preserves_pi_off_and_display_name(self):
        items = chat_models.sanitize([{"id": "pi-off", "engine": "pi", "model": "provider/model", "reasoning_effort": "off"}])
        self.assertEqual(items[0]["reasoning_effort"], "off")
        self.assertEqual(items[0]["model"], "provider/model")
        self.assertEqual(engines.engine_name("pi"), "Pi Agent")
        self.assertIn("pi", engines.CLI_ENGINES)
        long_id = 'provider/' + 'model-' * 25
        self.assertEqual(chat_models.sanitize([{'engine': 'pi', 'model': long_id}])[0]['model'], long_id)
        with patch("easyread.app.pi_models.default_model", return_value="provider/model"):
            self.assertIn("provider/model", chat_models.label({"engine": "pi", "model": ""}))

    def test_prompt_does_not_claim_pi_sandbox_or_permission_confirmation(self):
        selected = qa_capabilities.validate("pi", {"mode": "custom"})
        guidance = qa_capabilities.prompt_guidance(selected, "pi")
        self.assertIn("not an OS sandbox", guidance)
        self.assertNotIn("Respect the configured sandbox", guidance)


if __name__ == "__main__":
    unittest.main()
