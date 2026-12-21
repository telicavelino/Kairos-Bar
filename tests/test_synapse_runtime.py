"""Unit tests for the on-demand local Synapse inference runtime."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from kairos_bar.core.synapse_runtime import SynapseRuntime, SynapseRuntimeError


class SynapseRuntimeTests(unittest.TestCase):
    def test_chat_posts_openai_compatible_messages_and_returns_content(self):
        runtime = SynapseRuntime()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "Olá!"}}]}
        ).encode("utf-8")
        with patch.object(runtime, "_ensure_server", return_value="http://127.0.0.1:12345"):
            with patch("kairos_bar.core.synapse_runtime.urllib.request.urlopen", return_value=response) as urlopen:
                answer = runtime.chat([{"role": "user", "content": "Olá"}])
        self.assertEqual(answer, "Olá!")
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["messages"], [{"role": "user", "content": "Olá"}])
        self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
        self.assertTrue(urlopen.call_args.args[0].get_header("Authorization").startswith("Bearer "))

    def test_chat_rejects_empty_model_response(self):
        runtime = SynapseRuntime()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "  "}}]}
        ).encode("utf-8")
        with patch.object(runtime, "_ensure_server", return_value="http://127.0.0.1:12345"):
            with patch("kairos_bar.core.synapse_runtime.urllib.request.urlopen", return_value=response):
                with self.assertRaisesRegex(SynapseRuntimeError, "resposta vazia"):
                    runtime.chat([{"role": "user", "content": "Olá"}])

    def test_shutdown_terminates_isolated_server_process_group(self):
        runtime = SynapseRuntime()
        process = MagicMock()
        process.poll.return_value = None
        process.pid = 12345
        runtime._process = process
        with patch("kairos_bar.core.synapse_runtime.os.killpg") as killpg:
            runtime.shutdown()
        killpg.assert_called_once_with(12345, __import__("signal").SIGTERM)
        process.wait.assert_called_once_with(timeout=5)
        self.assertIsNone(runtime._process)
        self.assertIsNone(runtime._port)

    def test_startup_reports_missing_model_before_spawning_server(self):
        runtime = SynapseRuntime()
        with patch("kairos_bar.core.synapse_runtime.MODEL_PATH") as model_path:
            model_path.is_file.return_value = False
            with patch("kairos_bar.core.synapse_runtime.subprocess.Popen") as popen:
                with self.assertRaisesRegex(SynapseRuntimeError, "Modelo Qwen não encontrado"):
                    runtime._ensure_server()
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
