"""On-demand local inference runtime for Kairos Synapse (llama.cpp)."""

from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = PROJECT_ROOT / "models" / "qwen3-0.6b" / "Qwen3-0.6B-Q4_K_M.gguf"
LLAMA_SERVER = Path.home() / ".local" / "src" / "llama.cpp" / "build" / "bin" / "llama-server"
SERVER_LOG = Path("/tmp/kairos-synapse-llama-server.log")


class SynapseRuntimeError(RuntimeError):
    """Raised when the local model cannot be started or queried."""


class SynapseRuntime:
    """Manage one lazy llama-server process and its local chat endpoint."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._port: int | None = None
        self._lock = threading.Lock()
        self._log_handle = None
        self._api_key: str | None = None
        self._api_key_file: Path | None = None

    def _reserve_port(self) -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _ensure_server(self) -> str:
        with self._lock:
            if self._process is not None and self._process.poll() is None and self._port:
                return f"http://127.0.0.1:{self._port}"

            if not MODEL_PATH.is_file():
                raise SynapseRuntimeError(f"Modelo Qwen não encontrado: {MODEL_PATH}")
            if not LLAMA_SERVER.is_file():
                raise SynapseRuntimeError(
                    "O llama.cpp ainda não está instalado. O executável llama-server não foi encontrado."
                )

            self._port = self._reserve_port()
            self._api_key = secrets.token_urlsafe(32)
            key_fd, key_path = tempfile.mkstemp(prefix="kairos-synapse-api-key-")
            os.fchmod(key_fd, 0o600)
            with os.fdopen(key_fd, "w", encoding="utf-8") as key_handle:
                key_handle.write(self._api_key + "\n")
            self._api_key_file = Path(key_path)
            command = [
                str(LLAMA_SERVER),
                "--model", str(MODEL_PATH),
                "--host", "127.0.0.1",
                "--port", str(self._port),
                "--ctx-size", "4096",
                "--threads", "4",
                "--threads-batch", "4",
                "--n-gpu-layers", "0",
                "--alias", "kairos-qwen3-0.6b",
                "--api-key-file", str(self._api_key_file),
            ]
            self._log_handle = SERVER_LOG.open("a", encoding="utf-8")
            self._log_handle.write("\n--- Kairos Synapse llama-server start ---\n")
            self._log_handle.flush()
            try:
                self._process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=self._log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as exc:
                if self._log_handle is not None:
                    self._log_handle.close()
                    self._log_handle = None
                self._remove_api_key_file()
                raise SynapseRuntimeError(f"Não foi possível iniciar o llama-server: {exc}") from exc

        base_url = f"http://127.0.0.1:{self._port}"
        deadline = time.monotonic() + 120
        last_error = "servidor ainda a iniciar"
        while time.monotonic() < deadline:
            if self._process is None or self._process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(base_url + "/health", timeout=2) as response:
                    if response.status == 200:
                        return base_url
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = str(exc)
            time.sleep(0.5)

        log_tail = ""
        try:
            log_tail = "\n".join(SERVER_LOG.read_text(encoding="utf-8").splitlines()[-18:])
        except OSError:
            pass
        with self._lock:
            failed_process, self._process = self._process, None
            self._port = None
            if failed_process is not None:
                self._stop_process_group(failed_process)
            if self._log_handle is not None:
                self._log_handle.close()
                self._log_handle = None
            self._remove_api_key_file()
        raise SynapseRuntimeError(
            f"O llama-server não ficou pronto ({last_error}).\n{log_tail}"
        )

    def chat(self, messages: list[dict[str, str]]) -> str:
        base_url = self._ensure_server()
        payload = {
            "model": "kairos-qwen3-0.6b",
            "messages": messages,
            "temperature": 0.6,
            "top_p": 0.8,
            "max_tokens": 512,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        request = urllib.request.Request(
            base_url + "/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise SynapseRuntimeError(f"Falha ao consultar o Qwen local: {exc}") from exc
        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise SynapseRuntimeError("O Qwen devolveu uma resposta num formato inesperado.") from exc
        if not isinstance(content, str) or not content.strip():
            raise SynapseRuntimeError("O Qwen devolveu uma resposta vazia.")
        return content.strip()

    def _remove_api_key_file(self) -> None:
        key_file, self._api_key_file = self._api_key_file, None
        self._api_key = None
        if key_file is not None:
            try:
                key_file.unlink(missing_ok=True)
            except OSError:
                LOGGER.warning("Could not remove temporary Synapse API key file: %s", key_file)

    @staticmethod
    def _stop_process_group(process: subprocess.Popen[bytes]) -> None:
        """Stop the isolated llama-server session, including any child processes."""
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=2)

    def shutdown(self) -> None:
        """Stop the isolated server session and release its memory."""
        with self._lock:
            process, self._process = self._process, None
            self._port = None
            if process is not None:
                self._stop_process_group(process)
            if self._log_handle is not None:
                self._log_handle.close()
                self._log_handle = None
            self._remove_api_key_file()
