# mic-test

Blind A/B microphone shootout for PulseAudio / PipeWire systems.

Records one take through **every microphone at once**, loudness-matches the
clips, then plays them back in randomised pairs labelled only `A` and `B`. You
pick the better one. Identities are revealed after the last comparison, along
with setup advice for each mic based on what was actually measured.

```
$ mic-test

  BLIND MICROPHONE TEST
  Wear headphones — speaker playback muddies the comparison.
...
  Comparison 2 of 6
  ▶ playing A...
  ▶ playing B...
  [a] A is better   [b] B is better   [1] replay A   [2] replay B   [3] both   [t] too close >
```

## Why it's built this way

A naive mic comparison mostly measures which preamp is loudest and which mic you
already believe in. Three things guard against that:

- **One shared take.** All mics record simultaneously, so every one of them hears
  an identical performance. Recording each mic separately compares your delivery
  as much as your hardware.
- **Loudness matching.** Clips are normalised to the same speech level before
  playback, so a hot preamp can't win on volume. Disable with `--no-normalize`.
- **Blind labels.** `A` and `B` are re-randomised for every comparison, so they
  never refer to the same mic twice. No clip is ever played next to its device
  name before you've voted — which is also why there's no playback on the levels
  screen.

Measurements (SNR, noise floor, clipping, mains hum, spectral centroid) are taken
but shown only *after* your picks, so they can't bias you.

## Requirements

- Linux with PulseAudio or PipeWire
- `ffmpeg` — capture
- `pulseaudio-utils` — device listing (`pactl`) and playback (`paplay`)
- Python 3.11+

No Python dependencies. All signal analysis is standard library, including the
FFT, so there are no binary wheels to fail at import.

## Running

With [uv](https://docs.astral.sh/uv/):

```bash
uv run mic-test
```

Or directly, without installing anything:

```bash
./mic_test.py
```

New to mic setup? Start here — it needs no devices and no recordings:

```bash
./mic_test.py --guide
```

### Options

| Flag | Effect |
| --- | --- |
| `--guide` | Positioning and level-setting reference, then exit |
| `--list` | List detected microphones, then exit |
| `--replay` | Re-run the blind test on the previous run's clips |
| `--seconds N` | Reading time per take, after the silent lead-in (default 15) |
| `--mode round-robin\|knockout` | Round-robin ranks every mic; knockout is quicker for many |
| `--no-normalize` | Skip loudness matching (louder mics will tend to "win") |
| `--output-device SINK` | Playback sink for the blind test |
| `--dir PATH` | Where clips and `results.json` are stored |
| `--seed N` | Fix the shuffle order, for debugging |

## How a run goes

1. **Pick mics.** Everything except sink monitors is offered; `Enter` takes all.
2. **One take.** A silent window measures each noise floor, then a teleprompter
   scrolls a script sized to `--seconds`. The lines probe plosives, sibilance,
   low end and a soft passage. You get an on-screen cue when the silent part
   ends — there's no beep, because the mics would record it.
3. **Check levels.** Peak and SNR per mic, with warnings for silent, clipping or
   humming inputs. Drop a dud with `d`, or redo the take with `r`.
4. **Blind test.** Randomised pairs; vote, replay either clip, or call a tie.
5. **Results.** Ranking, measurements, and per-mic recommended settings —
   including a ready-to-paste `pactl set-source-volume` for gain corrections.
   Optionally set the winner as your system default input.

Clips, `takes.json` and `results.json` are written to `recordings/`. Re-run the
comparison on the same clips any time with `--replay`.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

Hardware tests are skipped by default because they need real microphones:

```bash
MIC_TEST_HARDWARE=1 uv run pytest -m hardware
```

### Layout

| Module | Role |
| --- | --- |
| `mictest/config.py` | Constants and the read-aloud script |
| `mictest/ui.py` | Colour, prompts, teleprompter |
| `mictest/dsp.py` | Levels, SNR, FFT, hum — pure Python |
| `mictest/devices.py` | Enumerating capture devices via `pactl` |
| `mictest/capture.py` | Recording (ffmpeg) and playback (paplay) |
| `mictest/advice.py` | Measurements turned into settings you can change |
| `mictest/session.py` | The phases of a run |
| `mictest/cli.py` | Argument parsing and the top-level run |

### Implementation notes

Capture goes through **ffmpeg**, not `parecord`. `parecord` flushes in 64 KiB
blocks and discards whatever is still buffered when it's signalled, so a timed
4s run returns about 2s of audio. ffmpeg's `-t` is exact, counting from the first
captured sample.

Devices are **warmed up** before the real take: a suspended source takes over a
second to start streaming, versus ~0.2s once running. The take then trims a
1.0s settle period off the front of every clip, which absorbs the spread in
per-device stream start (measured at 0.07s across four devices).

Before each capture the source name is checked against `pactl`, because Pulse
silently falls back to the *default* source for an unknown device name — which
would otherwise let the same physical mic enter the shootout twice.
