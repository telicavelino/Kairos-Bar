"""Unit tests for the Windows-capable local Synapse runtime."""
from __future__ import annotations
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from kairos_bar.core import synapse_runtime as runtime_module
from kairos_bar.core.synapse_runtime import SynapseRuntime, SynapseRuntimeError

class SynapseRuntimeTests(unittest.TestCase):
    def test_frozen_runtime_finds_llama_server_inside_pyinstaller_internal_dir(self):
        with tempfile.TemporaryDirectory() as directory:
            internal = Path(directory)
            bundled_server = internal / "llama-server.exe"
            bundled_server.touch()
            with patch.object(sys, "_MEIPASS", str(internal), create=True):
                with patch.object(sys, "frozen", True, create=True):
                    module = importlib.reload(runtime_module)
                    self.assertEqual(module.LLAMA_SERVER, bundled_server)
            importlib.reload(runtime_module)

    def test_chat_posts_openai_compatible_messages_and_returns_content(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = SynapseRuntime(log_path=Path(directory) / "server.log", platform_name="nt")
            response = MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(
                {"choices": [{"message": {"content": "Olá!"}}]}
            ).encode()
            with patch.object(runtime, "_ensure_server", return_value="http://127.0.0.1:12345"):
                with patch("kairos_bar.core.synapse_runtime.urllib.request.urlopen", return_value=response) as urlopen:
                    answer = runtime.chat([{"role": "user", "content": "Olá"}])
            self.assertEqual(answer, "Olá!")
            request = urlopen.call_args.args[0]
            payload = json.loads(request.data.decode())
            self.assertEqual(payload["messages"], [{"role": "user", "content": "Olá"}])
            self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
            self.assertTrue(request.get_header("Authorization").startswith("Bearer "))

    def test_chat_rejects_empty_model_response(self):
        runtime = SynapseRuntime(platform_name="nt")
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "  "}}]}
        ).encode()
        with patch.object(runtime, "_ensure_server", return_value="http://127.0.0.1:12345"):
            with patch("kairos_bar.core.synapse_runtime.urllib.request.urlopen", return_value=response):
                with self.assertRaisesRegex(SynapseRuntimeError, "resposta vazia"):
                    runtime.chat([{"role": "user", "content": "Olá"}])

    def test_windows_shutdown_terminates_process_without_posix_signals(self):
        runtime = SynapseRuntime(platform_name="nt")
        process = MagicMock()
        process.poll.return_value = None
        runtime._process = process
        with patch("kairos_bar.core.synapse_runtime.os.killpg", create=True) as killpg:
            runtime.shutdown()
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=5)
        killpg.assert_not_called()
        self.assertIsNone(runtime._process)

    def test_startup_reports_missing_model_before_spawning_server(self):
        runtime = SynapseRuntime(platform_name="nt", model_path=Path("missing.gguf"))
        with patch("kairos_bar.core.synapse_runtime.subprocess.Popen") as popen:
            with self.assertRaisesRegex(SynapseRuntimeError, "Modelo Qwen não encontrado"):
                runtime._ensure_server()
        popen.assert_not_called()

if __name__ == "__main__":
    unittest.main()
