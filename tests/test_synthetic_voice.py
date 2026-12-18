"""Signal fixtures check measurements/gates, not AI classification accuracy.

The model boundary is mocked: these tests never download or load real weights.
"""

from contextlib import contextmanager
import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from audioanalysisx1.synthetic_voice import SyntheticVoiceAnalyzer, _label_semantics


def voiced(sample_rate=16000, duration=4, moving=False):
    time = np.arange(int(sample_rate * duration)) / sample_rate
    phase = 2 * np.pi * (125 * time + (3 * np.sin(2 * np.pi * 0.7 * time) if moving else 0))
    audio = sum(np.sin(harmonic * phase) / harmonic for harmonic in range(1, 20))
    if moving:
        audio *= 0.5 + 0.4 * np.sin(2 * np.pi * 2.3 * time)
    return 0.4 * audio


def test_periodic_speech_like_fixture_has_indicators_but_no_ai_verdict():
    result = SyntheticVoiceAnalyzer(16000).analyze(voiced())
    assert result['status'] == 'inconclusive'
    assert result['speech_evidence']
    assert result['measurements']['speech_like_frames'] > 15
    assert {item['name'] for item in result['indicators']} == {
        'stationary_voiced_structure', 'repeated_voiced_waveform'}
    assert all(item['kind'] == 'heuristic_non_specific' for item in result['indicators'])
    assert 'ai_detected' not in result
    assert result['models'] == []
    json.dumps(result, allow_nan=False)


def test_modulated_fixture_is_not_certified_human():
    result = SyntheticVoiceAnalyzer(16000).analyze(voiced(moving=True))
    assert result['status'] == 'inconclusive'
    assert result['speech_evidence']
    assert result['measurements']['voiced_pitch_cv'] > 0.015
    assert 'stationary_voiced_structure' not in [item['name'] for item in result['indicators']]
    assert 'human' not in result.values()


@pytest.mark.parametrize('frequency', [50, 60, 100, 120, 440, 1000, 3000])
def test_single_tone_including_enf_is_not_speech(frequency):
    time = np.arange(64000) / 16000
    result = SyntheticVoiceAnalyzer(16000).analyze(0.5 * np.sin(2 * np.pi * frequency * time))
    assert result['status'] == 'insufficient_signal'
    assert not result['speech_evidence']
    assert result['indicators'] == []
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('audio', [np.zeros(32000), np.ones(32000),
                                  np.random.default_rng(4).normal(0, 0.1, 32000)])
def test_silence_dc_noise_insufficient(audio):
    result = SyntheticVoiceAnalyzer(16000).analyze(audio)
    assert result['status'] == 'insufficient_signal'
    assert result['indicators'] == []


def test_antiphase_and_strongest_channel():
    audio = voiced()
    analyzer = SyntheticVoiceAnalyzer(16000)
    expected = analyzer.analyze(audio)
    result = analyzer.analyze(np.column_stack([audio * 0.1, -audio]))
    assert result['selected_channel'] == 1
    assert result['measurements'] == pytest.approx(expected['measurements'])
    assert result['indicators'] == expected['indicators']


@pytest.mark.parametrize('sample_rate', [8000, 44100, 48000, 96000])
def test_rate_conversion(sample_rate):
    result = SyntheticVoiceAnalyzer(sample_rate).analyze(voiced(sample_rate))
    assert result['speech_evidence']
    assert result['measurements']['analysis_sample_rate'] == 8000
    assert result['duration_seconds'] == 4


@pytest.mark.parametrize('dtype', [np.int16, np.int32, np.uint8])
def test_integer_pcm(dtype):
    info = np.iinfo(dtype)
    if dtype == np.uint8:
        audio = (voiced() * 127 + 128).astype(dtype)
    else:
        audio = (voiced() * info.max).astype(dtype)
    assert SyntheticVoiceAnalyzer(16000).analyze(audio)['speech_evidence']


