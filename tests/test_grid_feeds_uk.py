"""Offline fixtures only: current-feed verification never runs network by default."""
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from audioanalysisx1.grid_feeds_uk import FEEDS, NOTES, VERIFICATION, decode_elexon_frequency


@pytest.fixture
def payload():
    return json.loads(Path(__file__).with_name('fixtures').joinpath('elexon_frequency.json').read_text())


def decode(document):
    return decode_elexon_frequency(json.dumps(document).encode())


def test_actual_sample_and_sorted_records(payload):
    payload['data'].reverse()
    records = decode(payload)
    assert records == [
        (datetime(2026, 12, 17, 10, 5, tzinfo=timezone.utc).timestamp(), 50.048),
        (datetime(2026, 12, 17, 10, 5, 15, tzinfo=timezone.utc).timestamp(), 50.057),
        (datetime(2026, 12, 17, 10, 5, 30, tzinfo=timezone.utc).timestamp(), 50.079),
    ]


@pytest.mark.parametrize('value', [None, True, '50.0', float('nan'), float('inf'), 0, 50000, 10**400])
def test_bad_samples_are_masked_not_filled(payload, value):
    payload['data'][1]['frequency'] = value
    records = decode(payload)
    assert records[1][1] is None
    assert records[2][0] - records[0][0] == 30


@pytest.mark.parametrize('stamp', [None, 1797501900, '1797501900', '2026-12-17T10:05:00',
                                  '2026-10-25T01:30:00', '2026-03-29T01:30:00', 'invalid'])
def test_missing_or_naive_timestamps_are_not_arrival_times(payload, stamp):
    payload['data'][0]['measurementTime'] = stamp
    with pytest.raises(ValueError):
        decode(payload)


def test_explicit_dst_offsets_represent_distinct_instants(payload):
    payload['data'] = [
        {'measurementTime': '2026-10-25T01:30:00+01:00', 'frequency': 50.1},
        {'measurementTime': '2026-10-25T01:30:00+00:00', 'frequency': 50.2},
    ]
    records = decode(payload)
    assert records[1][0] - records[0][0] == 3600


@pytest.mark.parametrize('document', [None, [], {}, {'data': []},
    {'metadata': {'datasets': ['DEMAND']}, 'data': []},
    {'metadata': {'datasets': ['FREQ']}, 'data': {}},
    {'metadata': {'datasets': ['FREQ']}, 'data': [{'frequency': 50}]},
    {'metadata': {'datasets': ['FREQ']}, 'data': [{'measurementTime': '2026-12-17T10:00:00Z'}]},
    {'metadata': {'datasets': ['FREQ'], 'unit': 'mHz'}, 'data': []},
])
def test_unknown_schema_or_missing_unit_binding_rejected(document):
    with pytest.raises(ValueError):
        decode(document)


def test_conflicting_duplicate_not_silently_overwritten(payload):
    payload['data'].append(dict(payload['data'][0], frequency=49.0))
    with pytest.raises(ValueError, match='conflicting'):
        decode(payload)


def test_invalid_json_and_empty_series(payload):
    with pytest.raises(ValueError):
        decode_elexon_frequency(b'<html>not frequency</html>')
    payload['data'] = []
    assert decode(payload) == []


def test_bounded_dynamic_query_and_honest_metadata():
    assert len(FEEDS) == 1
    feed = FEEDS[0]
    assert (feed.id, feed.region_id, feed.nominal_hz) == ('elexon-gb-frequency', 'uk-gb', 50)
    assert feed.poll_seconds == 120
    assert feed.max_age_seconds == 600
    now = datetime(2026, 7, 1, 0, 5, tzinfo=timezone.utc).timestamp()
    url = urlsplit(feed.request_url(now))
    assert (url.scheme, url.netloc, url.path) == (
        'https', 'data.elexon.co.uk', '/bmrs/api/v1/system/frequency')
    query = parse_qs(url.query)
    assert query == {'from': ['2026-06-30T23:55:00Z'], 'to': ['2026-07-01T00:05:00Z'], 'format': ['json']}
    assert 'unverified' in ' '.join(NOTES['uk-ni'])
    assert VERIFICATION[0]['observed_lag_seconds'] == 137
    assert VERIFICATION[1]['status'] == 'unverified_timestamp_basis_no_preset'


def test_decoded_measurement_age_survives_engine_ingestion(payload):
    from audioanalysisx1.grid_feed import LiveGridReference

    records = decode(payload)
    clock = [records[-1][0] + 137]
    reference = LiveGridReference(FEEDS[0], history_seconds=900, clock=lambda: clock[0])
    reference.add_samples(records, observed_at=clock[0])
    assert reference.status()['source_age_seconds'] == 137
    assert reference.status()['status'] == 'ready'
    clock[0] = records[-1][0] + 601
    assert reference.status()['status'] == 'stale'
