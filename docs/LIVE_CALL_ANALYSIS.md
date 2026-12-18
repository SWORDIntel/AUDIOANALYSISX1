# Live Telegram / 64Gram / Signal call analysis

Capture **incoming desktop playback** on Linux with PulseAudio or PipeWire's
PulseAudio compatibility server. Telegram and 64Gram support explicit per-stream
attachment; Signal and other applications can use a selected sink monitor.
This reads decoded desktop audio, not encrypted traffic, account credentials or
chat history. There is no Telegram/64Gram account API, call injection, outgoing
microphone interception or received-voice-message importer. Windows/macOS
loopback backends are not implemented.

The live path is independent of the older five-phase file analyzer:

- Rolling 8-second windows every 2 seconds by default.
- Narrow-band peaks around **50, 60, 100 and 120 Hz** (default search ±0.8 Hz).
- Second harmonics converted to their 50/60 Hz fundamental for grid comparison.
- RMS, peak/clipping, missing blocks and capture discontinuities.
- Additional synthetic-voice screening: stationary voiced spectral structure and
  unusually repeated voiced waveforms. These are **non-specific heuristics**,
  not a trained deepfake detector or proof of synthesis.
- Optional multiple **local** audio-classification models for TTS, cloned-voice
  or vocoder/deepfake detection. Per-model scores and disagreements are retained;
  scores are not calibrated authenticity probabilities.
- Timestamped historical grid-frequency CSV comparison with source provenance,
  Pearson correlation, RMSE and missing/out-of-range coverage.

## Attach to Telegram or 64Gram playback

Start/join the call in the desktop app, then list its playback candidates:

```bash
python -m audioanalysisx1.cli.live --list-call-streams
# Attach when exactly one active Telegram playback stream exists:
python -m audioanalysisx1.cli.live --attach-app telegram
# Explicitly choose the 64Gram index shown by discovery (example index only):
python -m audioanalysisx1.cli.live --attach-app 64gram --stream-index 123 \
  --duration 120 --output-dir artifacts/64gram-call-001
```

The listing includes app name/ID, binary, PID, sink, media label/role and corked
state. Candidates are recognized using exact common Telegram/64Gram metadata,
including Flatpak app IDs. Fork-specific 64Gram metadata takes precedence over
inherited Telegram names. Nonstandard builds with different tags may not be
recognized; inspect their playback in `pavucontrol` and use the explicit monitor
mode below rather than guessing. App properties are **self-reported**, not an
independently authenticated executable or proof of a voice call.

`--attach-app` automatically selects only when exactly one active, non-corked
candidate exists; otherwise it fails and asks for `--stream-index`. No background
waiting, app launch, call answering, stream mixing or automatic reconnection is
performed. Call playback must already exist. This mode uses
`parec --monitor-stream=INDEX` on that stream's sink monitor: unrelated apps
sharing the output sink are excluded, **playback remains audible**, and neither
playback nor microphone routing/default devices are changed. Unsupported server
or tool behavior is an error, never a fallback to a whole-output monitor or mic.

Stream identity/output are rechecked before/after capture startup and every
0.5 seconds while reading. Disappearance, changed identity or a move to another
output stops capture with an error; re-list/reselect explicitly. Detection is
periodic, not a sample-accurate call-end notification. Normal duration completion
also checks terminal recorder errors and final stream identity. A call ending
without closing/changing its playback stream cannot be inferred: **stop manually when
the call ends**. App media/voice messages/notifications sharing the selected
stream are also captured. This is playback-stream isolation, not a call protocol
or voice-only filter. No actual Telegram/64Gram call was used in development;
real backend tests use synthetic app-tagged streams and same-sink nuisance audio.

All existing analysis/reference/model flags also work with `--attach-app`.
Session JSON records `capture_scope: selected_playback_stream`, selected stream
metadata and `application_isolation: true`. Raw audio is not saved. For plain
`--source`, the scope remains `sink_monitor` and application isolation is false.

## Start capture from an explicit sink monitor

Install `numpy` and `scipy` (already project dependencies), plus the system
`pulseaudio-utils` package for `pactl`, `parec` and routing/playback utilities.
No driver, PortAudio, Praat, OpenVINO, torch or transformers is required unless
local ML models are enabled. Run commands from the repository root:

