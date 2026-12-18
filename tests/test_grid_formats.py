"""Publisher format normalization without losing chronology or quality gaps."""

from datetime import datetime, timezone
import json

import numpy as np
import pytest

from audioanalysisx1.grid_reference import GridReference


def read(path, **kwargs):
    return GridReference.from_csv(path, region='test', source_url='https://example.org/published', **kwargs)


def test_neso_day_first_dates_require_explicit_format_and_zone(tmp_path):
    path = tmp_path / 'neso.csv'
    path.write_text('dtm,f\n31/01/2014 23:59:58,50.031\n31/01/2014 23:59:59,50.026\n')
    options = dict(timestamp_column='dtm', frequency_column='f', timestamp_format='%d/%m/%Y %H:%M:%S')
    with pytest.raises(ValueError, match='timezone'):
        read(path, **options)
    reference = read(path, **options, timezone='UTC')
    assert reference._timestamps[0] == datetime(2014, 1, 31, 23, 59, 58, tzinfo=timezone.utc).timestamp()
    assert reference._frequencies.tolist() == [50.031, 50.026]
    assert reference.provenance['csv_format']['timestamp_format'] == options['timestamp_format']
    assert reference.provenance['csv_format']['timezone'] == 'UTC'


def test_raw_millihertz_deviations_become_absolute_sixty_hz(tmp_path):
    path = tmp_path / 'research.csv'
    path.write_text('Time;f60_US_TX01;QI\n2019-05-15 00:00:00;3.26219;0\n2019-05-15 00:00:01;-31.4;0\n')
    reference = read(path, nominal_hz=60, delimiter=';', timestamp_column='Time',
                     frequency_column='f60_US_TX01', frequency_unit='mHz_deviation',
                     timezone='UTC', quality_column='QI')
    np.testing.assert_allclose(reference._frequencies, [60.00326219, 59.9686])
    assert reference.provenance['csv_format']['frequency_unit'] == 'mHz_deviation'
    assert reference.provenance['rejected_quality_rows'] == 0
    json.dumps(reference.provenance, allow_nan=False)
    with pytest.raises(ValueError, match='within nominal'):
        read(path, nominal_hz=60, delimiter=';', timestamp_column='Time',
             frequency_column='f60_US_TX01', timezone='UTC')


def test_quality_failures_are_masked_not_dropped_or_interpolated(tmp_path):
    path = tmp_path / 'quality.csv'
    path.write_text('timestamp,frequency_hz,QI\n0,60.01,0\n1,60.02,0\n2,nan,1\n3,60.04,0\n4,60.05,0\n5,60.06,2\n6,60.07,0\n7,60.08,0\n')
    reference = read(path, nominal_hz=60, quality_column='QI')
    assert len(reference._timestamps) == 8
    assert reference.provenance['rejected_quality_rows'] == 2
    times = [0, 0.5, 1, 1.5, 2, 2.5, 3, 4, 4.5, 5, 5.5, 6, 7]
    measured = [60.01 + time * 0.01 for time in times]
    result = reference.correlate(times, measured)
    assert result['coverage']['quality_gap_points'] == 6
    assert result['paired_points'] == 7
    assert result['correlation'] == pytest.approx(1)
    assert result['status'] == 'compared'
    assert result['rmse_hz'] < 1e-12
    json.dumps(result, allow_nan=False)
    # An exact good sample just after a quality gap must remain usable.
    assert reference.correlate([3], [60.04])['paired_points'] == 1
    only_bad = reference.correlate([1.5, 2, 2.5], [60, 60, 60])
    assert only_bad['status'] == 'reference_gaps'
    assert only_bad['rmse_hz'] is None


def test_custom_quality_code_and_chronology_of_bad_rows(tmp_path):
    path = tmp_path / 'custom.csv'
    path.write_text('timestamp,frequency_hz,q\n0,50,OK\n1,50.1,OK\n')
    assert read(path, quality_column='q', valid_quality_values=['OK']).provenance['rejected_quality_rows'] == 0
    with pytest.raises(ValueError, match='valid-quality'):
        read(path, quality_column='q')
    path.write_text('timestamp,frequency_hz,q\n0,50,OK\n1,50.1,OK\n1,bad,FAIL\n')
    with pytest.raises(ValueError, match='strictly increasing'):
        read(path, quality_column='q', valid_quality_values=['OK'])


@pytest.mark.parametrize('kwargs', [
    {'delimiter': ''}, {'delimiter': ';;'}, {'delimiter': '\n'}, {'delimiter': None},
    {'timestamp_format': ''}, {'timestamp_format': 42}, {'frequency_unit': 'mHz'},
    {'quality_column': ''}, {'quality_column': 'timestamp'},
    {'quality_column': 'q', 'valid_quality_values': []},
    {'quality_column': 'q', 'valid_quality_values': '0'},
])
def test_invalid_normalization_options_fail_before_file_access(tmp_path, kwargs):
    with pytest.raises(ValueError):
        read(tmp_path / 'does-not-exist.csv', **kwargs)


def test_missing_quality_column_and_wrong_date_format(tmp_path):
    path = tmp_path / 'reference.csv'
    path.write_text('timestamp,frequency_hz\n0,50\n1,50.1\n')
    with pytest.raises(ValueError, match='columns'):
        read(path, quality_column='QI')
    with pytest.raises(ValueError, match='does not match'):
        read(path, timestamp_format='%d/%m/%Y')
