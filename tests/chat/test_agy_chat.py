"""Antigravity CLI live streaming in Reader Ask AI and translation isolation."""
import copy
import io
import json
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from easyread.app import config
from easyread.chat import chat, chat_models
from easyread.engines import agent_cli, engines, usage


class _StreamingProc:
    def __init__(self, lines, stderr=""):
        self.stdin = io.StringIO()
        self.stderr = io.StringIO(stderr)
        self._lines = list(lines)
        self.stdout = iter(self._lines)
        self.killed = False
        self.returncode = 0

    def poll(self):
        return self.returncode if self.killed else None

    def kill(self):
        self.killed = True
        self.returncode = -9


class AgyChatStreamTest(unittest.TestCase):
    def _cfg(self, **agy_extra):
        cfg = copy.deepcopy(config.DEFAULTS)
        cfg["engine"] = "agy"
        cfg["agy"].update(agy_extra)
        return cfg

    def test_streams_text_deltas_reports_model_and_records_usage(self):
        events = [
            json.dumps({"event": "init", "conversation_id": "c1", "init": {"model": "gemini-4-carbon"}}) + "\n",
            json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "state": "ACTIVE", "text_delta": "Hello "}}) + "\n",
            json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE", "text_delta": "world"}}) + "\n",
            json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "Hello world",
                                                      "usage": {"input_tokens": 120, "cache_read_tokens": 40,
                                                                "output_tokens": 10, "thinking_tokens": 5}}}) + "\n",
        ]
        proc = _StreamingProc(events)
        seen_stdin = []
        original_close = proc.stdin.close

        def capture_close():
            seen_stdin.append(proc.stdin.getvalue())
            original_close()

        proc.stdin.close = capture_close
        on_model = Mock()
        meter = usage.Meter("agy")
        cfg = self._cfg(reasoning_effort="high")

        with patch.object(chat.netcheck, "problem", return_value=None), \
                patch.object(agent_cli, "path", return_value="/bin/agy"), \
                patch.object(engines, "_popen", return_value=proc) as popen, \
                patch.object(chat_models, "remember") as remember:
            chunks = list(chat.stream(cfg, "Explain equation (1)", Path("."), threading.Event(), on_model=on_model, meter=meter, qa=True))

        self.assertEqual(chunks, ["Hello ", "world"])
        on_model.assert_called_once_with("gemini-4-carbon")
        remember.assert_called_once_with("last-default:agy", "gemini-4-carbon")
        self.assertEqual((meter.data["input"], meter.data["cached"], meter.data["output"]), (120, 40, 15))
        payload = json.loads(seen_stdin[0])
        self.assertEqual(payload["event"], "user")
        content = payload["message"]["content"]
        self.assertEqual(content.count("Do not modify files or run commands"), 1)
        args = popen.call_args.args[0]
        self.assertIn("--input-format", args)
        self.assertIn("--effort", args)

    def test_result_error_raises_engine_error(self):
        proc = _StreamingProc([
            json.dumps({"event": "result", "result": {"status": "ERROR", "error": "authentication required"}}) + "\n"
        ])
        with patch.object(chat.netcheck, "problem", return_value=None), \
                patch.object(agent_cli, "path", return_value="/bin/agy"), \
                patch.object(engines, "_popen", return_value=proc):
            with self.assertRaises(engines.EngineError) as ctx:
                list(chat.stream(self._cfg(), "hi", Path("."), threading.Event(), qa=True))
        self.assertIn("authentication required", str(ctx.exception))

    def test_cancel_kills_process_and_raises_cancelled(self):
        cancel = threading.Event()
        proc = _StreamingProc([
            json.dumps({"event": "step_update", "step_update": {"text_delta": "part"}}) + "\n",
            json.dumps({"event": "step_update", "step_update": {"text_delta": "never"}}) + "\n",
        ])
        with patch.object(chat.netcheck, "problem", return_value=None), \
                patch.object(agent_cli, "path", return_value="/bin/agy"), \
                patch.object(engines, "_popen", return_value=proc):
            gen = chat.stream(self._cfg(), "hi", Path("."), cancel, qa=True)
            self.assertEqual(next(gen), "part")
            cancel.set()
            with self.assertRaises(engines.Cancelled):
                next(gen)
        self.assertTrue(proc.killed)

    def test_for_translation_strips_chat_flag_for_agy(self):
        cfg = self._cfg(_chat=True)
        translated = engines.for_translation(cfg)
        self.assertNotIn("_chat", translated["agy"])
        self.assertTrue(translated["agy"]["lean"])

    def test_large_stdin_early_exit_and_timeout_are_handled_cleanly(self):
        processes = []

        def spawn_script(script):
            def _spawn(*_args):
                proc = subprocess.Popen([sys.executable, "-c", script],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8")
                processes.append(proc)
                return proc
            return _spawn

        try:
            fail_script = "import sys; sys.stderr.write('agy startup error\\n'); sys.stderr.flush(); sys.exit(2)"
            with patch.object(chat.netcheck, "problem", return_value=None), \
                    patch.object(agent_cli, "path", return_value="/bin/agy"), \
                    patch.object(engines, "_popen", side_effect=spawn_script(fail_script)):
                with self.assertRaisesRegex(engines.EngineError, "agy startup error"):
                    list(chat.stream(self._cfg(timeout=10), "z" * 200000, Path("."), threading.Event(), qa=True))

            hang_script = "import time; time.sleep(20)"
            with patch.object(chat.netcheck, "problem", return_value=None), \
                    patch.object(agent_cli, "path", return_value="/bin/agy"), \
                    patch.object(engines, "_popen", side_effect=spawn_script(hang_script)):
                with self.assertRaisesRegex(engines.EngineError, "1"):
                    list(chat.stream(self._cfg(timeout=1), "hi", Path("."), threading.Event(), qa=True))

            for proc in processes:
                self.assertIsNotNone(proc.poll())
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    unittest.main()
