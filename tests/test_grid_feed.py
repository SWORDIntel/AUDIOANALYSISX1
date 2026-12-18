"""Deterministic feed engine checks: no live endpoints or listeners."""
import io
import json
import threading
from urllib.error import HTTPError

import pytest

from audioanalysisx1 import grid_feed as feed
from audioanalysisx1.grid_reference import GridReference


def spec(**changes):
    values = dict(id='test', region_id='GB', nominal_hz=50, url='https://example.test/grid',
                  poll_seconds=1., max_age_seconds=10., decode=json.loads)
    values.update(changes)
    return feed.GridFeedSpec(**values)


@pytest.fixture
def live():
    now = [1000.]
    return feed.LiveGridReference(spec(), clock=lambda: now[0]), now


def mock_fetch(body=b'[[998,50],[999,50.01]]'):
    return lambda url, **kw: dict(body=body, http_status=200, url=url)


def poll(collector):
    collector._next_poll = 0  # Advance the independent pacing gate deterministically.
    return collector.poll_once()


def test_fresh_stale_cached_and_recovery(live):
    ref, now = live
    assert ref.status()['status'] == 'warming_up'
    ref.add_samples([(998, 50), (999, 50.01)])
    assert ref.status()['status'] == 'ready'
    now[0] = 1020
    ref.add_samples([(998, 50), (999, 50.01)])
    assert ref.status()['source_age_seconds'] == 21
    assert ref.correlate([999], [50])['rmse_hz'] is None
    assert ref.status()['status'] == 'stale'
    ref.mark_error('offline')
    assert ref.status()['status'] == 'feed_error'
    ref.add_samples([(1019, 50.02)])
    assert ref.status()['status'] == 'ready'
    assert ref.status()['last_success_at'] == 1020


@pytest.mark.parametrize('bad', [[(1006, 50)], [(999, float('nan'))], [(999, 56)],
                               [(float('inf'), 50)], [(998, 50), (998, None)],
                               [(999, 50.2), ('bad', 50)]])
def test_atomic_validation(live, bad):
    ref, _ = live
    ref.add_samples([(998, 50), (999, 50.01)])
    before = ref._samples
    with pytest.raises(ValueError):
        ref.add_samples(bad)
    assert ref._samples == before


def test_bad_quality_observation_cannot_refresh_old_good_samples(live):
    ref, _ = live
    ref.add_samples([(930, 50), (940, 50.01), (1000, None)])
    status = ref.status()
    assert status['status'] == 'stale'
    assert status['latest_measurement_at'] == 1000
    assert status['latest_valid_measurement_at'] == 940
    assert status['source_age_seconds'] == 0
    assert status['usable_source_age_seconds'] == 60
    assert ref.correlate([930, 940], [50, 50.01])['rmse_hz'] is None


def test_dedup_revisions_quality_and_backfill(live):
    ref, _ = live
    ref.add_samples([(999, 50.01), (997, 50), (998, None), (997, 50)])
    assert ref._samples == ((997., 50.), (998., None), (999., 50.01))
    assert ref.add_samples([(997, 50)]) == []
    result = ref.correlate([997, 997.5, 998, 998.5, 999], [50] * 5)
    assert result['coverage']['quality_gap_points'] == 3
    for samples in [[(998, 50)], [(999, None)], [(999, 50.02)]]:
        with pytest.raises(ValueError, match='revision'):
            ref.add_samples(samples)
    ref.add_samples([(996, 50.02)])
    assert ref._samples[0][0] == 996


def test_history_and_point_bound(live, monkeypatch):
    ref, now = live
    monkeypatch.setattr(feed, '_MAX_POINTS', 3)
    ref.add_samples([(995, 50), (996, 50), (997, 50)])
    ref.add_samples([(998, 50), (999, 50)])
    assert len(ref._samples) == 3
    now[0] = 5000
    ref.add_samples([(999, 50)])
    assert not ref._samples
    assert ref.status()['ignored_older_points'] == 1
    with pytest.raises(ValueError, match='100k'):
        ref.add_samples([(4995+i, 50) for i in range(4)])


