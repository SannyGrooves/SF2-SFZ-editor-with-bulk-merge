# SF Forge 1.0.0

SF Forge opens whole folders of **SF2, SF3 and SFZ** soundfonts, lets you edit them, and
combines the presets you tick into **one SF2 or SFZ bank**. These installers contain
everything the app needs. You do not have to install Python.

## Download

| Your computer | File |
|---|---|
| Windows 10 (1809 or newer) or 11, 64-bit | [SF-Forge-1.0.0-Windows-x64-Setup.exe](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/download/v1.0.0/SF-Forge-1.0.0-Windows-x64-Setup.exe) |
| Mac with an M1 or newer chip, macOS 12 or newer | [SF-Forge-1.0.0-macOS-Apple-Silicon.dmg](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/download/v1.0.0/SF-Forge-1.0.0-macOS-Apple-Silicon.dmg) |
| Mac with an Intel chip, macOS 12 or newer | [SF-Forge-1.0.0-macOS-Intel.dmg](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/download/v1.0.0/SF-Forge-1.0.0-macOS-Intel.dmg) |
| Ubuntu 22.04+, Debian 12+, Mint 21+ (64-bit Intel/AMD) | [sf-forge_1.0.0_amd64.deb](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/download/v1.0.0/sf-forge_1.0.0_amd64.deb) |
| Other Linux with glibc 2.35 or newer, such as Fedora or Arch (64-bit Intel/AMD) | [SF-Forge-1.0.0-Linux-x86_64.tar.gz](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/download/v1.0.0/SF-Forge-1.0.0-Linux-x86_64.tar.gz) |

`SHA256SUMS.txt` holds the checksums of all files.

## Install

The installers are not signed with a paid Apple or Microsoft certificate, so Windows and
macOS show a warning the first time.

### Windows

1. Run the `Setup.exe` file. If SmartScreen says "Windows protected your PC", click
   **More info**, then **Run anyway**.
2. Choose whether to install for yourself (no administrator rights needed) or for everyone.
3. Start **SF Forge** from the Start menu.

The installer can also add a desktop shortcut, an "Open with" entry for `.sf2`, `.sf3` and
`.sfz` files, and the `sfforge` command to your PATH. To remove SF Forge, use
**Settings → Apps**.

### macOS

1. Open the `.dmg` file and drag **SF Forge** onto **Applications**.
2. Open SF Forge once. macOS says that it cannot check the app. Close that message.
3. Go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
   On macOS 12 to 14 you can instead right-click the app and choose **Open**.

You only do this once. To remove SF Forge, drag it from Applications to the Trash.

### Ubuntu, Debian, Mint

```sh
sudo apt install ./sf-forge_1.0.0_amd64.deb
```

Remove it with `sudo apt remove sf-forge`.

### Other Linux

```sh
tar -xzf SF-Forge-1.0.0-Linux-x86_64.tar.gz
./SF-Forge-1.0.0-Linux-x86_64/install.sh
```

This installs into `~/.local`, for you only. For every user, run
`sudo ./SF-Forge-1.0.0-Linux-x86_64/install.sh /usr/local`. Remove it with `sf-forge-uninstall`.

## Use

1. Click **Import folder** or drag soundfonts onto the window.
2. Tick the banks and presets you want.
3. Press **Combine ticked → one bank** (`Ctrl+M`, or `Cmd+M` on a Mac).

The command line tool is included as `sfforge`:

```sh
sfforge merge MySoundfonts -o All.sf2
```

On Windows it is in the install folder. On a Mac it is
`/Applications/SF Forge.app/Contents/MacOS/sfforge`.

The full guide is in the
[project README](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge#how-to-use-the-editor).

## Good to know

- There is no installer for Windows or Linux on ARM.
- SF Forge does not update itself. Install a newer version over the old one.
- Licenses of the included Qt, FFmpeg, libsndfile, NumPy and Python are in
  `THIRD-PARTY-NOTICES.txt` and the `licenses` folder inside the app.

To build the installers yourself, see
[BUILDING.md](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/blob/main/installers/BUILDING.md).
