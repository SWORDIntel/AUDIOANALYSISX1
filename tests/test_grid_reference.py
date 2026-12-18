"""Generated local CSV tests; never download historical datasets."""

from datetime import datetime, timezone
import hashlib
import json

import numpy as np
import pytest

from audioanalysisx1.grid_reference import GridReference


@pytest.fixture
def load(tmp_path):
    def create(rows, header='timestamp,frequency_hz', **kwargs):
        path = tmp_path / 'reference.csv'
        path.write_text(header + '\n' + '\n'.join(f'{t},{f}' for t, f in rows) + '\n')
        return GridReference.from_csv(path, region='GB', source_url='https://api.neso.energy/', **kwargs)
    return create


def test_epoch_correlation_and_provenance(load):
    times = np.arange(12) + 1700000000
    values = 50 + 0.03 * np.sin(np.arange(12))
    reference = load(zip(times, values))
    result = reference.correlate(times, values)
    assert result['status'] == 'compared'
    assert result['paired_points'] == 12
    assert result['correlation'] == pytest.approx(1)
    assert result['rmse_hz'] == 0
    assert result['coverage']['paired_fraction'] == 1
    provenance = result['provenance']
    assert provenance['region'] == 'GB'
    assert provenance['source_url'] == 'https://api.neso.energy/'
    assert provenance['sha256'] == hashlib.sha256(open(provenance['path'], 'rb').read()).hexdigest()
    assert reference.nominal_hz == 50
    json.dumps(result, allow_nan=False)


def test_interpolation_and_no_offset_search(load):
    reference = load((i, 50 + 0.01 * i ** 2) for i in range(10))
    times = np.arange(8) + 0.5
    values = np.interp(times, np.arange(10), 50 + 0.01 * np.arange(10) ** 2)
    result = reference.correlate(times, values)
    assert result['status'] == 'compared'
    assert result['rmse_hz'] == 0
    assert reference.correlate(times + 1000, values)['status'] == 'out_of_range'


@pytest.mark.parametrize('suffix', ['Z', '+00:00', '+01:00'])
def test_iso_offset_timestamps(load, suffix):
    reference = load([(f'2025-01-01T00:00:0{i}{suffix}', 50 + i * 0.01) for i in range(6)])
    query = [f'2025-01-01T00:00:0{i}{suffix}' for i in range(6)]
    assert reference.correlate(query, 50 + np.arange(6) * 0.01)['paired_points'] == 6


def test_neso_naive_columns_require_timezone(load):
    rows = [(f'2014-01-01T00:00:0{i}', 50 + i * 0.01) for i in range(6)]
    with pytest.raises(ValueError, match='timezone'):
        load(rows, header='dtm,f', timestamp_column='dtm', frequency_column='f')
    reference = load(rows, header='dtm,f', timestamp_column='dtm', frequency_column='f', timezone='UTC')
    times = [datetime(2014, 1, 1, 0, 0, i, tzinfo=timezone.utc) for i in range(6)]
    assert reference.correlate(times, 50 + np.arange(6) * 0.01)['status'] == 'compared'


def test_unknown_timezone_is_a_validation_error(load):
    with pytest.raises(ValueError, match='timezone'):
        load([(0, 50), (1, 50.1)], timezone='Not/A_Timezone')


@pytest.mark.parametrize('timestamp', ['2025-10-26T01:30:00', '2025-03-30T01:30:00'])
def test_ambiguous_and_nonexistent_local_times_rejected(load, timestamp):
    with pytest.raises(ValueError, match='ambiguous|nonexistent'):
        load([(timestamp, 50), ('2025-12-01T00:00:00', 50)], timezone='Europe/London')


def test_gap_rejection_preserves_exact_endpoints(load):
    times = [0, 1, 2, 3, 4, 100, 101, 102, 103, 104]
    reference = load((t, 50 + t / 100) for t in times)
    result = reference.correlate([0, 1, 2, 50, 99, 100, 101, 104, 105], [50] * 9)
    assert result['paired_points'] == 6
    assert result['status'] == 'constant_series'
    assert result['coverage']['gap_points'] == 2
    assert result['coverage']['out_of_range_points'] == 1
    assert reference.correlate([50, 60], [50, 50])['status'] == 'reference_gaps'
    assert reference.max_gap_seconds == 3