def test_short_empty_nonfinite_shapes_are_json_safe():
    analyzer = SyntheticVoiceAnalyzer(16000)
    for audio in [np.zeros(100), [], np.array([np.nan]), np.array([np.inf]),
                  np.zeros((32, 0)), np.zeros((32, 33)), np.zeros((2, 2, 2)),
                  np.array(['text']), np.ones(960001), np.ones(100, dtype=complex)]:
        result = analyzer.analyze(audio)
        assert result['status'] == 'insufficient_signal'
        assert result['reason'] in {'invalid_audio', 'window_too_short'}
        json.dumps(result, allow_nan=False)


def test_huge_finite_input_does_not_overflow():
    result = SyntheticVoiceAnalyzer(16000).analyze(voiced() * 1e300)
    assert result['speech_evidence']
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('rate', [0, 999, 384001, 16000.5, np.nan, np.inf, True, '16000', None, 16000 + 0j])
def test_invalid_configuration(rate):
    with pytest.raises(ValueError):
        SyntheticVoiceAnalyzer(rate)


class Tensor:
    def __init__(self, value, calls):
        self.value = np.asarray(value)
        self.calls = calls

    def to(self, device):
        self.calls.append(('tensor_device', device))
        return self

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self.value


@pytest.fixture
def model_boundary(monkeypatch, tmp_path):
    calls = []
    settings = {'rate': 22050, 'labels': {0: 'REAL', 1: 'FAKE'}, 'logits': [[-1, 1]], 'failure': None}
    directory = tmp_path / 'classifier'
    directory.mkdir()
    (directory / 'model.safetensors').write_bytes(b'not real weights: loaders mocked')

    class Extractor:
        @property
        def sampling_rate(self):
            return settings['rate']

        @classmethod
        def from_pretrained(cls, path, **kwargs):
            calls.append(('extractor_load', path, kwargs))
            return cls()

        def __call__(self, audio, **kwargs):
            calls.append(('extract', audio.copy(), kwargs))
            return {'input_values': Tensor(audio[None], calls)}

    class Model:
        @classmethod
        def from_pretrained(cls, path, **kwargs):
            calls.append(('model_load', path, kwargs))
            if settings['failure']:
                raise RuntimeError(settings['failure'])
            return cls()

        @property
        def config(self):
            return SimpleNamespace(id2label=settings['labels'], model_type='mock_anti_spoof',
                                   problem_type=settings.get('problem_type'))

        def to(self, device):
            calls.append(('model_device', device))
            return self

        def eval(self):
            calls.append(('eval',))
            return self

        def __call__(self, **kwargs):
            assert ('no_grad_enter',) in calls
            assert ('eval',) in calls
            calls.append(('inference',))
            return SimpleNamespace(logits=Tensor(settings['logits'], calls))

    @contextmanager
    def no_grad():
        calls.append(('no_grad_enter',))
        yield
        calls.append(('no_grad_exit',))

    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(no_grad=no_grad))
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(
        AutoFeatureExtractor=Extractor, AutoModelForAudioClassification=Model))
    return directory, calls, settings


def test_local_model_boundary_resampling_no_download_eval_cpu(model_boundary):
    directory, calls, settings = model_boundary
    analyzer = SyntheticVoiceAnalyzer(48000, [directory])
    assert calls == []
    result = analyzer.analyze(voiced(48000))
    model = result['models'][0]
    assert result['status'] == 'inconclusive'
    assert model['status'] == 'ok'
    assert model['prediction'] == 'synthetic'
    assert model['score_interpretation'] == 'uncalibrated_softmax'
    assert model['provenance'] == {'local_only': True, 'remote_code': False,
                                   'weights': 'safetensors', 'device': 'cpu'}
    extract = next(call for call in calls if call[0] == 'extract')
    assert extract[1].shape == (4 * 22050,)
    assert extract[1].dtype == np.float32
    assert extract[2] == {'sampling_rate': 22050, 'return_tensors': 'pt', 'padding': True}
    assert np.argmax(np.abs(np.fft.rfft(extract[1]))) / 4 == pytest.approx(125, abs=0.3)
    loads = [call for call in calls if call[0].endswith('_load')]
    assert all(call[2]['local_files_only'] is True for call in loads)
    assert all(call[2]['trust_remote_code'] is False for call in loads)
    assert next(call for call in loads if call[0] == 'model_load')[2]['use_safetensors'] is True
    assert ('model_device', 'cpu') in calls
    assert ('tensor_device', 'cpu') in calls
    assert ('no_grad_exit',) in calls
    analyzer.analyze(voiced(48000))
    assert len([call for call in calls if call[0] == 'model_load']) == 1
    json.dumps(result, allow_nan=False)


