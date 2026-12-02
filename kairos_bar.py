#!/usr/bin/env python3
"""Compatibility-friendly executable for the Kairos-Bar project."""

from kairos_bar.core.application import main


if __name__ == "__main__":
    raise SystemExit(main())
