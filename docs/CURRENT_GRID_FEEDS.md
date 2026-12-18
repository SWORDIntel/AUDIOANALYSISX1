# Current grid-frequency references

Collection is **explicitly opt-in**. Importing modules, listing sources or running
ordinary audio/CSV analysis never starts a network poll. No server, listener,
scheduled task or background service is installed. Feed threads live only for the
explicit collection/capture command and are stopped on exit.

## Verified coverage and limits

Checked **2026-12-17**. “Preset available” means a measured-frequency parser and
source timestamp schema were verified, not that a remote endpoint is always up.

| Grid | Enabled public preset | Observed limitation |
| --- | --- | --- |
| GB (`uk-gb`, 50 Hz) | `elexon-gb-frequency` | 15-second samples, approximately 2-minute publication updates; observed initial lag 137 seconds |
| Ireland/NI (`uk-ni`, 50 Hz) | None | Frequency CSV found, but its naive date/time timezone was not verified |
| US Eastern/Western/ERCOT (60 Hz) | None | Bounded checks did not verify a usable numeric frequency + measurement-time pair; some operator endpoints blocked requests |
| Alaska/Hawaii (60 Hz) | None | No verified timestamped current feed; area labels are not single synchronous grids |
| Israel (`il-national`, 50 Hz) | None | Noga blocked requests; IEC returned an app shell, not measured frequency/time |

The implementation's own bounded Elexon collection test subsequently retained
37 measurements with an approximately **49.6-second** latest-measurement age.
Those are source-availability observations, not a guarantee of future latency,
a source clock calibration, or evidence from a Telegram/Signal call.

US/FNET demo tables explicitly labelled **sample data** are not current feeds.
A gauge image, a color-code summary, a browser cache-buster timestamp, HTTP Date,
and receipt time are not substituted for a publisher measurement timestamp.
The 2014/2019/2023 historical campaigns remain historical.
See the [UK verification](CURRENT_GRID_UK_FEEDS.md) and
[US/Israel verification](CURRENT_GRID_US_ISRAEL_FEEDS.md).

```bash
# Offline discovery: no audio device or network access needed.
python -m audioanalysisx1.cli.live --list-grid-feeds --country UK
python -m audioanalysisx1.cli.grid_feed --list --country US --us-state TX
python -m audioanalysisx1.cli.grid_feed --list --country Israel
```

Country/state selection remains operator-supplied, not inferred from audio.
Split-state selections still require an explicit grid; never use a GB feed as
an Israeli/NI reference merely because both are nominal 50 Hz. See the separate
[US state-fingerprint research audit](US_STATE_ENF_FINGERPRINTS.md), which is not
an operational state classifier.

## Collect a reference without audio

```bash
# One bounded public poll. No microphone, monitor or playback stream is opened.
python -m audioanalysisx1.cli.grid_feed \
  --grid-region uk-gb --feed elexon-gb-frequency --once \
  --output-dir artifacts/gb-reference-probe-001

# Explicit ongoing collection, bounded here to 15 minutes.
python -m audioanalysisx1.cli.grid_feed \
  --grid-region uk-gb --feed elexon-gb-frequency --duration 900 \
  --output-dir artifacts/gb-reference-session-001
```

After installation, `audioanalysisx1-grid-feed` is equivalent to the module
command. Omitting `--duration`/`--once` with an explicitly selected feed runs until
Ctrl-C. Ordinary completion returns 0 only when reference data is usable under
its declared freshness policy; stale/error/warming-up results or an incomplete
shutdown return 1. Ctrl-C returns 130. A successful HTTP response alone is not
successful measurement collection.

## Use the feed during desktop call analysis

```bash
python -m audioanalysisx1.cli.live \
  --source aax_call.monitor --application signal \
  --grid-region uk-gb --grid-feed elexon-gb-frequency \
  --history 900 --duration 900 --output-dir artifacts/gb-call-session-001
```

Route only the desired call to that sink as described in the
[live-audio guide](LIVE_CALL_ANALYSIS.md). Feed polling runs in a separate thread,
not the audio processing loop. The existing bounded audio queue still reports
loss and resets overlap/history on discontinuities.

Elexon is **delayed and coarser than an 8-second audio window**. The preset polls
no faster than once per 120 seconds and uses a dynamic last-10-minute query.
`--history 900` retains enough audio-frequency points for later, retrospective
comparison after publication. The feed cache holds up to one hour. Immediately
recent audio window centers may be outside the published reference range, even
when older points can be compared. Per-band paired points, missing/out-of-range
coverage and source age remain explicit. Interpolation does not create more
independent observations or subsecond measurement accuracy.

