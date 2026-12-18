# US grid-frequency reference coverage

Checked **2026-12-17**. The packaged catalogue is
`audioanalysisx1/data/grid_sources/us.json`; it contains metadata, not measurements.
All 50 states and DC have coarse candidate interconnections. This is not ENF
state geolocation: many states share one synchronous frequency, while some states
span several grids. Nominal frequency is 60 Hz; 120 Hz is its second harmonic.

## Public historical samples verified

The research [Power-grid frequency database](https://power-grid-frequency.org/database/)
and its [machine-readable metadata](https://power-grid-frequency.org/assets/files/example_metadata_various_campaigns_python.json)
identify these campaigns. Bounded HTTP Range requests returned actual CSV headers
and leading samples (2048 bytes each); whole files were not downloaded or audited.

| Region / source ID | Public sample | Metadata coverage (UTC) | Cadence |
| --- | --- | --- | --- |
| Eastern / `us-pgf-florida-2023` | [US_FL01.csv](https://osf.io/download/w8x9b/) | 2023-06-18 02:31:20–2023-07-06 15:26:08 | 1 s |
| Western / `us-pgf-utah-2019` | [US_UT01.csv](https://osf.io/8rp4v/download) | 2019-05-19 02:54:06–2019-05-25 11:58:16 | 1 s |
| ERCOT / `us-pgf-texas-2019-01` | [US_TX01.csv](https://osf.io/t5wxz/download) | 2019-05-15 04:35:36–2019-05-16 15:03:56 | 1 s |
| ERCOT / `us-pgf-texas-2019-02` | [US_TX02.csv](https://osf.io/zngy8/download) | 2019-05-20 07:21:15–2019-05-23 23:59:58 | 1 s |

**These are not ready-to-import absolute-Hz CSVs.** They use semicolon delimiters,
`Time` with naive timestamps (metadata specifies UTC), frequency values in mHz,
and quality flags. Observed frequency columns are `f60`, `f60_US_UT01`,
`f60_US_TX01`, `f60_US_TX02`; quality columns are `QI`, `QI_US_UT01`,
`QI_US_TX01`, `QI_US_TX02`. Metadata misleadingly labels values “Frequency
derivative in mHz”, but the [data descriptor](https://arxiv.org/html/2006.01771)
section 3/table 2 explicitly defines them as measured frequency minus nominal in
mHz. The verified catalogue CSV presets therefore normalize as `60 + raw/1000`
using the shared importer. Do not simply relabel raw numbers as Hz. Table 3
specifies quality 0 good, 1 invalid, 2 interpolated; presets accept only 0 and
mask other values rather than interpolating across them. Preserve provenance.
The [repository ReadMe](https://osf.io/download/8je4a/) identifies the research
project and descriptor; associated publications should be cited.

These short campaigns do not cover current calls or arbitrary dates. A verified
sample establishes public data availability, not complete campaign quality,
recording-time proof, or state-specific discrimination.

## Operator and research gaps

- [UTK/ORNL FNET/GridEye](https://fnetpublic.utk.edu/) describes GPS-synchronized
  measurements and provides public visualization and sample-event plots. Its
  about page describes consortium-member event-site access. A continuous public
  downloadable historical archive and its cadence/schema were **not verified**.
  [Contact FNET](https://fnetpublic.utk.edu/contact_us.html) about historical data;
  a contact route is not a promise of access or retention.
- [ERCOT frequency dashboard](https://www.ercot.com/gridmktinfo/dashboards/frequency)
  returned HTTP 403 in this check. A WECC about-page request also returned 403;
  an older State of the Interconnection URL was a not-found page. No continuous
  ERCOT/WECC/Eastern operator historical high-resolution archive was verified.
  These failures do not establish that an archive does not exist. Live dashboards,
  event reports, hourly load, generation and market prices are not substitutes.
- Alaska and Hawaii have **no verified public historical frequency sample in this
  bounded investigation**, not a claim that none exists. Their catalogue regions
  are explicitly area-only; they must never be used as statewide synchronous
  references.

## Candidate topology, not location evidence

[DOE's interconnection overview/map](https://www.energy.gov/oe/learn-more-about-interconnections)
and [EIA's physical-grid explanation/map](https://www.eia.gov/energyexplained/electricity/delivery-to-consumers.php)
are the basis for the coarse continental mapping. DOE distinguishes synchronized
60-Hz interconnections from their asynchronous ties; EIA explicitly distinguishes
physical interconnections from balancing authorities. The maps are schematic,
not exhaustive service-boundary polygons.

- **MT, SD, NE, NM:** retain both Eastern and Western candidates. Montana spans
  the boundary; western SD/Black Hills, Nebraska's western/panhandle areas and
  eastern New Mexico need serving-utility verification. No precise counties or
  addresses are asserted.
- **TX:** retain Eastern, Western and ERCOT. Most Texas is ERCOT, El Paso/far west
  is Western, and Panhandle/east/northeast areas can be Eastern. Do not infer grid
  from state borders or regional-market membership.
- **AK:** multiple local/remote systems and the Railbelt; the
  [Alaska Energy Authority](https://www.akenergyauthority.org/) overview discusses
  Railbelt transmission and rural power systems. A utility overview is not a
  subgrid-resolved frequency reference.
- **HI:** separate island systems. [Hawaiian Electric's overview](https://www.hawaiianelectric.com/about-us)
  describes its service on Oahu, Maui, Hawaii, Lanai and Molokai, not Kauai.
  Neither one utility nor Maui County's reporting grouping establishes a shared
  statewide synchronous frequency. No island-specific reference was verified.

Single-candidate entries refer to ordinary interconnected utility supply only;
islanded generators, microgrids, historical topology and boundary exceptions can
invalidate that assumption. Reference choice still requires operator-supplied
provenance and actual grid knowledge.

## Retained evidence

`~/.local/state/hax/artifacts/audioanalysisx1-regions/us/` retains HTTP Range
responses (`*-sample.json`), campaign/schema metadata excerpts, FNET consortium
and contact excerpts, OSF directory metadata, and native-browser screenshots of
DOE/EIA topology and Hawaiian Electric/AEA overviews. Initial `page_dump` captures
were tool-truncated; use the named range-response files and screenshots instead.
Search returned a DuckDuckGo 403 challenge; direct primary/public research URLs
were used without credential bypass. No model or bulk data downloads occurred.
