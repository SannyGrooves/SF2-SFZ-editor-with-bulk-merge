# Building the installers

Each system builds its own installer. With Python 3.13:

```sh
python -m pip install -r installers/requirements-build.txt
python installers/build.py
```

The result is in `dist/installers/`. Windows also needs
[Inno Setup 6](https://jrsoftware.org/isdl.php).

[`installers.yml`](../.github/workflows/installers.yml) does this on GitHub for every push that
changes the app or this folder: it builds on Windows, both kinds of Mac and Linux, installs
each result, tests the installed copy with `test_install.py` and keeps the files on the run's page.

## Publish a new version

1. Change the version in `sfforge/__init__.py`, `pyproject.toml` and `installers/README.md`.
2. Commit, then push a tag with the same number:

   ```sh
   git tag v1.0.1
   git push origin v1.0.1
   ```

GitHub then builds everything again and publishes the release, with `installers/README.md` as
its text.

## Files

| | |
|---|---|
| `build.py` | builds the installer for the current system |
| `sfforge.spec` | PyInstaller recipe: editor + command line tool in one folder |
| `launch_gui.py`, `launch_cli.py` | entry points of the packaged programs |
| `windows/sfforge.iss` | Inno Setup script |
| `macos/make_dmg.sh` | disk image; set `CODESIGN_IDENTITY` to sign with an Apple certificate |
| `linux/make_packages.sh`, `linux/install.sh` | `.deb` package, and `.tar.gz` with its installer |
| `assets/` | icon, drawn by `make_icon.py` |
| `test_install.py` | tests an installed copy |