The 600-second preset freshness ceiling is a client policy, **not** a provider
SLA or an assertion that a 10-minute-old reference is instantaneous. Stale source
data, no valid measurements or fetch/archive errors suppress numerical reference
comparison. Audio/ENF/synthetic screening continues and retains its output; normal
capture completion returns 1 with `reference_unavailable` if an explicitly
requested feed is still unusable. Network-thread shutdown failure is separately
reported as `feed_shutdown_timeout`.

`--reference`, `--grid-feed` and `--grid-feed-url` are mutually exclusive. Live
feeds reject CSV-format overrides and historical time shifts: publisher times
are not shifted to manufacture a current match.

## Operator-provided current feeds

A trusted local service or licensed/public provider can expose a canonical
**HTTPS** JSON endpoint. This is explicit operator-supplied data, not verified
public coverage for Israel or a US state. Authentication-header/key management,
custom remote code, HTTP endpoints and TLS-verification bypasses are not implemented.
No service is started by these commands.

```json
{
  "region_id": "il-national",
  "nominal_hz": 50,
  "frequency_unit": "Hz",
  "samples": [
    {"timestamp": "2026-12-17T10:00:00Z", "frequency_hz": 50.01},
    {"timestamp": "2026-12-17T10:00:01Z", "valid": false},
    {"timestamp": "2026-12-17T10:00:02Z", "frequency_hz": 50.02}
  ]
}
```

These illustrate the schema, **not current Israeli measurements**. The region,
nominal frequency and unit fields are optional consistency checks; record values
must be absolute Hz, not mHz deviations. Timestamps must be UTC epoch seconds or
ISO8601 with an explicit offset. Missing/naive times are errors, not arrival-time
estimates. `valid: false` preserves an unusable measurement slot, so interpolation
cannot bridge it. Quality flags must be boolean, not guessed strings/numbers.
Operator presets poll every 5 seconds with a 30-second usable-data age limit.

```bash
python -m audioanalysisx1.cli.grid_feed --grid-region il-national \
  --url 'https://your-trusted-provider.example/frequency.json' --once

python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --grid-region us-texas --us-state TX \
  --grid-feed-url 'https://your-trusted-provider.example/ercot-frequency.json'
```

The US endpoint must report absolute **60 Hz** data. Source identity, correct
region, measurement clock, sensor quality and endpoint authenticity need
independent validation; a region label and HTTPS do not establish them.

## Bounds, archives and error semantics

- Verified TLS, HTTPS only, no userinfo credentials in URLs, no redirects or automatic
  proxy use. Dynamic provider requests must stay on the configured origin.
- A response is at most 1 MiB. HTTP socket/deadline budget defaults to 5 seconds;
  no compressed bodies are accepted. Errors remain visible and retries respect
  provider polling floors with bounded exponential backoff.
- Clock-skew allowance is at most 5 seconds into the future. Duplicate samples do
  not get new measurement times; conflicting timestamp revisions fail rather
  than silently changing recorded evidence. Quality changes are revisions too.
- History/deduplication structures are bounded (one hour / 100,000 points).
  Older replayed points and out-of-range queries are disclosed, not matched.
- `source_age_seconds` uses the latest observation; `usable_source_age_seconds`
  uses the latest **valid** frequency. Current invalid slots cannot refresh stale
  older valid data. Fetch errors fail closed until successful recovery.
- Each new archive contains `feed-events.jsonl` (provenance, new observations and
  errors) and a sorted, quality-preserving rolling `reference.csv` snapshot.
  Events record actual request URL, receipt UTC and payload SHA-256 separately
  from measurement time. Normalized observations are retained, not entire HTTP
  bodies. SHA-256 identifies the fetched bytes, not publisher authentication.
- Existing archive names are never overwritten at initialization. The event
  journal ceiling is 64 MiB per run, plus the bounded rolling snapshot. Archive
  exhaustion or write failure stops numerical reference use and background
  collection rather than silently discarding evidence. Start a new archive for
  longer collection; automatic rotation is not implemented.
- Python cannot forcibly cancel platform DNS resolution or a running network
  thread. Shutdown waits a bounded interval and reports completion; data returned
  after a stop request cannot begin a new archive transaction. A transaction
  already writing may still drain. Do not consume a final snapshot as fully
  drained if `shutdown_complete`/`feed_shutdown_complete` is false.

Default standalone archives are under
`${XDG_STATE_HOME:-$HOME/.local/state}/hax/artifacts/audioanalysisx1/current-grid-feeds/`.
With audio capture they are in the session's `grid-feed/` subdirectory. A snapshot
can be reimported while retaining its invalid-quality slots:

```bash
python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --grid-region uk-gb --reference artifacts/gb-reference-session-001/reference.csv \
  --source-url 'https://data.elexon.co.uk/bmrs/api/v1/system/frequency' \
  --quality-column quality --valid-quality-value 0
```

The JSONL journal is the cumulative normalized record; the CSV is a bounded
rolling snapshot, not the full archive. These feeds enable numerical comparison,
not proof of authenticity, recording date, caller location or AI generation.
