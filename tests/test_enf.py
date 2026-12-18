"""Deterministic narrow-band ENF measurement checks, not attribution tests."""

import json

import numpy as np
import pytest

from audioanalysisx1.enf import ENFAnalyzer


def tone(frequency, sample_rate=1000, duration=8):
    return np.sin(2 * np.pi * frequency * np.arange(int(sample_rate * duration)) / sample_rate)


@pytest.mark.parametrize('nominal', [50, 60, 100, 120])
@pytest.mark.parametrize('drift', [-0.63, 0.037, 0.49])
def test_all_bands_off_bin(nominal, drift):
    result = ENFAnalyzer(1000).analyze(tone(nominal + drift))
    band = next(b for b in result['bands'] if b['nominal_hz'] == nominal)
    assert band['detected']
    assert band['frequency_hz'] == pytest.approx(nominal + drift, abs=0.01)
    assert band['grid_frequency_hz'] == pytest.approx((nominal + drift) / (2 if nominal >= 100 else 1), abs=0.005)
    assert band['snr_db'] >= 12
    assert result['duration_seconds'] == 8
    json.dumps(result, allow_nan=False)


def test_multiple_fundamentals_and_harmonics():
    audio = sum(tone(frequency) for frequency in [50.13, 60.21, 100.26, 120.42])
    bands = ENFAnalyzer(1000).analyze(audio)['bands']
    assert all(band['detected'] for band in bands)
    assert bands[0]['grid_frequency_hz'] == pytest.approx(bands[2]['grid_frequency_hz'], abs=0.01)
    assert bands[1]['grid_frequency_hz'] == pytest.approx(bands[3]['grid_frequency_hz'], abs=0.01)


def test_slow_intra_window_drift_measures_midpoint():
    time = np.arange(8000) / 1000
    audio = np.sin(2 * np.pi * (49.9 * time + 0.2 / 16 * time ** 2))
    band = ENFAnalyzer(1000).analyze(audio)['bands'][0]
    assert band['detected']
    assert band['frequency_hz'] == pytest.approx(50, abs=0.01)


def test_antiphase_stereo_does_not_cancel():
    audio = tone(60.123)
    result = ENFAnalyzer(1000).analyze(np.column_stack([audio, -audio]))
    assert result['selected_channel'] in (0, 1)
    assert result['bands'][1]['detected']
    assert result['bands'][1]['frequency_hz'] == pytest.approx(60.123, abs=0.01)


def test_highest_energy_channel_used():
    result = ENFAnalyzer(1000).analyze(np.column_stack([tone(50.1) * 0.1, tone(60.2)]))
    assert result['selected_channel'] == 1
    assert result['bands'][1]['detected']


@pytest.mark.parametrize('audio', [np.zeros(8000), np.ones(8000), np.random.default_rng(12).normal(size=8000)])
def test_silence_dc_noise_not_detected(audio):
    result = ENFAnalyzer(1000).analyze(audio)
    assert not any(b['detected'] for b in result['bands'])
    assert all(b['frequency_hz'] is None and b['grid_frequency_hz'] is None for b in result['bands'])
    json.dumps(result, allow_nan=False)
    if not np.std(audio):
        assert all(b['snr_db'] is None for b in result['bands'])


@pytest.mark.parametrize('frequency', [45, 49.05, 50.95, 58.95, 61.01, 98.95, 101.05, 118.95, 121.05, 130, 180])
def test_strong_tones_outside_search_not_detected(frequency):
    result = ENFAnalyzer(1000).analyze(tone(frequency))
    assert not any(b['detected'] for b in result['bands'])


def test_noisy_tone_and_finite_large_pcm():
    audio = tone(50.11) + np.random.default_rng(123).normal(scale=0.2, size=8000)
    assert ENFAnalyzer(1000).analyze(audio)['bands'][0]['detected']
    result = ENFAnalyzer(1000).analyze(tone(60.2) * 1e300)
    assert result['bands'][1]['detected']
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('rate', [0, -1, 120, 250, float('nan'), float('inf'), 384001])
def test_bad_sample_rate(rate):
    with pytest.raises(ValueError):
        ENFAnalyzer(rate)


@pytest.mark.parametrize('kwargs', [{'search_hz': 0}, {'search_hz': 3}, {'search_hz': float('nan')},
                                   {'min_snr_db': 0}, {'min_snr_db': float('inf')}])
def test_bad_parameters(kwargs):
    with pytest.raises(ValueError):
        ENFAnalyzer(1000, **kwargs)


@pytest.mark.parametrize('audio', [np.zeros(3999), np.array([]), np.zeros((8000, 0)), np.zeros((8000, 33)),
                                  np.zeros((10, 10, 10)), np.zeros(8000, dtype=int),
                                  np.full(8000, np.nan), np.full(8000, np.inf), np.zeros(120001)])
def test_invalid_pcm(audio):
    with pytest.raises(ValueError):
        ENFAnalyzer(1000).analyze(audio)


def test_lowest_supported_rate_four_second_minimum():
    result = ENFAnalyzer(256).analyze(tone(120.13, sample_rate=256, duration=4))
    assert result['bands'][3]['detected']
    assert result['bands'][3]['frequency_hz'] == pytest.approx(120.13, abs=0.01)


@pytest.mark.parametrize('duration', [4, 8, 12, 16])
@pytest.mark.parametrize('frequency', [42.625, 42.75, 57.375, 92.75, 112.75, 127.25])
def test_distant_tone_sidelobes_are_not_hum(duration, frequency):
    audio = tone(frequency, duration=duration).astype(np.float32)
    result = ENFAnalyzer(1000).analyze(audio)
    assert not any(band['detected'] for band in result['bands'])


def test_distant_tone_live_rate_stereo_and_weaker_real_hum():
    audio = tone(92.75, sample_rate=48000, duration=12).astype(np.float32)
    result = ENFAnalyzer(48000).analyze(np.column_stack((audio, -audio)))
    assert not any(band['detected'] for band in result['bands'])
    # Keep genuine hum 60dB below a distant stronger tone measurable.
    audio = tone(300.25) + 0.001 * tone(50.11)
    result = ENFAnalyzer(1000).analyze(audio)
    assert result['bands'][0]['detected']
    assert result['bands'][0]['frequency_hz'] == pytest.approx(50.11, abs=0.01)


def test_sub_bin_search_without_candidate_bins_is_undetected():
    result = ENFAnalyzer(44100, search_hz=1e-8).analyze(np.zeros(176401))
    assert not any(band['detected'] for band in result['bands'])
    json.dumps(result, allow_nan=False)