```bash
python -m audioanalysisx1.cli.live --list-sources
python -m audioanalysisx1.cli.live \
  --source 'YOUR_OUTPUT_SINK.monitor' --application telegram
# Signal, bounded run, explicit output directory:
python -m audioanalysisx1.cli.live \
  --source 'YOUR_OUTPUT_SINK.monitor' --application signal \
  --duration 120 --output-dir artifacts/signal-call-001
```

After installing the project, `audioanalysisx1-live` is the equivalent entry
point. The exact source name is required; unavailable sources fail without
falling back to a microphone. The `--application` option is **only a label**, not
an app filter; it is separate from the `--attach-app` mode above. An ordinary
output monitor includes **all** playback on that sink, including notification
sounds and other applications. Use headphones to
avoid acoustic feedback, and isolate the desired application as described below.

Results print as JSON Lines and are flushed to `results.jsonl` after each
window; `capture.log` retains backend errors. Default output is a unique run
under `${XDG_STATE_HOME:-$HOME/.local/state}/hax/artifacts/audioanalysisx1/calls/`.
Existing result/log files are never overwritten. Raw audio is **not saved**.
Ctrl-C stops capture and retains the results (exit 130); duration expiry exits 0,
including a short run with zero completed windows, which the stop event reports.

The capture queue and window/history buffers are bounded. Slow inference may
drop blocks; the next gap resets both audio overlap and correlation history,
rather than pretending the series is continuous. Windows are 4–60 seconds,
hops are at least 0.25 seconds, and correlation history is at most one hour.
Stereo windows must contain at most 4 million PCM values; reduce window or
sample rate if that combination exceeds the limit. Backpressure at the desktop
server itself is not a sample-accurate authenticated dropout measurement.

## Isolate one application's incoming audio

A dedicated virtual playback sink avoids accidentally analyzing other apps.
These commands change desktop audio routing; run them deliberately, not as part
of starting an analysis session:

```bash
# Keep the returned module number so you can unload it later.
pactl load-module module-null-sink sink_name=aax_call \
  sink_properties=device.description=AAX_Call
pactl list short sink-inputs
# Pick the playback stream belonging to the desired Telegram/Signal call.
pactl move-sink-input STREAM_ID aax_call
python -m audioanalysisx1.cli.live \
  --source aax_call.monitor --application telegram
```

Alternatively, use `pavucontrol`'s Playback tab to choose `AAX_Call` for the
call's output. The app must have an active playback stream before it can be
moved. This sink is silent by itself. To hear it in headphones, explicitly load
`module-loopback` from `aax_call.monitor` to your headphone sink (never back to
`aax_call`); keep that module ID too. Leave the app's microphone/input route
unchanged. On completion, move playback back to your original output, then
`pactl unload-module MODULE_ID` for each module you created. The analyzer itself
never creates sinks, reroutes apps, or starts network listeners. Telegram/64Gram
per-stream attachment above avoids this manual routing setup entirely.

## Current grid references

Current-feed collection is explicit with `--grid-feed` or `--grid-feed-url`;
ordinary audio analysis, catalogue listing and CSV mode perform no network poll.
Use `--list-grid-feeds` for offline availability. The verified GB Elexon preset
is delayed (15-second samples, roughly two-minute publication), not instantaneous
8-second-window ground truth. US/Israel/NI feed gaps are not filled with demo or
arrival-time data. See [current feeds, archives and errors](CURRENT_GRID_FEEDS.md)
and [US state-fingerprint evidence](US_STATE_ENF_FINGERPRINTS.md).

## Historical grid references

A verified published 50 Hz source is NESO's **System Frequency Data** for Great
Britain, with one-second historical measurements:

