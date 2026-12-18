# Current US and Israel grid-frequency checks

Checked **2026-12-17 10:07 UTC**. Both `audioanalysisx1.grid_feeds_us.FEEDS`
and `audioanalysisx1.grid_feeds_israel.FEEDS` are deliberately **empty**. No
observed public payload established both actual frequency measurements and
unambiguous publisher measurement timestamps. The modules expose regional
`NOTES` and per-region `VERIFICATION` observations without network I/O on import.
This bounded negative result is not a claim that no public feed exists.

## Results

| Region (nominal) | Candidate / observed response | Why no preset |
| --- | --- | --- |
| ERCOT / `us-texas` (60 Hz) | [Official conditions HTML](https://www.ercot.com/content/cdr/html/real_time_system_conditions.html), [candidate frequency JSON](https://www.ercot.com/content/cdr/data/frequency.json): HTTP 403 Incapsula | No payload schema, measurement date/time, timezone or Hz value verified. The JSON URL's existence as a feed is not established. |
| Eastern / `us-eastern` (60 Hz) | FNET public pages; [PJM home](https://www.pjm.com/) HTTP 200 bounded landing-page excerpt | No actual frequency with measurement time established. PJM check is not exhaustive endpoint discovery. |
| Western / `us-western` (60 Hz) | FNET public pages; [WECC home](https://www.wecc.org/) HTTP 403 | No usable measurement schema verified. |
| Alaska / `us-alaska` (60 Hz) | FNET summary contains `AK` color label | No numeric frequency/time. Multiple independent systems; no public operator feed established. |
| Hawaii / `us-hawaii` (60 Hz) | FNET summary contains Hawaii/Oahu/Maui/Kauai color labels | No numeric frequency/time. Separate islands are not a statewide synchronous grid; no public operator feed established. |
| Israel / `il-national` (50 Hz) | [Noga English portal](https://www.noga-iso.co.il/en/) HTTP 403, [IEC home](https://www.iec.co.il/) HTTP 200 Angular shell | No timestamped frequency payload verified. No authentication, credential bypass or private app endpoints used. |

## FNET distinctions

- [Table display](https://fnetpublic.utk.edu/tabledisplay.html) explicitly says:
  “The frequency values displayed here on the public website are fed from a set
  of sample data and do not represent the current system frequency.” It also
  says actual table data have been hidden since May 2018. These are not current
  measurements, even when HTTP 200 and fresh transport headers are present.
- [Frequency gauge](https://fnetpublic.utk.edu/frequencygauge.html) claims
  real-time EI/WECC/ERCOT/Quebec plots but publishes a chart image. Its
  [client script](https://fnetpublic.utk.edu/freqgauge.js?v=20260630) uses
  `Date.now()` in `freqgauge.php?timestamp=...` to cache-bust image requests.
  That value is **not measurement time**. The 5000 ms refresh interval does not
  establish measurement cadence, timestamp semantics, quality or retention.
  No pixel scraping, OCR or undocumented numeric decoder is provided.
- [Map](https://fnetpublic.utk.edu/frequencymap.html) uses rendered PNG overlays.
  [Summary](https://fnetpublic.utk.edu/freqsummary.php) returns
  `FrequencyData/interc/name/colorCode`, interspersed with PHP deprecation
  warnings. Colors and internal warning numbers are not numeric Hz samples.
  Neither summary nor inspected client establishes measurement timestamps.
- The [home page](https://fnetpublic.utk.edu/) describes GPS-synchronized FDRs;
  that description does not authenticate any particular current public sample.

## Time, quality and limits

Every observation records its local **check UTC**, transport latency and HTTP
status. These are diagnostics only. `measurement_timestamp_utc`, `frequency_hz`
and `freshness_seconds` are null; timestamp basis, measurement timezone and
quality are explicitly unverified. Freshness cannot be computed without a
publisher measurement timestamp. No stale payload was promoted to current, and
HTTP Date/Last-Modified/receipt clocks were never substituted for measurement
time. No cryptographic source-authentication claim is made.

Twelve total read-only probes were made: six FNET, two ERCOT, one WECC, one PJM,
one Noga and one IEC. Each requested at most 64 KiB of response body (below the
1 MiB ceiling); broker-visible body excerpts may be shorter or truncated, notably
larger landing pages. No blocked URL was retried and no archive was downloaded.
No Alaska/Hawaii operator endpoint was known/established in this bounded check;
the FNET color labels are the only inspected regional candidates, not coverage.

Historical 2019/2023 US campaigns remain historical. Frequency shared across an
interconnection cannot identify a state. No new decoder, interpolation, cadence,
polling preset, load/generation/price substitute, dependency or service was added.
A future preset requires observed numeric units, publisher measurement-time
semantics, unambiguous UTC conversion (reject DST ambiguity), quality handling,
explicit conservative polling and maximum age, and deterministic decoder tests.

## Evidence and tests

Durable response/excerpt envelopes, with `url`, `checked_utc`,
`latency_seconds`, and native-tool response text, are retained at:

`~/.local/state/hax/artifacts/audioanalysisx1-current-feeds/us-israel/`

Files: `ercot-conditions.json`, `ercot-frequency-json.json`, `fnet-home.json`,
`fnet-table.json`, `fnet-gauge.json`, `fnet-gauge-js.json`, `fnet-map.json`,
`fnet-summary.json`, `wecc-home.json`, `pjm-home.json`, `noga-en.json`,
`iec-home.json`, and normalized `verification.json`. The response text in an
outer JSON envelope may itself be a truncated JSON excerpt, not a full payload.

`tests/fixtures/current_grid_us_israel_rejections.json` retains tiny verbatim
rejection excerpts; `tests/test_grid_feeds_us_israel.py` validates the empty
preset contract, complete gap notes, offline imports, and unknown measurement
metadata. There is no fabricated success fixture or decoder for unknown schemas.
Run `python3 -m pytest -q tests/test_grid_feeds_us_israel.py` (no network).