def test_archive_dedup_sorted_quality_and_csv_parity(live, tmp_path):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch(
        b'[[999,50.01],[997,50],[998,null],[996,50.02],[995,50.03],[994,50.02]]'))
    assert poll(collector)['status'] == 'ready'
    first_size = collector._journal.stat().st_size
    assert poll(collector)['status'] == 'ready'
    assert collector._journal.stat().st_size == first_size
    loaded = GridReference.from_csv(tmp_path / 'reference.csv', region='GB',
                                    source_url=ref.spec.url, quality_column='quality')
    query, values = [994, 995, 996, 997, 998, 999], [50.02, 50.03, 50.02, 50, None, 50.01]
    actual = ref.correlate(query, values)
    expected = loaded.correlate(query, values)
    for key in ('status', 'paired_points', 'correlation', 'rmse_hz', 'coverage'):
        assert actual[key] == expected[key]
    events = [json.loads(line) for line in collector._journal.read_text().splitlines()]
    assert events[1]['payload_sha256'] == ref.status()['payload_sha256']
    assert events[1]['observed_at'] == 1000
    with pytest.raises(FileExistsError):
        feed.GridFeedCollector(ref, tmp_path)


@pytest.mark.parametrize('body', [b'invalid json', b'[[1006,50]]', b'[[999,90]]', b'x' * (1048577)])
def test_collector_decode_validation_errors_and_recovery(live, tmp_path, body):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch(body))
    assert poll(collector)['status'] == 'feed_error'
    assert not ref._samples
    collector.fetch = mock_fetch()
    assert poll(collector)['status'] == 'ready'


def test_empty_and_timeout_error(live, tmp_path):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch(b'[]'))
    assert poll(collector)['status'] == 'warming_up'
    def timeout(*args, **kwargs):
        raise TimeoutError('socket timeout')
    collector.fetch = timeout
    assert poll(collector)['error'] == 'socket timeout'
    size = collector._journal.stat().st_size
    poll(collector)
    assert collector._journal.stat().st_size == size
    assert collector._next_poll > 0


def test_archive_cap_fails_closed_before_commit(live, tmp_path, monkeypatch):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    monkeypatch.setattr(feed, '_MAX_JOURNAL', collector._journal_bytes + 1)
    result = poll(collector)
    assert result['status'] == 'feed_error' and 'archive_full' in result['error']
    assert not ref._samples
    assert result['fatal'] and result['error_code'] == 'archive_full'
    assert poll(collector)['fatal']
    assert collector._csv.read_text() == 'timestamp,frequency_hz,quality\n'


def test_origin_validation_and_no_auth(live, tmp_path):
    for url in ['http://example.test/a', 'https://user:pass@example.test/',
                'https://example.test/#x', 'https://example.test/a\n']:
        with pytest.raises(ValueError):
            spec(url=url)
    ref, _ = live
    ref.spec = spec(request_url=lambda now: 'https://other.test/grid')
    called = []
    collector = feed.GridFeedCollector(ref, tmp_path,
                                      fetch=lambda *a, **k: called.append(True))
    assert 'origin' in poll(collector)['error']
    assert not called


class Response(io.BytesIO):
    headers = {}
    def getcode(self):
        return 200
    def geturl(self):
        return 'https://example.test/grid'


@pytest.mark.parametrize('mode', ['ok', 'oversize', 'redirect', 'http', 'timeout', 'compressed'])
def test_http_fetch_limits(monkeypatch, mode):
    response = Response(b'abc' if mode != 'oversize' else b'abcd')
    if mode == 'redirect':
        response.geturl = lambda: 'https://other.test/'
    if mode == 'compressed':
        response.headers = {'Content-Encoding': 'gzip'}
    class Opener:
        def open(self, request, timeout):
            assert timeout == 5
            if mode == 'http':
                raise HTTPError(request.full_url, 503, 'unavailable', {}, None)
            if mode == 'timeout':
                raise TimeoutError('timeout')
            return response
    monkeypatch.setattr(feed, 'build_opener', lambda *a: Opener())
    if mode == 'ok':
        assert feed.fetch_feed('https://example.test/grid', max_bytes=3)['body'] == b'abc'
    else:
        with pytest.raises((ValueError, TimeoutError, HTTPError)):
            feed.fetch_feed('https://example.test/grid', max_bytes=3)
    for timeout in [0, -1, float('inf'), 31]:
        with pytest.raises(ValueError):
            feed.fetch_feed('https://example.test/grid', timeout_seconds=timeout)


