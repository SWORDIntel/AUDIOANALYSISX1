# Current GB and Ireland/NI frequency verification

Checked **2026-12-17** using bounded, read-only public HTTPS requests. These are
current-ingestion observations, **not changes to the historical catalogue**.
Importing the provider module performs no network requests.

## Great Britain: `elexon-gb-frequency` (`uk-gb`, 50 Hz)

- API: <https://data.elexon.co.uk/bmrs/api/v1/system/frequency>.
  Verified query parameters: `from`, `to` (ISO8601 UTC), `format=json`.
- Actual response envelope: `metadata.datasets == ["FREQ"]`, `data` list with
  `measurementTime` and `frequency`. The JSON does not repeat a unit per row:
  **Hz is bound to the verified FREQ schema**, not inferred from numeric magnitude.
- The official [Insights public client](https://bmrs.elexon.co.uk/assets/index-Mna2MmL2.js)
  labels this chart **Time (UTC)** and **Frequency (Hz)**, links documentation
  `system/frequency`, and says: “The data is updated every 2 minutes with the
  frequency data shown at 15 second granularity.” The API's actual timestamps
  include `Z`. No HTTP Date is used as a measurement time.
- A request checked at **10:10:02 UTC** for **10:05–10:10 UTC** returned twelve
  measurements from **10:05:00–10:07:45 UTC**, latest **50.088 Hz**, observed lag
  **137 seconds**. A previous bounded request also returned measured 15-second
  samples. This verifies the schema and delayed near-current samples on that
  occasion, **not guaranteed live availability or continuity**.
- Unfiltered responses begin on the previous day. The preset instead queries
  only the preceding **10 minutes**, with explicit UTC bounds and no archives.
  Polling is **120 seconds**, matching the reported update interval rather than
  hammering at the sample interval. No numerical API quota was verified.
- **600 seconds** maximum age is a conservative client policy, not a provider SLA.
  Always inspect actual source age and overlapping measurement coverage; “fresh”
  under this ceiling does not mean instantaneous. A short live-audio window may
  have no overlap with the delayed feed. A rolling history of at least 900 seconds
  is useful, not a guarantee of enough overlapping usable signal.
- Publisher measurement-clock uncertainty, network/publication buffering and
  audio-playback/capture buffering prevent perfect phase/clock matching. A GB
  synchronous-grid trace is not proof of recording location and must not be used
  as an NI substitute.

`audioanalysisx1/grid_feeds_uk.py` exports `FEEDS`, `NOTES`, `VERIFICATION` and
`decode_elexon_frequency`. Unknown dataset/schema, missing timestamp/frequency
fields and naive timestamps fail closed. Explicit offsets disambiguate DST;
no machine-local timezone is assumed. Null, nonnumeric, nonfinite or implausible
samples become `None`, never filled or assigned arrival timestamps. Source quality
flags were **not** present in the verified schema; an unfamiliar schema is rejected
rather than presumed good. The engine separately enforces future-time, age,
frequency, batch, body, TLS, origin and redirect constraints.

## Ireland/Northern Ireland: no enabled preset (`uk-ni`, 50 Hz)

The official [all-island frequency page](https://www.smartgriddashboard.com/all/frequency/)
exposes an actual public CSV link in its rendered page data:

<https://www.smartgriddashboard.com/DashboardService.svc/csv?area=frequency&region=ALL&datefrom=17-Dec-2026%2010%3A00&dateto=17-Dec-2026%2011%3A00>

At **10:08:41 UTC**, a bounded response returned HTTP 200 and the literal header
`DATE & TIME, FREQUENCY(Hz)`, beginning:

```csv
DATE & TIME, FREQUENCY(Hz)
17 December 2026 10:00:00,49.99
17 December 2026 10:00:05,
17 December 2026 10:00:10,
```

These are real frequency values/empty slots, not demand or nominal specifications.
However, the date/time has **no timezone or UTC offset**, and the inspected public
page, CSV excerpt and [about page](https://www.smartgriddashboard.com/all/about/)
did not verify its UTC convention or DST behavior. Five-second slots alone do not
verify five-second *valid-measurement* cadence. The page's latest gauge value
(49.9885 Hz during inspection) likewise does not provide a verified measurement
instant. HTTP Date and footer “Last updated” are not measurement timestamps.
**UTC meaning and current freshness remain unverified**; no decoder/polling preset
is shipped. This is a bounded verification gap, not a claim that data does not
exist. NI belongs to the Ireland synchronous grid, not GB. No demand, generation,
load or historical archive substitute was used.

## Retained evidence and offline checks

Durable evidence directory:
`~/.local/state/hax/artifacts/audioanalysisx1-current-feeds/uk/`.

- `elexon-window-probe.json`: complete bounded response envelope, headers and raw
  JSON body; `elexon-fixture-provenance.json`: URL/probe/latest-sample metadata.
- `elexon-metadata-excerpts.txt`: exact public-client snippets establishing units,
  UTC chart axis, cadence and endpoint documentation identifier.
- `elexon-client*.js` / `.headers`: retained bounded first/tail ranges of the public
  client (each at most 1 MiB). No script execution or authentication was required.
- `smartgrid-frequency.html` / `.headers`: complete 97,044-byte public page,
  containing measured values and the CSV request URL.
- `eirgrid-csv-excerpt.txt`: literal tiny CSV excerpt with request/probe metadata.
- `probe-ledger.json`: bounded probe inventory, including documentation gaps.
  Other `*-probe.json`/`*-excerpt.json` files are native-broker excerpts, some
  presentation-truncated; they are not claimed as complete raw JSON documents.

No full archive was fetched. GB used 11 requests including one blocked search;
Ireland used 10 including one blocked search. Responses were capped at 1 MiB or
less; no credential or access-control workaround was used. A speculative Elexon swagger/root URL
returned 404 and was not used to infer a schema. Only the observed response and
public-client metadata support the enabled preset.

`tests/fixtures/elexon_frequency.json` preserves the first three unmodified actual
records and envelope from the complete bounded response. Deterministic tests use
that fixture plus invalid inputs, never network calls:

```sh
python3 -m pytest -q tests/test_grid_feeds_uk.py
```
