#!/usr/bin/env python3
"""
TESTE 7 — Motor de Conversão de Documentos (LibreOffice headless)
==================================================================
Objetivo: testar conversão DOCX/ODT/TXT -> PDF e tratamento de erros
com LibreOffice em modo --headless.

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_07_docs.py
"""

import os
import shutil
import subprocess
import time
import zipfile

TEST_DIR = "/tmp/kairos_test_docs"


def find_libreoffice():
    for name in ("libreoffice", "soffice"):
        path = shutil.which(name)
        if path:
            return path
    return None


def create_minimal_odt(path):
    """Cria um ODT mínimo válido sem dependências externas."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr(
            "META-INF/manifest.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
            '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
            '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            "</manifest:manifest>",
        )
        z.writestr(
            "content.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">'
            "<office:body><office:text><text:p>Teste Fase 3 Kairos Bar ODT</text:p></office:text></office:body>"
            "</office:document-content>",
        )


def run_tests():
    print("=" * 60)
    print("FASE 3 — TESTE 7: Conversão de Documentos (LibreOffice)")
    print("=" * 60)

    lo_bin = find_libreoffice()
    if not lo_bin:
        print("[SKIP/BLOCKED] LibreOffice não encontrado no PATH.")
        return False

    print(f"[INFO] LibreOffice encontrado em: {lo_bin}")

    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)
    os.makedirs(TEST_DIR, exist_ok=True)

    txt_path = os.path.join(TEST_DIR, "sample.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("Kairos Bar — Teste Fase 3\nLinha 2 de texto.\n")

    odt_path = os.path.join(TEST_DIR, "sample.odt")
    create_minimal_odt(odt_path)

    profile_dir = os.path.join(TEST_DIR, "lo_profile")
    os.makedirs(profile_dir, exist_ok=True)

    passed = 0
    cases = [
        (txt_path, "pdf", "sample.pdf"),
        (odt_path, "pdf", "sample.pdf"),
        (odt_path, "txt", "sample.txt"),
    ]

    for idx, (src, fmt, expected_name) in enumerate(cases):
        out_sub = os.path.join(TEST_DIR, f"out_{idx}")
        os.makedirs(out_sub, exist_ok=True)
        t0 = time.monotonic()
        cmd = [
            lo_bin,
            "--headless",
            "--norestore",
            f"-env:UserInstallation=file://{profile_dir}",
            "--convert-to",
            fmt,
            "--outdir",
            out_sub,
            src,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        dt = time.monotonic() - t0
        out_file = os.path.join(out_sub, expected_name)
        ok = res.returncode == 0 and os.path.isfile(out_file) and os.path.getsize(out_file) > 0
        size = os.path.getsize(out_file) if os.path.isfile(out_file) else 0
        print(
            f"[{'PASS' if ok else 'FAIL'}] {os.path.basename(src)} -> {fmt}: "
            f"rc={res.returncode}, bytes={size}, {dt:.2f}s"
        )
        if not ok and res.stderr:
            print(f"       stderr: {res.stderr.strip()[:200]}")
        if ok:
            passed += 1

    # Testar ficheiro inexistente
    res_err = subprocess.run(
        [lo_bin, "--headless", f"-env:UserInstallation=file://{profile_dir}",
         "--convert-to", "pdf", "--outdir", TEST_DIR, os.path.join(TEST_DIR, "nao_existe.odt")],
        capture_output=True,
        text=True,
        timeout=15,
    )
    err_handled = res_err.returncode != 0 or not os.path.exists(os.path.join(TEST_DIR, "nao_existe.pdf"))
    print(f"[{'PASS' if err_handled else 'FAIL'}] Ficheiro inexistente tratado sem crash (rc={res_err.returncode})")
    if err_handled:
        passed += 1

    print(f"\nResumo Teste 7: {passed}/{len(cases) + 1} verificações passaram.")
    return passed == len(cases) + 1


if __name__ == "__main__":
    ok = run_tests()
    raise SystemExit(0 if ok else 1)
