"""Verified GB current-feed schema; NI remains a documented timestamp gap.

No network access occurs on import. FREQ's Hz unit is bound to Elexon's
published schema, not inferred from a value near the nominal frequency.
"""
from datetime import datetime, timezone
import json
import math
from urllib.parse import urlencode

from .grid_feed import GridFeedSpec
from .grid_reference import _timestamp

_ELEXON_URL = 'https://data.elexon.co.uk/bmrs/api/v1/system/frequency'


def decode_elexon_frequency(payload: bytes) -> list[tuple[float, float | None]]:
    """Decode only the observed FREQ envelope and explicit-offset measurement times."""
    document = json.loads(payload)
    if (not isinstance(document, dict) or set(document) != {'metadata', 'data'}
            or document['metadata'] != {'datasets': ['FREQ']}
            or not isinstance(document['data'], list)):
        raise ValueError('expected Elexon FREQ schema (documented frequency unit Hz)')
    records = {}
    for row in document['data']:
        if not isinstance(row, dict) or set(row) != {'measurementTime', 'frequency'}:
            raise ValueError('expected FREQ measurementTime and frequency fields')
        stamp = row['measurementTime']
        if not isinstance(stamp, str) or 'T' not in stamp:
            raise ValueError('FREQ measurementTime requires an ISO timestamp with UTC offset')
        # _timestamp rejects naive times, including ambiguous/nonexistent DST times.
        epoch = _timestamp(stamp)
        value = row['frequency']
        if (type(value) not in (int, float) or abs(value - 50) > 5
                or not math.isfinite(value)):
            value = None
        else:
            value = float(value)
        if epoch in records and records[epoch] != value:
            raise ValueError('conflicting FREQ measurements at the same timestamp')
        records[epoch] = value
    return sorted(records.items())


def _elexon_request_url(now: float) -> str:
    end = _timestamp(now)
    def iso(epoch):
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    return _ELEXON_URL + '?' + urlencode({
        'from': iso(end - 600), 'to': iso(end), 'format': 'json',
    })


FEEDS: tuple[GridFeedSpec, ...] = (
    GridFeedSpec(
        id='elexon-gb-frequency', region_id='uk-gb', nominal_hz=50,
        url=_ELEXON_URL + '?format=json', poll_seconds=120, max_age_seconds=600,
        decode=decode_elexon_frequency, request_url=_elexon_request_url,
        timestamp_basis='Elexon FREQ measurementTime, explicit ISO UTC offset; publisher chart Time (UTC)',
        limitations=(
            '15-second samples, published updates every 2 minutes; not instantaneous phase or a precision clock.',
            'Observed latest-sample lag 137 seconds on 2026-12-17; current availability is not guaranteed.',
            '600-second freshness ceiling is a conservative client policy, not a provider SLA.',
            'No source quality flags in verified schema; null/nonfinite/invalid samples are missing, never filled.',
            'GB synchronous grid only; not Northern Ireland and not proof of recording location.',
        ),
    ),
)

NOTES: dict[str, list[str]] = {
    'uk-gb': [
        'Elexon FREQ verified as measured Hz with UTC measurementTime; 15-second granularity and 2-minute updates.',
        'Use the bounded dynamic last-10-minute query; unfiltered responses begin on the previous day.',
        'Measurement-clock error, publication lag and local playback/capture buffering prevent perfect phase/clock matching.',
    ],
    'uk-ni': [
        'No enabled preset: EirGrid/SONI all-island frequency CSV has measured Hz and naive date/time, but UTC meaning is unverified.',
        'Observed 5-second slots include blanks; latest gauge values do not supply a verified measurement timestamp.',
        'This is a bounded verification gap, not a claim that current frequency data does not exist. Do not substitute GB or demand data.',
    ],
}

VERIFICATION: list[dict] = [
    {
        'source_id': 'elexon-gb-frequency', 'region_id': 'uk-gb',
        'checked_at_utc': '2026-12-17T10:10:02Z', 'http_status': 200,
        'status': 'verified_timestamped_sample', 'unit': 'Hz',
        'measurement_timestamp': 'measurementTime ISO8601 explicit offset; chart Time (UTC)',
        'sample_cadence_seconds': 15, 'published_update_seconds': 120,
        'latest_measurement_utc': '2026-12-17T10:07:45Z', 'observed_lag_seconds': 137,
        'url': _ELEXON_URL + '?from=2026-12-17T10%3A05%3A00Z&to=2026-12-17T10%3A10%3A00Z&format=json',
        'evidence': 'elexon-window-probe.json; elexon-metadata-excerpts.txt',
        'limits': 'One bounded 5-minute response; no continuity, current uptime or precision-clock guarantee.',
    },
    {
        'source_id': 'eirgrid-soni-current-frequency', 'region_id': 'uk-ni',
        'checked_at_utc': '2026-12-17T10:08:41Z', 'http_status': 200,
        'status': 'unverified_timestamp_basis_no_preset', 'unit': 'Hz',
        'measurement_timestamp': '17 December 2026 10:00:00; no timezone or UTC offset',
        'observed_slot_seconds': 5,
        'url': 'https://www.smartgriddashboard.com/DashboardService.svc/csv?area=frequency&region=ALL&datefrom=17-Dec-2026%2010%3A00&dateto=17-Dec-2026%2011%3A00',
        'evidence': 'smartgrid-frequency.html; eirgrid-csv-excerpt.txt',
        'limits': 'CSV link discovered in official public page; one numeric row followed by blanks. UTC meaning and freshness unverified.',
    },
]