def test_redirect_handler_rejects():
    assert feed._NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.test/') is None


def test_stale_outside_history_is_archived_once(live, tmp_path):
    ref, now = live
    now[0] = 10000
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    result = poll(collector)
    assert result['status'] == 'stale'
    assert result['source_age_seconds'] == 9001
    assert result['points'] == 0
    events = [json.loads(line) for line in collector._journal.read_text().splitlines()]
    assert events[1]['samples'] == [[998, 50], [999, 50.01]]
    size = collector._journal.stat().st_size
    poll(collector)
    assert collector._journal.stat().st_size == size


def test_backfill_snapshot_sorted_and_cached_poll_still_prunes(live, tmp_path):
    ref, now = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    poll(collector)
    collector.fetch = mock_fetch(b'[[997,50.02],[998,50],[999,50.01]]')
    poll(collector)
    rows = collector._csv.read_text().splitlines()
    assert [float(row.split(',')[0]) for row in rows[1:]] == [997, 998, 999]
    now[0] = 5000
    assert poll(collector)['status'] == 'stale'
    assert collector._csv.read_text() == 'timestamp,frequency_hz,quality\n'


def test_read_deadline(monkeypatch):
    clock = iter([0, 0, 6])
    monkeypatch.setattr(feed.time, 'monotonic', lambda: next(clock))
    class Opener:
        def open(self, *args, **kwargs):
            return Response(b'abc')
    monkeypatch.setattr(feed, 'build_opener', lambda *a: Opener())
    with pytest.raises(TimeoutError, match='deadline'):
        feed.fetch_feed('https://example.test/grid')


def test_snapshot_failure_suppresses_comparison(live, tmp_path, monkeypatch):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    def failure(*args):
        raise OSError('disk error')
    monkeypatch.setattr(collector, '_snapshot', failure)
    assert poll(collector)['status'] == 'feed_error'
    assert ref.correlate([999], [50])['rmse_hz'] is None


def test_stop_cancels_commit_after_inflight_fetch(live, tmp_path):
    ref, _ = live
    entered, release = threading.Event(), threading.Event()
    def fetch(url, **kwargs):
        entered.set()
        assert release.wait(5)
        return mock_fetch()(url, **kwargs)
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=fetch, timeout_seconds=.01)
    collector.start()
    assert entered.wait(2)
    try:
        assert not collector.stop()
        assert collector._thread.is_alive()
    finally:
        release.set()
        collector._thread.join(3)
    assert collector.stop()
    assert ref.status()['status'] == 'warming_up'
    assert collector._csv.read_text() == 'timestamp,frequency_hz,quality\n'
    assert [json.loads(line)['event'] for line in collector._journal.read_text().splitlines()] == ['provenance']


@pytest.mark.parametrize('stage', ['decode', 'prepare', 'fetch_error'])
def test_stop_during_later_stages_never_starts_an_archive_transaction(live, tmp_path, monkeypatch, stage):
    from dataclasses import replace
    ref, _ = live
    entered, release = threading.Event(), threading.Event()
    def pause():
        entered.set()
        assert release.wait(2)
    if stage == 'decode':
        decode = ref.spec.decode
        def paused_decode(body):
            pause()
            return decode(body)
        ref.spec = replace(ref.spec, decode=paused_decode)
    elif stage == 'prepare':
        prepare = ref._prepare
        def paused_prepare(samples, observed):
            pause()
            return prepare(samples, observed)
        monkeypatch.setattr(ref, '_prepare', paused_prepare)
    fetch = mock_fetch()
    if stage == 'fetch_error':
        def fetch(*args, **kwargs):
            pause()
            raise TimeoutError('cancelled request failed')
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=fetch)
    before = collector._journal.read_text()
    collector.start()
    original_join = collector._thread.join
    try:
        assert entered.wait(2)
        monkeypatch.setattr(collector._thread, 'join', lambda timeout: None)
        assert not collector.stop()
    finally:
        release.set()
        original_join(2)
    assert collector.stop()
    assert ref.status()['status'] == 'warming_up'
    assert collector._journal.read_text() == before
    assert collector._csv.read_text() == 'timestamp,frequency_hz,quality\n'


