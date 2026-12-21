"""Windows-capable on-demand local inference runtime for Kairos Synapse."""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
APP_EXEC_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else PROJECT_ROOT
MODEL_FILENAME = "Qwen3-0.6B-Q4_K_M.gguf"
MODEL_PATH = next(
    (
        p for p in (
            PROJECT_ROOT / "models" / "qwen3-0.6b" / MODEL_FILENAME,
            APP_EXEC_DIR / "models" / "qwen3-0.6b" / MODEL_FILENAME,
        )
        if p.is_file()
    ),
    PROJECT_ROOT / "models" / "qwen3-0.6b" / MODEL_FILENAME,
)


def _find_llama_server() -> Path:
    configured = os.environ.get("KAIROS_LLAMA_SERVER", "").strip()
    candidates = [Path(configured)] if configured else []
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    candidates.extend([
        APP_EXEC_DIR / "llama-server.exe",
        APP_EXEC_DIR / "bin" / "llama-server.exe",
        # PyInstaller onedir stores bundled binaries beside the frozen
        # Python runtime under sys._MEIPASS (the _internal directory).
        PROJECT_ROOT / "llama-server.exe",
        PROJECT_ROOT / "bin" / "llama-server.exe",
        PROJECT_ROOT / "tools" / "llama.cpp" / "build" / "bin" / "llama-server.exe",
        PROJECT_ROOT / "llama.cpp" / "build" / "bin" / "llama-server.exe",
        local / "Kairos" / "Synapse" / "bin" / "llama-server.exe",
        Path.home() / ".local" / "src" / "llama.cpp" / "build" / "bin" / "llama-server",
    ])
    discovered = shutil.which("llama-server.exe") or shutil.which("llama-server")
    if discovered:
        candidates.append(Path(discovered))
    return next((path for path in candidates if path.is_file()), candidates[0] if candidates else Path("llama-server.exe"))


LLAMA_SERVER = _find_llama_server()
SERVER_LOG = (
    Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    / "Kairos" / "Kairos Bar Synapse" / "logs" / "llama-server.log"
)


class SynapseRuntimeError(RuntimeError):
    """Raised when the local model cannot be started or queried."""


class SynapseRuntime:
    """Own one lazy llama-server process and its loopback-only chat endpoint."""

    def __init__(
        self, *, model_path: Path | None = None, server_path: Path | None = None,
        log_path: Path | None = None, platform_name: str | None = None,
        startup_timeout: float = 120.0,
    ) -> None:
        self.model_path = Path(model_path or MODEL_PATH)
        self.server_path = Path(server_path or LLAMA_SERVER)
        self.log_path = Path(log_path or SERVER_LOG)
        self.platform_name = os.name if platform_name is None else platform_name
        self.startup_timeout = max(1.0, float(startup_timeout))
        self._process: subprocess.Popen[bytes] | None = None
        self._port: int | None = None
        self._lock = threading.Lock()
        self._log_handle = None
        self._api_key: str | None = None
        self._api_key_file: Path | None = None

    @staticmethod
    def _reserve_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _remove_api_key_file(self) -> None:
        key_file, self._api_key_file = self._api_key_file, None
        self._api_key = None
        if key_file is not None:
            try:
                key_file.unlink(missing_ok=True)
            except OSError:
                LOGGER.warning("Could not remove temporary Synapse API key file: %s", key_file)

    def _spawn(self, command: list[str]):
        kwargs = {
            "stdin": subprocess.DEVNULL,
            "stdout": self._log_handle,
            "stderr": subprocess.STDOUT,
        }
        if self.platform_name == "nt":
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
            kwargs["creationflags"] = flags
        else:
            kwargs["start_new_session"] = True
        return subprocess.Popen(command, **kwargs)

    def _ensure_server(self) -> str:
        with self._lock:
            if self._process is not None and self._process.poll() is None and self._port:
                return f"http://127.0.0.1:{self._port}"
            if not self.model_path.is_file():
                raise SynapseRuntimeError(f"Modelo Qwen não encontrado: {self.model_path}")
            if not self.server_path.is_file():
                raise SynapseRuntimeError(
                    "O llama.cpp ainda não está instalado. Define KAIROS_LLAMA_SERVER ou instala llama-server.exe."
                )
            self._port = self._reserve_port()
            self._api_key = secrets.token_urlsafe(32)
            key_fd, key_path = tempfile.mkstemp(prefix="kairos-synapse-api-key-")
            if hasattr(os, "fchmod"):
                try:
                    os.fchmod(key_fd, 0o600)
                except OSError:
                    pass
            with os.fdopen(key_fd, "w", encoding="utf-8") as key_handle:
                key_handle.write(self._api_key + "\n")
            self._api_key_file = Path(key_path)
            command = [
                str(self.server_path), "--model", str(self.model_path),
                "--host", "127.0.0.1", "--port", str(self._port),
                "--ctx-size", "4096", "--threads", "4", "--threads-batch", "4",
                "--n-gpu-layers", "0", "--alias", "kairos-qwen3-0.6b",
                "--api-key-file", str(self._api_key_file),
            ]
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_handle = self.log_path.open("a", encoding="utf-8")
            self._log_handle.write("\n--- Kairos Synapse llama-server start ---\n")
            self._log_handle.flush()
            try:
                self._process = self._spawn(command)
            except OSError as exc:
                self._log_handle.close()
                self._log_handle = None
                self._remove_api_key_file()
                self._port = None
                raise SynapseRuntimeError(f"Não foi possível iniciar o llama-server: {exc}") from exc

        base_url = f"http://127.0.0.1:{self._port}"
        deadline = time.monotonic() + self.startup_timeout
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
        try:
            log_tail = "\n".join(self.log_path.read_text(encoding="utf-8").splitlines()[-18:])
        except OSError:
            log_tail = ""
        with self._lock:
            failed, self._process = self._process, None
            self._port = None
            if failed is not None:
                self._stop_process_group(failed, self.platform_name)
            if self._log_handle is not None:
                self._log_handle.close()
                self._log_handle = None
            self._remove_api_key_file()
        raise SynapseRuntimeError(f"O llama-server não ficou pronto ({last_error}).\n{log_tail}")

    def chat(self, messages: list[dict[str, str]]) -> str:
        base_url = self._ensure_server()
        payload = {
            "model": "kairos-qwen3-0.6b", "messages": messages,
            "temperature": 0.6, "top_p": 0.8, "max_tokens": 512,
            "stream": False, "chat_template_kwargs": {"enable_thinking": False},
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

    @staticmethod
    def _stop_process_group(process: subprocess.Popen[bytes], platform_name: str | None = None) -> None:
        platform_name = os.name if platform_name is None else platform_name
        if process.poll() is not None:
            return
        if platform_name == "nt":
            try:
                process.terminate()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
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
        with self._lock:
            process, self._process = self._process, None
            self._port = None
            if process is not None:
                self._stop_process_group(process, self.platform_name)
            if self._log_handle is not None:
                self._log_handle.close()
                self._log_handle = None
            self._remove_api_key_file()