def test_insufficient_signal_never_loads_model(model_boundary):
    directory, calls, settings = model_boundary
    result = SyntheticVoiceAnalyzer(16000, [directory]).analyze(np.zeros(32000))
    assert result['models'][0]['status'] == 'skipped_insufficient_signal'
    assert calls == []


@pytest.mark.parametrize('labels', [
    {0: 'LABEL_0', 1: 'LABEL_1'}, {0: 'cat', 1: 'dog'},
    {0: 'human', 1: 'synthetic', 2: 'music'}, {0: 'fake', 1: 'spoof'},
    {1: 'REAL', 2: 'FAKE'},
])
def test_unknown_or_incompatible_labels_fail_explicitly(model_boundary, labels):
    directory, calls, settings = model_boundary
    settings['labels'] = labels
    result = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())
    assert result['models'][0]['status'] == 'error'
    assert 'error' in result['models'][0]
    assert 'prediction' not in result['models'][0]
    assert not any(call[0] == 'inference' for call in calls)


@pytest.mark.parametrize('labels', [{0: 'bonafide', 1: 'spoof'}, {'0': 'SYNTHETIC', '1': 'Human'},
                                   {0: 'voice_cloning', 1: 'real'}])
def test_supported_explicit_label_order(labels):
    names, meanings = _label_semantics(labels)
    assert set(meanings) == {'bona_fide', 'synthetic'}
    assert len(names) == 2


@pytest.mark.parametrize('logits', [[[np.nan, 0]], [[np.inf, -1]], [[1, 2, 3]], [[0, 1], [2, 3]]])
def test_invalid_logits_do_not_make_predictions(model_boundary, logits):
    directory, calls, settings = model_boundary
    settings['logits'] = logits
    result = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())
    assert result['models'][0]['status'] == 'error'
    assert 'prediction' not in result['models'][0]
    json.dumps(result, allow_nan=False)


def test_model_failure_is_explicit_and_cached(model_boundary):
    directory, calls, settings = model_boundary
    settings['failure'] = 'architecture unavailable'
    analyzer = SyntheticVoiceAnalyzer(16000, [directory])
    for _ in range(2):
        model = analyzer.analyze(voiced())['models'][0]
        assert model['status'] == 'error'
        assert 'architecture unavailable' in model['error']
    assert len([call for call in calls if call[0] == 'model_load']) == 1


def test_missing_local_directory_and_pickle_only_rejected(tmp_path, model_boundary):
    _, calls, _ = model_boundary
    directory = tmp_path / 'pickle-only'
    directory.mkdir()
    (directory / 'pytorch_model.bin').write_bytes(b'not loaded')
    analyzer = SyntheticVoiceAnalyzer(16000, [tmp_path / 'missing', directory, 'organization/hub-model'])
    models = analyzer.analyze(voiced())['models']
    assert all(model['status'] == 'error' for model in models)
    assert 'local directory' in models[0]['error']
    assert 'pickle' in models[1]['error']
    assert calls == []


def test_model_disagreement_is_preserved(model_boundary, tmp_path):
    directory, calls, settings = model_boundary
    second = tmp_path / 'second'
    second.mkdir()
    (second / 'model.safetensors').touch()
    analyzer = SyntheticVoiceAnalyzer(16000, [directory, second])
    analyzer._load_model(str(directory))
    analyzer._load_model(str(second))
    # Use two separate fixed model outputs, rather than a shared changing fixture.
    for path, logits in [(str(directory), [[1, 0]]), (str(second), [[0, 1]])]:
        class FixedModel:
            config = SimpleNamespace(model_type='mock_anti_spoof')

            def __init__(self, values):
                self.values = values

            def __call__(self, **kwargs):
                return SimpleNamespace(logits=Tensor(self.values, calls))
        loaded = analyzer._model_cache[path]
        analyzer._model_cache[path] = (*loaded[:2], FixedModel(logits), *loaded[3:])
    result = analyzer.analyze(voiced())
    assert [model['prediction'] for model in result['models']] == ['bona_fide', 'synthetic']
    assert result['status'] == 'inconclusive'


