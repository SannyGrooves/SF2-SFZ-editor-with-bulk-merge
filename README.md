# SF Forge — SF2 / SFZ editor & bulk bank combiner

SF Forge opens many **SF2, SF3 and SFZ** soundfonts at once, lets you edit them, and
**combines everything you tick into ONE big SF2 bank or ONE SFZ bank** for soundfont
players such as FluidSynth, LinuxSampler, sfizz, Sforzando, Polyphone and DAW SF2 players.

Its design follows [Polyphone](https://github.com/davy7125/polyphone) (see
[How it relates to Polyphone](#how-it-relates-to-polyphone)), rewritten in Python with
bulk merging as the main feature.

## Features

**Bulk import**
- Open any number of `.sf2` / `.sf3` / `.sfz` files, or a whole folder tree (recursive),
  from the toolbar, the command line, or by dragging files and folders onto the window.
- SF2 sample data is memory-mapped, not copied, so a 6 GB folder of banks opens in seconds.
- SFZ import handles `<control>/<global>/<master>/<group>/<region>` inheritance,
  `#define`, `#include`, `default_path`, note names (`c#4`), comments, sample paths with
  spaces, Windows `\` paths, and case-insensitive path matching.
- Stereo WAV/FLAC samples become linked left/right SF2 samples. 24-bit audio is kept
  (SF2 `sm24` chunk).

**Combine into one bank (main feature)**
- Tick whole banks or single presets in the workspace tree, then press **Combine**.
- Preset numbering, so no two presets collide:
  - `per-file-bank` (default): each source file, and each bank inside it, gets its own bank number
  - `keep`: keep the original bank:program numbers and move only the presets that collide
  - `sequential`: number every preset 0..127, then continue in the next bank
  - Drum kits stay in bank 128 (optional).
- Identical samples and instruments are stored once (content hashing), so combining
  several versions of a GM bank does not duplicate the shared audio.
- **SF2 output**: one `.sf2` file. If the result goes over the SF2 format limits (65,535
  zones, generators or samples, or 4 GB), it is split into `name_part1.sf2`,
  `name_part2.sf2`, … unless you turn auto-split off.
- **SFZ output**, three layouts:
  - `folder`: one `.sfz` per preset plus a shared `samples/` folder. Works in every SFZ player.
  - `single-programs`: ONE `.sfz` with every preset as a `<master>` block, chosen by MIDI
    program change (`loprog`/`hiprog`).
  - `single-keyswitch`: ONE `.sfz`, presets chosen by keyswitches (`sw_last` with `sw_label`).
- A merge report lists each preset's new `bank:program` number and the file it came from.

**Editor** (Polyphone-style)
- Workspace tree: banks → presets / instruments / samples.
- Preset and instrument pages show a **generator × zone table** with a global column.
  Values use real units (`0.25 s`, `-3 dB`, `C2-G4`, `2000 Hz`). Select many cells and
  set or clear them in one go. Add and remove zones.
- Sample page: name, sample rate, root key, pitch correction, loop points, waveform view
  with the loop marked, and playback.
- Bank info (name, author, copyright, comment…), *remove unused elements*, delete elements.
- Undo / redo for every edit, Save / Save as SF2 / Export as SF2 or SFZ.

## Install

Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`numpy` is the only requirement for the command line. `PySide6-Essentials` is needed for
the GUI, and `soundfile` for FLAC/OGG/AIFF samples in SFZ libraries and for SF3 banks.

## Run the editor

```powershell
.\.venv\Scripts\python.exe -m sfforge
```

You can also double-click `run_gui.pyw`, or run `python -m sfforge gui file1.sf2 folder/`.

Typical workflow: **Import folder…** → untick what you don't want (the filter box helps) →
**Combine ticked → one bank** → choose numbering, SF2 or SFZ, and where to save →
**Combine & export**. You can also pick **Combine & open in editor** to fine-tune the
merged bank before saving it.

## Command line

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

Useful `merge` options: `--numbering per-file-bank|keep|sequential`, `--start-bank N`,
`--no-drum-bank`, `--no-dedupe`, `--prefix-names`, `--bits 16|24`, `--no-split`,
`--name "Bank name"`. SFZ import options: `--no-keyswitch-split`, `--release-triggers`,
`--all-round-robins`.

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
instrument values, as the SF2 spec defines. Linked stereo pairs become a single stereo WAV
region. Modulators other than velocity→volume are reported as not exported.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Checked at scale with 90 real GM/GS banks (6.4 GB, 16,508 presets): the GUI opens all of
them in a few seconds. `sfforge merge` combines them in about a minute, storing 37,710
duplicate samples once and removing 634,654 redundant generators without changing the
sound. Because the SF2 format allows at most 65,535 instrument generators per file, the
result is 16 `.sf2` parts with no bank/program collisions between them. A random
sample of 640 output samples was bit-identical to the source audio. For comparison,
Polyphone refuses to save a bank that exceeds these limits.

The tests check: SF2 read→write round trips (identical structure and bit-identical audio),
SFZ import of every supported feature, SFZ export and re-import, stereo and 24-bit
handling, all three single-file/folder layouts, merge numbering and deduplication,
splitting at the SF2 limits, saving over a file whose samples are still memory-mapped,
and a headless run of the GUI (open, edit, undo/redo, combine, save).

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
    export.py      save as SF2 (auto-split) or SFZ
  gui/             PySide6 editor (main window, editor pages, combine dialog)
  cli.py           command line
tests/
```

## How it relates to Polyphone

Polyphone (C++/Qt, GPL-3.0) is a full soundfont editor with synthesis, recording, and many
editing tools. SF Forge borrows its data model and its conversion rules, written fresh in
Python. No Polyphone source code is copied.

| Polyphone | SF Forge |
|---|---|
| `core/model` – soundfont / sample / instrument / preset / division | `core/model.py` (object references instead of indices, which makes merging easy) |
| `core/input` + `synth_core/sf2reader`, `sfzreader`, `sfzparameterregion` | `sf2_reader.py`, `sfz_reader.py` (same opcode→generator rules, e.g. the EMU 0.4 dB attenuation factor and `one_shot` → long release) |
| `core/output/sf`, `core/output/sfz` (`conversion_sfz`, `sfzparamlist`, `balanceparameters`) | `sf2_writer.py`, `sfz_writer.py` (preset + instrument flattening, stereo pairing) |
| `core/action*` undo/redo | `BankDoc` snapshot undo/redo |
| `editor/` table pages | `gui/editors.py` generator × zone tables |
| one soundfont per tab; elements copied between soundfonts by drag & drop | **bulk merge engine**: dedupe, renumbering strategies, SF2 limit splitting, single-file SFZ banks |

Not included (yet): a built-in synthesizer or MIDI keyboard, sample editing tools
(trim, loop finder, EQ), modulator editing, and DLS/sfArk/GrandOrgue import.
