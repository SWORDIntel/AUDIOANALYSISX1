# Israel grid-frequency references

Checked **2026-12-17**. Catalogue region `il-national` is nominal **50 Hz**, with
status **`no_verified_public_historical`**. No Israeli frequency timeseries is
bundled. This is a bounded research gap, not a finding that no such data exists.

## Verified scope, not measured historical coverage

- [WorldStandards](https://www.worldstandards.eu/electricity/plug-voltage-by-country/israel/)
  explicitly gives 230 V / 50 Hz. This is a nominal specification, not ENF samples.
- The [U.S. International Trade Administration energy overview](https://www.trade.gov/country-commercial-guides/israel-energy)
  states: “Israel is currently an electricity island; its grid network is not
  connected to the systems of neighboring countries”. It also discusses planned
  interconnections. This supports separating the national grid from other 50 Hz
  systems; it does not establish every local connection or subsequent topology
  changes. It supplies no frequency archive.
- [Crossref metadata for Goldshtein and Averbukh (ICSEE 2018)](https://api.crossref.org/works/10.1109/ICSEE.2018.8646048)
  verifies the publication *Electrification Israel Railroads: Network Frequency
  Instability and Challenges of Distribution Voltage Control*. The metadata does
  not verify actual measurement samples, an archive, or their cadence. No full-text
  or dataset claim is made.

## Bounded archive checks

| Target | Observation | Consequence |
| --- | --- | --- |
| [Noga English portal](https://www.noga-iso.co.il/en/) and root | HTTP 403, “The request is blocked.” | Archive/live-chart availability not verified; not labelled restricted/request-only. |
| [IEC English portal](https://www.iec.co.il/en) | HTTP 200 HTML application shell | No timestamped frequency samples or archive schema verified. |
| [Electricity Authority](https://www.gov.il/en/departments/electricity_authority/govil-landing-page) | HTTP 403 | No archive verified. |
| [Government open-data API](https://data.gov.il/api/3/action/package_search) | `frequency` returned one cellular-antenna dataset; `תדר חשמל` and `נוגה` returned zero results (`rows=5`, `5`, and `3`) | These particular catalogue queries identified no ENF dataset; not an exhaustive Hebrew catalogue survey. |
| DuckDuckGo web searches for Noga historical frequency and Israel ENF databases | HTTP 403, no results parsed | General discovery was limited; no absence inference. |

Demand/load and generation data are **not frequency measurements**. A live chart,
if subsequently located, must have its historical timestamps, export access,
precision and cadence verified before being advertised as an ENF reference.
No cadence, date coverage, sample rows or CSV mapping are claimed here.

An operator-provided canonical CSV can still be compared with the existing
importer. That is user-supplied reference data, not published or bundled coverage.
Record provenance, actual sampling cadence and timestamp meaning. Prefer explicit
UTC/offset timestamps; naive `Asia/Jerusalem` local times can be ambiguous at DST
transitions and must not be assigned an invented fixed offset.

## Retained evidence

Useful source HTML and a dated probe manifest are retained outside the package at
`~/.local/state/hax/artifacts/audioanalysisx1-regions/israel/`. This catalogue needs
no network access at runtime and does not scrape or download frequency data.
