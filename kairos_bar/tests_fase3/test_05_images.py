#!/usr/bin/env python3
"""
TESTE 5 — Motor de Conversão de Imagens (Pillow)
==================================================
Objetivo: testar conversão entre PNG, JPG, WEBP e BMP usando Pillow,
incluindo preservação/remoção de transparência e tratamento de erros.

Este ficheiro é TEMPORÁRIO — Fase 3 de testes.
Não altera nenhum ficheiro existente do Kairos Bar.

Execução:
    python3 kairos_bar/tests_fase3/test_05_images.py
"""

import os
import time
import shutil
from PIL import Image, UnidentifiedImageError

TEST_DIR = "/tmp/kairos_test_images"


def setup_samples():
    if os.path.exists(TEST_DIR):
        shutil.rmtree(TEST_DIR)
    os.makedirs(TEST_DIR, exist_ok=True)

    # PNG com transparência (RGBA)
    png_path = os.path.join(TEST_DIR, "sample_alpha.png")
    img_rgba = Image.new("RGBA", (256, 256), (30, 144, 255, 180))
    img_rgba.save(png_path, "PNG")

    # JPG opaco (RGB)
    jpg_path = os.path.join(TEST_DIR, "sample.jpg")
    img_rgb = Image.new("RGB", (256, 256), (220, 80, 60))
    img_rgb.save(jpg_path, "JPEG", quality=90)

    # Ficheiro inválido (.txt disfarçado ou texto normal)
    bad_path = os.path.join(TEST_DIR, "invalido.txt")
    with open(bad_path, "w") as f:
        f.write("Isto não é uma imagem.")

    return png_path, jpg_path, bad_path


def convert_image(src_path, dst_path, target_fmt):
    t0 = time.monotonic()
    with Image.open(src_path) as img:
        has_alpha = img.mode in ("RGBA", "LA", "PA") or (
            img.mode == "P" and "transparency" in img.info
        )
        # JPG e BMP não suportam canal alfa -> compor sobre fundo branco
        if target_fmt.upper() in ("JPEG", "JPG", "BMP") and has_alpha:
            bg = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            out_img = bg
        elif target_fmt.upper() in ("JPEG", "JPG") and img.mode != "RGB":
            out_img = img.convert("RGB")
        else:
            out_img = img

        save_fmt = "JPEG" if target_fmt.upper() == "JPG" else target_fmt.upper()
        kwargs = {}
        if save_fmt in ("JPEG", "WEBP"):
            kwargs["quality"] = 90
        out_img.save(dst_path, save_fmt, **kwargs)

    elapsed = (time.monotonic() - t0) * 1000
    return os.path.getsize(dst_path), elapsed


def run_tests():
    print("=" * 60)
    print("FASE 3 — TESTE 5: Conversão de Imagens (Pillow)")
    print("=" * 60)
    png_path, jpg_path, bad_path = setup_samples()

    cases = [
        (png_path, os.path.join(TEST_DIR, "out_from_png.jpg"), "JPG"),
        (png_path, os.path.join(TEST_DIR, "out_from_png.webp"), "WEBP"),
        (png_path, os.path.join(TEST_DIR, "out_from_png.bmp"), "BMP"),
        (jpg_path, os.path.join(TEST_DIR, "out_from_jpg.png"), "PNG"),
        (jpg_path, os.path.join(TEST_DIR, "out_from_jpg.webp"), "WEBP"),
        (jpg_path, os.path.join(TEST_DIR, "out_from_jpg.bmp"), "BMP"),
    ]

    passed = 0
    for src, dst, fmt in cases:
        try:
            size, ms = convert_image(src, dst, fmt)
            with Image.open(dst) as check:
                print(
                    f"[PASS] {os.path.basename(src)} -> {fmt}: "
                    f"mode={check.mode}, size={check.size}, bytes={size}, {ms:.1f}ms"
                )
            passed += 1
        except Exception as e:
            print(f"[FAIL] {os.path.basename(src)} -> {fmt}: {e}")

    # Verificar preservação de transparência em WEBP
    with Image.open(os.path.join(TEST_DIR, "out_from_png.webp")) as w_img:
        alpha_ok = "A" in w_img.mode
        print(f"[CHECK] Transparência PNG->WEBP preservada: {alpha_ok} (mode={w_img.mode})")

    # Testar ficheiro incompatível
    try:
        convert_image(bad_path, os.path.join(TEST_DIR, "should_fail.png"), "PNG")
        print("[FAIL] Ficheiro inválido não levantou exceção!")
    except UnidentifiedImageError:
        print("[PASS] Ficheiro incompatível rejeitado com UnidentifiedImageError.")
        passed += 1
    except Exception as e:
        print(f"[FAIL] Exceção inesperada: {type(e).__name__}: {e}")

    print(f"\nResumo Teste 5: {passed}/{len(cases) + 1} verificações passaram.")
    return passed == len(cases) + 1


if __name__ == "__main__":
    ok = run_tests()
    raise SystemExit(0 if ok else 1)