def test_hard_gap_ceiling_even_for_sparse_reference(load):
    reference = load([(0, 50), (1000, 50.1), (2000, 50.2)])
    assert reference.max_gap_seconds == 60
    assert reference.correlate([500], [50])['status'] == 'reference_gaps'


@pytest.mark.parametrize('kind', ['both', 'reference', 'observed', 'tiny_variation'])
def test_constant_or_nearly_constant_series_has_no_correlation(load, kind):
    ref_values = [50] * 6 if kind in ('both', 'reference') else 50 + np.arange(6) * 0.01
    observed = [50] * 6 if kind in ('both', 'observed') else ref_values
    if kind == 'tiny_variation':
        observed = 50 + np.arange(6) * 1e-8
    result = load(enumerate(ref_values)).correlate(range(6), observed)
    assert result['status'] == 'constant_series'
    assert result['correlation'] is None
    assert result['rmse_hz'] is not None
    json.dumps(result, allow_nan=False)


def test_missing_empty_insufficient_and_partial_coverage(load):
    reference = load((i, 50 + i * 0.01) for i in range(10))
    assert reference.correlate([], [])['status'] == 'insufficient_samples'
    assert reference.correlate([0, 1], [None, None])['paired_points'] == 0
    assert reference.correlate([0, 1, 2, 3], [50, 50.01, 50.02, 50.03])['correlation'] is None
    result = reference.correlate([-1, 0, 1, 2, 3, 4, 5, 12], [None, 50, 50.01, None, 50.03, 50.04, 50.05, 50])
    assert result['status'] == 'compared'
    assert result['paired_points'] == 5
    assert result['coverage']['missing_points'] == 2
    assert result['coverage']['out_of_range_points'] == 2


@pytest.mark.parametrize('rows', [[], [(0, 50)], [(0, 50), (0, 50.1)], [(1, 50), (0, 50)],
                                  [('nan', 50), (1, 50)], [('inf', 50), (1, 50)],
                                  [('not a date', 50), (1, 50)], [(0, 'nan'), (1, 50)],
                                  [(0, 'inf'), (1, 50)], [(0, 'bad'), (1, 50)],
                                  [(0, 40), (1, 50)], [(0, 60), (1, 50)]])
def test_invalid_reference_rows(load, rows):
    with pytest.raises(ValueError):
        load(rows)


@pytest.mark.parametrize('header', ['timestamp,other', 'timestamp,timestamp,frequency_hz'])
def test_invalid_headers(load, header):
    with pytest.raises(ValueError):
        load([(0, 50), (1, 50)], header=header)


@pytest.mark.parametrize('kwargs', [{'region': ''}, {'source_url': ''}, {'nominal_hz': 55},
                                   {'timezone': 123}, {'frequency_column': 'timestamp'}])
def test_invalid_import_options(tmp_path, kwargs):
    options = dict(region='GB', source_url='https://example.org')
    options.update(kwargs)
    with pytest.raises(ValueError):
        GridReference.from_csv(tmp_path / 'unused.csv', **options)


@pytest.mark.parametrize('times,values', [([0], []), ([1, 0], [50, 50]), ([0, 0], [50, 50]),
                                         ([float('nan')], [50]), ([0], [float('nan')]),
                                         ([0], [float('inf')]), ([0], [100]),
                                         (['2025-01-01T00:00:00'], [50])])
def test_invalid_queries(load, times, values):
    reference = load([(0, 50), (1, 50.1)])
    with pytest.raises(ValueError):
        reference.correlate(times, values)


def test_sixty_hz_reference(load):
    reference = load([(i, 60 + i * 0.01) for i in range(6)], nominal_hz=60)
    result = reference.correlate(range(6), 60 + np.arange(6) * 0.01)
    assert reference.nominal_hz == 60
    assert result['correlation'] == pytest.approx(1)


def test_csv_resource_limits(tmp_path, monkeypatch):
    import audioanalysisx1.grid_reference as module
    path = tmp_path / 'small.csv'
    path.write_text('timestamp,frequency_hz\n0,50\n1,50\n2,50\n')
    monkeypatch.setattr(module, '_MAX_BYTES', 4)
    with pytest.raises(ValueError, match='128MiB'):
        GridReference.from_csv(path, region='GB', source_url='https://example.org')
    monkeypatch.setattr(module, '_MAX_BYTES', 1000)
    monkeypatch.setattr(module, '_MAX_ROWS', 2)
    with pytest.raises(ValueError, match='2M rows'):
        GridReference.from_csv(path, region='GB', source_url='https://example.org')