@pytest.mark.parametrize('rate', [1000, 4000, 7999])
def test_low_bandwidth_is_insufficient_without_loading_models(rate, model_boundary):
    directory, calls, _ = model_boundary
    result = SyntheticVoiceAnalyzer(rate, [directory]).analyze(voiced(rate))
    assert result['status'] == 'insufficient_signal'
    assert result['reason'] == 'insufficient_bandwidth'
    assert result['models'][0]['status'] == 'skipped_insufficient_signal'
    assert calls == []


def test_sixty_second_window_supported():
    result = SyntheticVoiceAnalyzer(8000).analyze(voiced(8000, duration=60))
    assert result['status'] == 'inconclusive'
    assert result['duration_seconds'] == 60
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('frequencies', [(50, 60, 100, 120), (50, 100, 150, 200, 250, 300, 350, 400),
                                       (120, 240, 360)])
def test_narrow_mains_harmonics_are_not_speech(frequencies):
    time = np.arange(64000) / 16000
    audio = sum(np.sin(2 * np.pi * frequency * time) for frequency in frequencies) / len(frequencies)
    assert SyntheticVoiceAnalyzer(16000).analyze(audio)['status'] == 'insufficient_signal'


def test_model_keeps_bandwidth_above_heuristic_nyquist(model_boundary):
    directory, calls, _ = model_boundary
    time = np.arange(48000 * 4) / 48000
    audio = voiced(48000) + 0.04 * np.sin(2 * np.pi * 6000 * time)
    model = SyntheticVoiceAnalyzer(48000, [directory]).analyze(audio)['models'][0]
    assert model['status'] == 'ok'
    resampled = next(call[1] for call in calls if call[0] == 'extract')
    assert abs(np.fft.rfft(resampled)[6000 * 4]) > 1000


@pytest.mark.parametrize('rate', [0, 16000.5, np.nan, 384000, None])
def test_invalid_extractor_rate_is_explicit(model_boundary, rate):
    directory, calls, settings = model_boundary
    settings['rate'] = rate
    result = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())
    assert result['models'][0]['status'] == 'error'
    assert not any(call[0] == 'model_load' for call in calls)


@pytest.mark.parametrize('problem_type', ['multi_label_classification', 'regression'])
def test_incompatible_classifier_activation_fails(model_boundary, problem_type):
    directory, calls, settings = model_boundary
    settings['problem_type'] = problem_type
    model = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())['models'][0]
    assert model['status'] == 'error'
    assert 'single-label' in model['error']
    assert not any(call[0] == 'inference' for call in calls)


def test_default_does_not_need_optional_ml_dependencies(monkeypatch):
    monkeypatch.setitem(sys.modules, 'torch', None)
    monkeypatch.setitem(sys.modules, 'transformers', None)
    assert SyntheticVoiceAnalyzer(16000).analyze(voiced())['speech_evidence']


def test_unavailable_ml_dependency_has_explicit_model_error(model_boundary, monkeypatch):
    directory, _, _ = model_boundary
    monkeypatch.setitem(sys.modules, 'torch', None)
    result = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())
    assert result['status'] == 'inconclusive'
    assert result['models'][0]['status'] == 'error'
    assert 'ModuleNotFoundError' in result['models'][0]['error']


def test_reversed_explicit_model_classes_not_assumed_real_first(model_boundary):
    directory, _, settings = model_boundary
    settings['labels'] = {0: 'spoof', 1: 'bona-fide'}
    settings['logits'] = [[2, -1]]
    model = SyntheticVoiceAnalyzer(16000, [directory]).analyze(voiced())['models'][0]
    assert model['predicted_label'] == 'spoof'
    assert model['prediction'] == 'synthetic'
