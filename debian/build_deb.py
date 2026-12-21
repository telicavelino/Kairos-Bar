#!/usr/bin/env python3
"""Build the two binary DEB targets using dpkg-deb and a temporary stage."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "dist" / "deb"
TARGETS = ("noble", "trixie")


def copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pyo", ".pytest_cache", "tests_fase3",
            "*.bak", "*.bak-*", "*.bak.*", "*.tmp", ".DS_Store"
        ),
    )


def build(target: str) -> Path:
    control_source = ROOT / "debian" / ("control" if target == "noble" else "control.trixie")
    if not control_source.is_file():
        raise FileNotFoundError(f"Missing target control file: {control_source}")
    version = next(
        (
            line.partition(":")[2].strip()
            for line in control_source.read_text(encoding="utf-8").splitlines()
            if line.startswith("Version:")
        ),
        None,
    )
    if not version:
        raise ValueError(f"Missing Version field in {control_source}")
    output_dir = OUTPUT_ROOT / target
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"kairos-bar_{version}_all.deb"
    if output.exists():
        raise FileExistsError(
            f"Refusing to replace an existing artifact: {output}; move it first if replacement is intended"
        )

    with tempfile.TemporaryDirectory(prefix=f"kairos-bar-deb-{target}-", dir="/tmp") as temporary:
        package_root = Path(temporary) / "kairos-bar"
        debian_dir = package_root / "DEBIAN"
        python_root = package_root / "usr" / "lib" / "python3" / "dist-packages"
        applications = package_root / "usr" / "share" / "applications"
        autostart = package_root / "etc" / "xdg" / "autostart"
        app_icon_root = package_root / "usr" / "share" / "icons" / "hicolor"
        docs = package_root / "usr" / "share" / "doc" / "kairos-bar"
        docs_subdir = docs / "docs"
        data_docs = package_root / "usr" / "share" / "kairos-bar"

        debian_dir.mkdir(parents=True)
        python_root.mkdir(parents=True)
        applications.mkdir(parents=True)
        autostart.mkdir(parents=True)
        app_icon_root.mkdir(parents=True)
        docs.mkdir(parents=True)
        docs_subdir.mkdir(parents=True)

        copy_tree(ROOT / "kairos_bar", python_root / "kairos_bar")
        launcher = package_root / "usr" / "bin" / "kairos-bar"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "debian" / "kairos-bar", launcher)
        launcher.chmod(0o755)

        shutil.copyfile(ROOT / "data" / "app.kairos.bar.synapse.desktop", applications / "app.kairos.bar.synapse.desktop")
        shutil.copyfile(ROOT / "data" / "kairos-bar-autostart.desktop", autostart / "kairos-bar.desktop")
        icon_source_root = ROOT / "assets" / "hicolor"
        for icon_size in ("16x16", "24x24", "32x32", "48x48", "64x64", "128x128", "256x256", "512x512"):
            source_icon = icon_source_root / icon_size / "apps" / "app.kairos.bar.png"
            if not source_icon.is_file():
                raise FileNotFoundError(f"Missing application icon asset: {source_icon}")
            destination_icon = app_icon_root / icon_size / "apps" / source_icon.name
            destination_icon.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_icon, destination_icon)
        shutil.copyfile(ROOT / "debian" / "copyright", docs / "copyright")
        shutil.copyfile(ROOT / "LICENSE", docs / "LICENSE")
        shutil.copyfile(ROOT / "THIRD_PARTY_NOTICES.md", docs / "THIRD_PARTY_NOTICES.md")
        shutil.copyfile(ROOT / "README.md", docs / "README.md")
        shutil.copyfile(ROOT / "docs" / "linux-compatibility.md", docs_subdir / "linux-compatibility.md")
        shutil.copyfile(ROOT / "docs" / "distribution-linux.md", docs_subdir / "distribution-linux.md")
        shutil.copyfile(ROOT / "docs" / "compatibility-matrix.md", docs_subdir / "compatibility-matrix.md")

        (data_docs / "icons").mkdir(parents=True)
        shutil.copyfile(ROOT / "kairos_bar" / "assets" / "icons" / "LICENSE", data_docs / "icons" / "LICENSE")
        shutil.copyfile(ROOT / "kairos_bar" / "assets" / "icons" / "ATTRIBUTION.md", data_docs / "icons" / "ATTRIBUTION.md")
        (data_docs / "holy-touch").mkdir(parents=True)
        shutil.copyfile(ROOT / "kairos_bar" / "data" / "holy_touch" / "ATTRIBUTION.md", data_docs / "holy-touch" / "ATTRIBUTION.md")

        shutil.copyfile(control_source, debian_dir / "control")
        environment = dict(os.environ)
        subprocess.run(
            ["dpkg-deb", "--root-owner-group", "--build", str(package_root), str(output)],
            check=True,
            cwd=ROOT,
            env=environment,
        )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS, help="Ubuntu Noble or Debian Trixie target")
    args = parser.parse_args()
    try:
        artifact = build(args.target)
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"DEB build failed: {error}", file=sys.stderr)
        return 1
    print(artifact)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
