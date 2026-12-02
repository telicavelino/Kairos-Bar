#!/usr/bin/env python3
"""
TESTE 6 — Motor de Conversão de Vídeos (FFmpeg subprocess)
============================================================
Objetivo: testar disponibilidade do binário ffmpeg, geração de vídeo
de amostra, parsing de progresso em tempo real, conversão MP4/MKV/WEBM
e cancelamento limpo do processo em segundo plano.

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_06_video.py
"""

import os
import re
import shutil
import subprocess
import time

TEST_DIR = "/tmp/kairos_test_video"
TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def find_ffmpeg():
    """Procura ffmpeg no PATH ou em localizações padrão."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    for candidate in ("/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def parse_time_seconds(line):
    m = TIME_RE.search(line)
    if not m:
        return None
    h, mn, s = float(m.group(1)), float(m.group(2)), float(m.group(3))
    return h * 3600 + mn * 60 + s


def run_ffmpeg_with_progress(cmd, total_duration=None, cancel_after=None):
    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        bufsize=1,
    )
    progress_updates = []
    cancelled = False

    try:
        while True:
            if cancel_after and (time.monotonic() - t0) >= cancel_after:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                cancelled = True
                break

            line = proc.stderr.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue
            sec = parse_time_seconds(line)
            if sec is not None:
                pct = min(100.0, (sec / total_duration) * 100.0) if total_duration else None
                progress_updates.append((sec, pct))
    finally:
        if proc.stderr:
            proc.stderr.close()

    rc = proc.wait()
    elapsed = time.monotonic() - t0
    return rc, progress_updates, cancelled, elapsed


def run_tests():
    print("=" * 60)
    print("FASE 3 — TESTE 6: Conversão de Vídeo (FFmpeg)")
    print("=" * 60)

    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        print("[SKIP/BLOCKED] Binário 'ffmpeg' não encontrado no PATH nem em /usr/bin/ffmpeg.")
        print("Nota: na fase de verificação apenas foram detetados binários dentro de runtimes Flatpak.")
        return False

    print(f"[INFO] FFmpeg encontrado em: {ffmpeg_bin}")
    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)
    os.makedirs(TEST_DIR, exist_ok=True)

    sample_mp4 = os.path.join(TEST_DIR, "sample.mp4")
    # Criar amostra de 4 segundos (320x240)
    gen_cmd = [
        ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=4:size=320x240:rate=24",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", sample_mp4,
    ]
    res = subprocess.run(gen_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[FAIL] Falha ao criar amostra MP4: {res.stderr[-300:]}")
        return False
    print(f"[PASS] Amostra criada: {sample_mp4} ({os.path.getsize(sample_mp4)} bytes)")

    # 1. MP4 -> MKV (remux rápido)
    out_mkv = os.path.join(TEST_DIR, "out.mkv")
    rc, updates, _, dt = run_ffmpeg_with_progress(
        [ffmpeg_bin, "-y", "-i", sample_mp4, "-c", "copy", out_mkv],
        total_duration=4.0,
    )
    print(f"[{'PASS' if rc == 0 else 'FAIL'}] MP4 -> MKV (remux): rc={rc}, updates={len(updates)}, {dt:.2f}s")

    # 2. MP4 -> WEBM (transcode VP8/VP9 se disponível)
    out_webm = os.path.join(TEST_DIR, "out.webm")
    rc2, updates2, _, dt2 = run_ffmpeg_with_progress(
        [ffmpeg_bin, "-y", "-i", sample_mp4, "-c:v", "libvpx", out_webm],
        total_duration=4.0,
    )
    print(f"[{'PASS' if rc2 == 0 else 'FAIL'}] MP4 -> WEBM: rc={rc2}, updates={len(updates2)}, {dt2:.2f}s")

    # 3. Cancelamento a meio de uma conversão mais longa
    out_cancel = os.path.join(TEST_DIR, "cancel.mp4")
    rc3, _, cancelled, dt3 = run_ffmpeg_with_progress(
        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=20:size=640x480:rate=30", out_cancel],
        total_duration=20.0,
        cancel_after=1.0,
    )
    print(f"[{'PASS' if cancelled else 'FAIL'}] Cancelamento: cancelled={cancelled}, rc={rc3}, {dt3:.2f}s")

    return rc == 0 and cancelled


if __name__ == "__main__":
    ok = run_tests()
    raise SystemExit(0 if ok else 1)
