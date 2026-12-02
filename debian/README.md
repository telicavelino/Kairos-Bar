# Linux DEB packaging

This directory builds two binary packages from the same Python source tree:

- `control` — Ubuntu Noble 24.04, also used for Zorin OS 18 and Linux Mint 22.x.
- `control.trixie` — Debian Trixie 13, used for Parrot OS 7; it adds the GTK4
  Layer Shell runtime required by the default Wayland session.

Build one target with `python3 debian/build_deb.py noble` or
`python3 debian/build_deb.py trixie`. The builder stages only application files
under a fresh `/tmp` directory and uses the already available `dpkg-deb`; it
does not call pip or setuptools, modify the development virtualenv, or install
packages. It refuses to overwrite an existing output file.

The application is copied as pure Python source into the system Python
`dist-packages` directory. Therefore the wheel build requirement
`setuptools>=77.0.3` is not a runtime or DEB-build dependency. The Ubuntu Noble
archive's older setuptools version is irrelevant to this direct binary-package
staging method; Trixie's newer version is also not invoked. Wheel and sdist
builds continue to use the existing PEP 517 build configuration.

GTK4, PyGObject, Cairo, NumPy, Xlib and (on Trixie) GTK4 Layer Shell are native
distribution dependencies. Optional converters and desktop services are not
hard dependencies. See `docs/distribution-linux.md` for installation guidance
and `docs/compatibility-matrix.md` for validation limits.
