# SF Forge: combine hundreds of SF2 and SFZ soundfonts into one bank

SF Forge opens whole folders of **SF2, SF3 and SFZ** soundfonts at once, lets you edit
them, and **combines the presets you tick into ONE SF2 bank or ONE SFZ bank**. Bank and
program numbers come out clean, and every duplicate sample is stored once. It writes
standard SoundFont 2.01/2.04 and SFZ files, the formats read by players such as
FluidSynth, LinuxSampler, sfizz and Sforzando.

![SF Forge editor: six open banks with tick boxes in the workspace tree, and the Grand Piano instrument's generator × zone table](docs/images/editor-instrument.png)

## Highlights

Measured on one Windows PC with a folder of 90 free GM/GS soundfonts:

| | |
|---|---|
| **90 banks, 6.4 GB, 16,508 presets** | open in the editor in under 7 seconds |
| **About 1 minute** | to combine all 90 into SF2, with no bank/program collisions |
| **37,710 duplicate samples** | found and stored only once |
| **46% fewer instrument generators** | after the lossless clean-up; every preset sounds the same |
| **640 of 640** | randomly checked output samples bit-identical to their source |

- **Bulk import**: files, whole folder trees, or drag & drop. SF2 sample data is
  memory-mapped, not copied.
- **No collisions**: three numbering strategies, drum kits kept in bank 128, and a report
  of every preset that moved.
- **Four output layouts**: one `.sf2`; an SFZ folder; one `.sfz` switched by program
  change; one `.sfz` switched by keyswitches.
- **Never stuck at format limits**: an SF2 has room for at most 65,535 zones/generators and 4 GB.
  Bigger banks are optimized losslessly and, if still too big, split into `_part1`,
  `_part2`, … files. Polyphone refuses to save such a bank.
- **A real editor**: Polyphone-style generator × zone tables, sample waveform with loop
  points and playback, undo/redo.

A product page lives in [`docs/index.html`](docs/index.html). Turn on GitHub Pages with
the `docs/` folder as its source to publish it.

## Screenshots

| Combine dialog | Combined bank in the editor |
|---|---|
| ![Combine dialog with numbering options, deduplication, optimizer and SF2 output](docs/images/combine-sf2.png) | ![The combined bank open in the editor: ten renumbered presets and the merge report](docs/images/combined-bank.png) |
| **Sample page** | **Single-file SFZ output** |
| ![Sample page: stereo pad sample with its waveform and loop region](docs/images/editor-sample.png) | ![Combine dialog set to one .sfz file selected by MIDI program change](docs/images/combine-sfz.png) |

The banks in the screenshots are synthesized demo files made by `tools/demo_assets.py`;
`tools/make_screenshots.py` re-renders every image.

## Install

Download an installer for Windows, macOS or Linux from the
[latest release](https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge/releases/latest).
[`installers/README.md`](installers/README.md) explains each one.

### Run from source

You need Python 3.10 or newer.

```powershell
git clone https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge.git
cd SF2-SFZ-editor-with-bulk-merge
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On macOS or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.
`numpy` is the only requirement for the command line. The editor needs `PySide6-Essentials`,
and `soundfile` handles FLAC/OGG/AIFF samples in SFZ libraries and SF3 banks.

## How to use the editor

Start it:

```powershell
.\.venv\Scripts\python.exe -m sfforge
```

You can also double-click `run_gui.pyw`, or open files straight away with
`python -m sfforge gui MyBank.sf2 D:\SFZ`.

### Combine many soundfonts into one bank

1. **Open your soundfonts.** Use **Open files** (any mix of `.sf2`, `.sf3`, `.sfz`), or
   **Import folder** to load everything in a folder and its sub-folders. You can also drag
   files and folders onto the window. Each file appears as a bank in the workspace tree.
2. **Tick what you want.** Every bank and every preset has a tick box, and all are ticked
   when they open. Untick a bank to drop all its presets, or untick single presets. The
   **Filter presets…** box searches across all open banks; ticking a bank while a filter is
   active ticks only the presets you can see. The counter under the tree shows how many
   presets will be combined.
3. **Press Combine ticked → one bank** (`Ctrl+M`) and choose:
   - **Bank name** for the new bank.
   - **Preset numbering**:
     - *One bank number per source file* (recommended): file 1 → bank 0, file 2 → bank 1, …
     - *Keep original bank/program*: only presets that clash move to the next free slot.
     - *Renumber everything*: 0 to 127, then the next bank.
   - **Keep drum kits in bank 128**, **store identical samples / instruments once** and
     **optimize generators** are on by default. Leave them on unless you have a reason not to.
   - **Output**:
     - *SF2 bank*: one `.sf2` file, auto-split if it exceeds the SF2 limits.
     - *SFZ, folder*: one `.sfz` per preset + `samples/`. Works in every SFZ player.
     - *SFZ, ONE file, program change*: every preset as a `<master>` block with `loprog`/`hiprog`.
     - *SFZ, ONE file, keyswitches*: every preset selected by a low key (`sw_last`), starting
       at the key you choose.
   - **Sample resolution**: keep the source resolution, or force 16-bit (smallest, most
     compatible) or 24-bit.
4. Click **Combine & export** to write the files now. **Combine & open in editor** opens
   the new bank in the workspace first, so you can check or rename presets, then
   **Save as SF2** or **Export**.

The new bank's page lists what happened: how many presets, instruments and samples, the
duplicates removed, and the presets that were renumbered.

### Edit a bank

- **Bank** (click the bank row): name, author, copyright, comment, import notes,
  and *Remove unused instruments & samples*.
- **Preset / instrument**: name, bank and program, and a table with one column per zone
  (plus *Global*). Type values with units, such as `0.5 s`, `-3 dB`, `C2-G4` or
  `2000 Hz`. A plain number is taken as the raw SF2 value. To change many cells at once,
  select them, type a value in the box above the table, and click **Set selected cells**.
  **Add zones…** and **Remove selected zones** change the zone list.
- **Sample**: name, sample rate, root key, pitch correction, loop start/end, the waveform
  with the loop marked, and **Play** / **Stop**.
- **Undo / redo** (`Ctrl+Z` / `Ctrl+Y`) covers every edit. **Delete** removes the selected
  preset, instrument or sample. **Tools → Optimize generators** cleans up a bank
  losslessly. **Tools → SFZ import options** controls keyswitch splitting, release
  triggers and round robins.
- **Save** (`Ctrl+S`) writes an SF2 back to its file. **Export** (`Ctrl+E`) writes SF2 or
  SFZ, either the whole bank or only its ticked presets.

## How to use the command line

```powershell
# What's inside?
python -m sfforge info -p MyBank.sf2 Strings.sfz

# Convert one file
python -m sfforge convert Piano.sfz Piano.sf2
python -m sfforge convert GeneralUser.sf2 out\GeneralUser_sfz          # folder of .sfz
python -m sfforge convert GeneralUser.sf2 out\GU\GeneralUser.sfz        # one big .sfz (program change)

# Combine many files and folders into ONE bank
python -m sfforge merge D:\Soundfonts D:\SFZ\Pianos -o All.sf2 --report All.txt
python -m sfforge merge a.sf2 b.sfz c.sf2 -o out\Combined --layout folder
python -m sfforge merge D:\SFZ -o out\Combined\Combined.sfz --layout single-keyswitch --keyswitch-start 0
```

The output type follows `-o`: a name ending in `.sf2` writes SF2. A folder writes SFZ
(folder layout). A name ending in `.sfz` writes one SFZ file (program change unless you
pass `--layout single-keyswitch`).

`merge` options: `--numbering per-file-bank|keep|sequential`, `--start-bank N`,
`--no-drum-bank`, `--no-dedupe`, `--no-optimize`, `--prefix-names`, `--bits 16|24`,
`--no-split`, `--name "Bank name"`, `--report file.txt`, `-v`. SFZ import options:
`--no-keyswitch-split`, `--release-triggers`, `--all-round-robins`.

## How SFZ and SF2 are mapped

| SFZ | SF2 | Notes |
|---|---|---|
| `lokey/hikey/key`, `lovel/hivel` | keyRange, velRange | |
| `pitch_keycenter`, `transpose`, `tune`, `pitch_keytrack` | root key / overridingRootKey, coarse/fineTune, scaleTuning | |
| `volume`, `amplitude`, `pan`, `width`, `position` | initialAttenuation (EMU 0.4 dB scale), pan | stereo → L/R zones |
| `ampeg_*` | volume envelope | sustain % ↔ cB |
| `fileg_*` / `pitcheg_*` + depth | modulation envelope → filter / pitch | SF2 has one mod envelope |
| `amplfo_*`, `fillfo_*` / `pitchlfo_*` | mod LFO / vibrato LFO | |
| `cutoff`, `resonance` (`lpf_*`) | initialFilterFc, initialFilterQ | other filter types are dropped |
| `loop_mode`, `loop_start/end`, `offset`, `end` | sampleModes, sample loop + address offsets | `one_shot` → long release |
| `group` + `off_by` (same number) | exclusiveClass | |
| `effect1` / `effect2` | reverb / chorus send | |
| `amp_veltrack` | velocity→attenuation modulator | |
| `sw_last` keyswitches | one preset per articulation | optional |
| `loprog/hiprog` | one preset per program | |
| `trigger=release`, `lorand/hirand`, `seq_position` | skipped by default | SF2 cannot do them; each skip is listed in the import notes |

SF2 → SFZ export works the other way round. Preset-level generators are added to the
instrument values, as the SF2 spec defines. Linked stereo pairs become a single stereo
WAV region. Modulators other than velocity→volume are reported as not exported.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The 18 tests cover:
- SF2 read → write round trips, with identical structure and bit-identical audio
- SFZ import of every supported feature, plus SFZ export and re-import
- stereo and 24-bit samples
- all SFZ layouts
- merge numbering and deduplication, and proof that the optimizer is lossless
- splitting at the SF2 limits
- saving over a file whose samples are still memory-mapped
- a headless run of the GUI: open, edit, undo/redo, combine, save

## Project layout

```
sfforge/
  core/            no GUI dependency
    generators.py  SF2 generator table (defaults, ranges, units)
    units.py       timecents / cents / cB / Hz / note-name conversions
    model.py       Bank / Preset / Instrument / Sample / Zone, lazy sample data
    sf2_reader.py  sf2_writer.py   SoundFont 2.01/2.04 (+ SF3 read)
    sfz_reader.py  sfz_writer.py   SFZ import / export (3 layouts)
    audio.py       WAV reader/writer with smpl loops; FLAC/OGG via soundfile
    importer.py    bulk file/folder scanning
    merge.py       combine banks, dedupe, renumber, SF2-limit splitting
    optimize.py    lossless generator optimizer
    export.py      save as SF2 (auto-split) or SFZ
  gui/             PySide6 editor (main window, editor pages, combine dialog)
  cli.py           command line
tools/
  demo_assets.py      synthesized demo library (used for screenshots)
  make_screenshots.py renders docs/images from the real GUI, offscreen
installers/        Windows, macOS and Linux installers (see installers/BUILDING.md)
docs/
  index.html       product page (GitHub Pages ready)
  images/          screenshots
tests/
```

## How it relates to Polyphone

Polyphone (C++/Qt, GPL-3.0) is a full soundfont editor with synthesis, recording, and
many editing tools. SF Forge follows its data model and conversion rules, written fresh
in Python. No Polyphone source code is copied.

| Polyphone | SF Forge |
|---|---|
| `core/model`: soundfont / sample / instrument / preset / division | `core/model.py` (object references instead of indices, which makes merging easy) |
| `core/input` + `synth_core/sf2reader`, `sfzreader`, `sfzparameterregion` | `sf2_reader.py`, `sfz_reader.py` (same opcode→generator rules, e.g. the EMU 0.4 dB attenuation factor and `one_shot` → long release) |
| `core/output/sf`, `core/output/sfz` (`conversion_sfz`, `sfzparamlist`, `balanceparameters`) | `sf2_writer.py`, `sfz_writer.py` (preset + instrument flattening, stereo pairing) |
| `core/action*` undo/redo | `BankDoc` snapshot undo/redo |
| `editor/` table pages | `gui/editors.py` generator × zone tables |
| one soundfont per tab; elements copied between soundfonts by drag & drop | **bulk merge engine**: dedupe, renumbering strategies, lossless optimizer, SF2 limit splitting, single-file SFZ banks |

Not included (yet): a built-in synthesizer or MIDI keyboard, sample editing tools
(trim, loop finder, EQ), modulator editing, and DLS/sfArk/GrandOrgue import.