- [Dataset catalogue/API](https://api.neso.energy/api/3/action/package_show?id=system-frequency-data)
- [Bounded January 2014 sample](https://api.neso.energy/api/3/action/datastore_search?resource_id=0cd6ff2e-62ca-4fbf-8417-18b3539530e6&fields=_id,dtm,f&limit=12)

This is **not** a 60 Hz reference or a live feed. The packaged country catalogue
also identifies verified public research samples for the US Eastern, Western and
Texas interconnections. Historical samples remain unverified for Northern Ireland,
Israel, Alaska and Hawaii; the catalogue reports those gaps rather than supplying
an invented series. No measurement archives are bundled or fetched implicitly.
Supplying a URL records provenance, not proof of origin. Neither nominal frequency
nor a high correlation identifies a country or state.

### UK, US state and Israel selection

```bash
python -m audioanalysisx1.cli.live --list-grid-regions --country UK
python -m audioanalysisx1.cli.live --list-grid-regions --country US --us-state TX
python -m audioanalysisx1.cli.live --list-grid-regions --country Israel
```

These discovery commands need no audio device and make no network requests.
They disclose source publisher, URL, sample/metadata verification, cadence, dates,
availability and limitations. The catalogue was checked on **2026-12-17**; access
can change. Country aliases include UK/GB, US/USA and IL/Israel.

| Region ID | Nominal | Verified reference scope |
| --- | --- | --- |
| `uk-gb` | 50 Hz | NESO one-second historical GB samples; England, Scotland and Wales |
| `uk-ni` | 50 Hz | Separate Ireland synchronous grid; dashboard advertises 5-second frequency, but historical sample/export not verified |
| `us-eastern` | 60 Hz | Published one-second Florida research samples, not an archive for every state/date |
| `us-western` | 60 Hz | Published one-second Utah research samples |
| `us-texas` | 60 Hz | Published one-second ERCOT-area College Station research samples; not all of Texas |
| `us-alaska` | 60 Hz | Area-only grouping of independent grids; no historical sample verified |
| `us-hawaii` | 60 Hz | Area-only grouping of island grids; no historical sample verified |
| `il-national` | 50 Hz | Israeli nominal/topology evidence; no usable public historical sample verified |

All **50 states plus DC** map to candidate grids, not state-specific frequency
fingerprints. Texas spans Eastern, Western and ERCOT; other split states are
marked ambiguous. Select a known grid explicitly for split states:

```bash
python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --us-state TX --grid-region us-texas --application signal \
  --reference artifacts/US_TX01-interval.csv \
  --reference-source us-pgf-texas-2019-01
```

`--us-state NY` can resolve the Eastern candidate, but does not mean ENF proves
New York. A single Alaska/Hawaii area candidate is still not a single synchronous
grid or a usable universal trace; obtain site/utility-specific reference data.
A region selection without `--reference` labels the session only; it does not
activate historical matching. Profile selection rejects conflicting countries,
states and nominal frequency instead of silently comparing 50 Hz with 60 Hz.

For Israel or another region with a reference gap, a separately obtained canonical
CSV can still be supplied explicitly:

```bash
python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --country IL --reference artifacts/israel-reference.csv \
  --source-url 'https://your-publisher.example/reference-provenance'
```

That is user-supplied data, not verified published catalogue coverage. No model
infers a state or resolves unknown reference timestamps. Country source audits:
[UK](GRID_UK_SOURCES.md), [US](GRID_US_SOURCES.md), [Israel](GRID_ISRAEL_SOURCES.md).

### Reference formats and provenance

The default manual format is a bounded, chronological CSV with absolute **Hz**:

```csv
timestamp,frequency_hz
2026-12-01T12:00:00Z,50.031
2026-12-01T12:00:01Z,50.026
2026-12-01T12:00:02Z,50.019
```

These three rows illustrate the format, not a current-call reference or enough
data for correlation. UTC ISO8601 with an offset or Unix epoch seconds are
accepted. Naive timestamps require an explicit IANA timezone; DST ambiguity,
duplicates, non-monotonic times, nonfinite/out-of-grid values and missing columns
are rejected. Maximum CSV size is 128 MiB / 2 million rows: partition monthly
one-second archives into smaller intervals before importing. Preserve source
metadata and verify the publisher's timezone convention for the chosen export.

`--reference-source` supplies only sample-verified publisher format defaults:

- NESO raw CSV: `dtm,f`, day-first `%d/%m/%Y %H:%M:%S` dates. Timezone remains
  explicitly required, because it was not established from inspected metadata.
  API-normalized ISO exports need `--timestamp-format iso` instead of the raw date
  format. For another monthly resource, supply its actual `--source-url` and raw
  format options rather than mislabelling it as the catalogue's January 2014 file.
- Verified US research CSVs: semicolon separator, `Time`, a site-specific frequency
  column, UTC timestamps, and `QI` quality flags. Values are **millihertz deviations**:
  absolute frequency is `60 + value/1000`, not the unconverted raw number. Bad or
  unknown quality flags are masked in place; interpolation cannot bridge them.
  The source's conversion, accepted flags and rejected-row count are retained in
  reference provenance.

For explicit manual imports, `--delimiter`, `--timestamp-format` and
`--frequency-unit Hz|mHz_deviation` override defaults. Do not use a raw publisher
profile for a reformatted canonical file without overriding its format/units;
using only `--source-url` keeps the canonical defaults.

```bash
python -m audioanalysisx1.cli.live \
  --source aax_call.monitor --application signal \
  --reference artifacts/gb-interval.csv --region 'Great Britain' \
  --source-url 'https://api.neso.energy/api/3/action/package_show?id=system-frequency-data' \
  --nominal-hz 50 --timestamp-column dtm --frequency-column f --timezone UTC
```

Choose `--timezone UTC` only for reference timestamps known to represent UTC;
it is an explicit interpretation, not inferred from a column named `dtm`.
Reference SHA-256, path, nominal grid frequency, region and source URL accompany
comparisons. Window-center timestamps are estimated from the host's UTC clock
and sample count; desktop buffering, clock drift and clock accuracy matter.

By default comparisons use those capture times. An archive that does not cover
them yields `out_of_range`, **not a match**. When analyzing playback of a known
older recording, `--reference-offset-seconds` can explicitly shift capture times
into its known historical interval. This supplied offset is recorded in every
comparison; it is **not** a recovered recording date. Automatic archive-wide
lag/time/location searching is not implemented.

Interpolation is restricted to supported reference intervals (up to three times
median cadence, at least 2 seconds and at most 60 seconds); large gaps and
quality-flagged points are not bridged. At least five paired windows with variation in both series are needed
for correlation. Constant hum gives `constant_series`, not identification.
Overlapping audio windows are statistically dependent, so even a high Pearson
coefficient is not a calibrated match significance or a false-match probability.
Per-band missing detections remain part of coverage instead of being hidden.
A completed numerical comparison reports `compared` even for a low or negative
coefficient; that status never declares a historical match.

## Additional AI / synthetic-voice detection

Default screening needs no model download. Silence, pure tones, noise and
insufficient speech-band evidence yield insufficient/inconclusive results, not
"human". Regularity can reflect a real sustained vowel, compression, a vocoder,
pitch correction, noise suppression or conventional DSP; a flag cannot identify
which system produced the voice. Absence of flags cannot exclude TTS/cloning.

For model-backed screening, supply one or more compatible local Hugging Face
binary audio-classifier directories, including feature-extractor config and
**safetensors** weights:

```bash
python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --application telegram \
  --ai-model /path/to/local-tts-detector \
  --ai-model /path/to/local-voice-cloning-detector
```

This optional path needs torch/transformers. It performs CPU eval-mode inference,
resamples to each feature extractor's expected rate and loads local files only,
without remote custom code. Generic `LABEL_0`/`LABEL_1` or unrelated classes are
not guessed as human/fake; incompatible models and inference errors are reported
explicitly. Models load only when sufficient speech-like evidence is present.
No classifier weights or independent benchmark dataset is bundled, and synthetic
unit-test tones do **not** validate deepfake detection accuracy on real calls.
The legacy file analyzer and its documented input-rate bug are unchanged; this
live path does not silently reuse that misconfigured model stage.

## Interpretation limits

Mains peaks may come from local playback/capture equipment, not the caller's
recording environment. Call codecs, high-pass filters, echo cancellation and
noise suppression often erase 50/60 Hz; speech itself can produce false peaks
near these bands. The highest-energy channel is analyzed instead of averaging
opposite-phase channels, but hum present only in a quieter channel may be missed.
Frequency estimates summarize each window; rapid drift is smeared. A global
spectral floor rejects distant-tone sidelobes and limits peak dynamic range to
about 78 dB at the default threshold; extremely weak hum may therefore be missed. ENF and
synthetic-voice evidence are reported separately: neither establishes recording
authenticity, caller identity, location, date, or absence of AI processing.
