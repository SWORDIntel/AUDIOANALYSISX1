"""Offline contracts: rejected public displays never become current feed presets."""

from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from audioanalysisx1 import grid_feeds_israel, grid_feeds_us


@pytest.mark.parametrize('provider,regions', [
    (grid_feeds_us, {'us-eastern', 'us-western', 'us-texas', 'us-alaska', 'us-hawaii'}),
    (grid_feeds_israel, {'il-national'}),
])
def test_explicit_empty_current_feed_contract(provider, regions):
    with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('network on import')):
        importlib.reload(provider)
    assert provider.FEEDS == ()
    assert set(provider.NOTES) == regions
    assert {item['region_id'] for item in provider.VERIFICATION} == regions
    for region in regions:
        assert provider.NOTES[region] and all(provider.NOTES[region])
    for item in provider.VERIFICATION:
        assert datetime.fromisoformat(item['checked_utc']).utcoffset() == timezone.utc.utcoffset(None)
        assert item['url'].startswith('https://')
        assert item['http_status'] in (200, 403)
        assert item['latency_seconds'] >= 0
        assert item['schema'] and item['observation'] and item['limitations']
        assert item['current_feed_verified'] is False
        assert item['measurement_timestamp_utc'] is None
        assert item['frequency_hz'] is None
        assert item['freshness_seconds'] is None
        assert item['timestamp_basis'] == item['quality'] == item['timezone'] == 'unverified'
    json.dumps(provider.VERIFICATION, allow_nan=False)


def test_actual_invalid_source_excerpts_are_recorded_but_not_enabled():
    fixture = json.loads((Path(__file__).parent / 'fixtures' / 'current_grid_us_israel_rejections.json').read_text())
    observations = grid_feeds_us.VERIFICATION + grid_feeds_israel.VERIFICATION
    for case in fixture['cases']:
        matches = [item for item in observations if item['url'] == case['url']]
        assert matches
        assert all(item['schema'] == case['schema'] for item in matches)
        assert all(not item['current_feed_verified'] for item in matches)
        assert case['body_excerpt']
    assert 'do not represent the current system frequency' in fixture['cases'][0]['body_excerpt']
    assert 'Date.now()' in fixture['cases'][1]['body_excerpt']
    assert '<colorCode>' in fixture['cases'][2]['body_excerpt']
    assert not grid_feeds_us.FEEDS and not grid_feeds_israel.FEEDS