def test_journal_stat_failure_is_fatal_and_stops_fetches(live, tmp_path, monkeypatch):
    ref, _ = live
    calls = []
    original_fetch = mock_fetch()
    def fetch(*args, **kwargs):
        calls.append(True)
        return original_fetch(*args, **kwargs)
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=fetch)
    original_stat = type(collector._journal).stat
    def stat(path, *args, **kwargs):
        if path == collector._journal:
            raise OSError('journal storage unavailable')
        return original_stat(path, *args, **kwargs)
    monkeypatch.setattr(type(collector._journal), 'stat', stat)
    status = poll(collector)
    assert status['status'] == 'feed_error' and status['fatal']
    assert status['error_code'] == 'archive_error'
    poll(collector)
    assert len(calls) == 1


def test_snapshot_replace_failure_is_fatal(live, tmp_path, monkeypatch):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    def fail(*args):
        raise OSError('snapshot rename failed')
    monkeypatch.setattr(feed.os, 'replace', fail)
    status = poll(collector)
    assert status['status'] == 'feed_error' and status['fatal']
    assert status['error_code'] == 'archive_error'
    assert collector._snapshot_tmp.exists()
    assert ref.correlate([999], [50])['rmse_hz'] is None


@pytest.mark.parametrize('stage', ['snapshot_replace', 'journal_stat', 'archive_full'])
def test_fatal_archive_failure_is_not_hidden_during_shutdown(live, tmp_path, monkeypatch, stage):
    ref, _ = live
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=mock_fetch())
    if stage == 'snapshot_replace':
        def replace(*args):
            collector._stop.set()
            raise OSError('snapshot failed during shutdown')
        monkeypatch.setattr(feed.os, 'replace', replace)
    else:
        original_stat = type(collector._journal).stat
        def stat(path, *args, **kwargs):
            if path == collector._journal:
                collector._stop.set()
                if stage == 'journal_stat':
                    raise OSError('journal unavailable during shutdown')
                return type('Full', (), {'st_size': feed._MAX_JOURNAL})()
            return original_stat(path, *args, **kwargs)
        monkeypatch.setattr(type(collector._journal), 'stat', stat)
    result = poll(collector)
    assert result['collection_stopped']
    assert result['status'] == 'feed_error' and result['fatal']
    assert result['error']
    assert result['error_code'] == ('archive_full' if stage == 'archive_full' else 'archive_error')
    assert collector.stop()
    assert ref.correlate([998, 999], [50, 50.01])['correlation'] is None
    assert poll(collector)['fatal']


def test_stop_before_poll_never_fetches(live, tmp_path):
    ref, _ = live
    def fail_if_called(*args, **kwargs):
        raise AssertionError('stopped collector fetched')
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=fail_if_called)
    assert collector.stop()
    assert poll(collector)['collection_stopped']


def test_provider_floor_shutdown_and_concurrent_read(live, tmp_path):
    ref, _ = live
    called = threading.Event()
    def fetch(url, **kwargs):
        called.set()
        return mock_fetch()(url, **kwargs)
    collector = feed.GridFeedCollector(ref, tmp_path, fetch=fetch)
    with collector:
        assert called.wait(2)
        for _ in range(50):
            result = ref.correlate([998, 999], [50, 50.01])
            json.dumps(result, allow_nan=False)
        with collector._poll_lock:
            assert collector._next_poll > 0
        assert collector.poll_once()['poll_deferred']
    assert collector.stop()
    assert not collector._thread.is_alive()
