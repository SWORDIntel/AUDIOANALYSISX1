"""Offline, non-specific signal screening and opt-in local deepfake classifiers.

Heuristics do not establish AI generation, and classifier scores are uncalibrated.
No legacy pipeline, optional ML dependency, or network access is needed by default.
"""

from math import gcd
from numbers import Real
from pathlib import Path
import re

import numpy as np
from scipy import signal


_LIMITATIONS = [
    'Heuristic indicators are non-specific: sustained vowels, music, codecs and noise reduction can trigger them.',
    'Speech evidence is a conservative signal gate, not a speech recognizer; unvoiced or noisy speech may be missed.',
    'Neither absent indicators nor a bona-fide classifier label certifies a human speaker.',
    'Local classifier scores are uncalibrated and depend on the model and recording domain.',
]


def _label_semantics(mapping):
    """Only explicit binary anti-spoof semantics; never guess LABEL_0/1 ordering."""
    if not isinstance(mapping, dict) or len(mapping) != 2:
        raise ValueError('model must expose two explicit real/fake anti-spoof labels')
    real = {'real', 'human', 'bonafide', 'genuine', 'authentic'}
    synthetic = {'fake', 'spoof', 'synthetic', 'aigenerated', 'tts', 'voicecloning', 'vocoder'}
    labels, semantics = [], []
    for index in range(2):
        label = mapping.get(index, mapping.get(str(index)))
        if not isinstance(label, str):
            raise ValueError('model labels must cover class indices 0 and 1')
        normalized = re.sub(r'[\s_-]', '', label.casefold())
        semantic = 'bona_fide' if normalized in real else 'synthetic' if normalized in synthetic else None
        if semantic is None:
            raise ValueError(f'unsupported model label {label!r}; explicit real/fake semantics required')
        labels.append(label)
        semantics.append(semantic)
    if set(semantics) != {'bona_fide', 'synthetic'}:
        raise ValueError('model labels must include both bona-fide and synthetic classes')
    return labels, semantics


class SyntheticVoiceAnalyzer:
    """Screen 0.5–60 second mono or frames-by-channels PCM windows.

    Selects the strongest AC channel rather than averaging away antiphase stereo.
    Float PCM is expected in [-1, 1]; integer PCM is scaled by its dtype range.
    Sample rates must be integral, 1000–384000 Hz; below 8000 Hz reports
    insufficient bandwidth rather than upsampling into false speech evidence.
    Invalid configuration raises ValueError; invalid audio and model failures
    are explicit JSON-safe results.
    Optional model directories must be local and contain safetensors weights.
    Models are lazily loaded once, on CPU, only after speech-like evidence exists.
    """

    def __init__(self, sample_rate, model_paths=()):
        if (isinstance(sample_rate, bool) or not isinstance(sample_rate, Real)
                or not np.isfinite(sample_rate) or int(sample_rate) != sample_rate
                or not 1000 <= sample_rate <= 384000):
            raise ValueError('sample_rate must be an integer from 1000 to 384000 Hz')
        self.sample_rate = int(sample_rate)
        self.model_paths = tuple(str(Path(path).expanduser().resolve()) for path in model_paths)
        self._model_cache = {}

    def analyze(self, audio):
        result = {
            'status': 'insufficient_signal', 'reason': None, 'selected_channel': None,
            'duration_seconds': 0.0, 'speech_evidence': False,
            'measurements': {}, 'indicators': [], 'models': [],
            'limitations': list(_LIMITATIONS), 'errors': [],
        }
        if not self.model_paths:
            result['limitations'].append('No pretrained classifier configured; only non-specific signal heuristics were requested.')
        try:
            mono, channel, duration, rms, rescaled = self._prepare(audio)
        except (TypeError, ValueError, OverflowError) as exc:
            result['reason'] = 'invalid_audio'
            result['errors'].append(str(exc))
            result['models'] = self._skip_models()
            return result
        result.update(selected_channel=channel, duration_seconds=duration)
        if rescaled:
            result['limitations'].append('Out-of-range float amplitude was peak-normalized; absolute level is unavailable.')
        if self.sample_rate < 8000:
            result['reason'] = 'insufficient_bandwidth'
        elif duration < 0.5:
            result['reason'] = 'window_too_short'
        elif rms < 1e-5:
            result['reason'] = 'silence_or_dc'
        else:
            self._screen(mono, result)
        if result['speech_evidence']:
            result['models'] = [self._classify(path, mono) for path in self.model_paths]
        else:
            result['models'] = self._skip_models()
        return result

    def _skip_models(self):
        return [{'path': path, 'status': 'skipped_insufficient_signal'} for path in self.model_paths]

    def _prepare(self, audio):
        array = np.asarray(audio)
        if array.dtype.kind not in 'fiu' or array.ndim not in (1, 2):
            raise ValueError('audio must be real numeric mono or frames-by-channels PCM')
        if array.ndim == 2 and not 1 <= array.shape[1] <= 32:
            raise ValueError('audio must have 1 to 32 channels')
        if not 0 < len(array) <= 60 * self.sample_rate:
            raise ValueError('audio must contain samples and be at most 60 seconds long')
        if not np.all(np.isfinite(array)):
            raise ValueError('audio contains non-finite samples')
        dtype = array.dtype
        array = array.astype(np.float64)
        if dtype.kind in 'iu':
            info = np.iinfo(dtype)
            if dtype.kind == 'u':
                midpoint = (float(info.max) + 1) / 2
                array = (array - midpoint) / midpoint
            else:
                array /= max(abs(float(info.min)), float(info.max))
        peak = float(np.max(np.abs(array)))
        rescaled = peak > 1
        # Scale before centering/squaring to avoid overflow on finite extreme PCM.
        array /= max(1, peak)
        if array.ndim == 1:
            array = array[:, None]
        array -= np.mean(array, axis=0)
        energies = np.mean(array * array, axis=0)
        channel = int(np.argmax(energies))
        mono = array[:, channel]
        return mono, channel, len(array) / self.sample_rate, float(np.sqrt(energies[channel])), rescaled

    def _screen(self, mono, result):
        rate, size, hop = 8000, 320, 160
        divisor = gcd(self.sample_rate, rate)
        mono = signal.resample_poly(mono, rate // divisor, self.sample_rate // divisor)
        filtered = signal.sosfilt(signal.butter(4, 90, btype='highpass', fs=rate, output='sos'), mono)
        frames = np.lib.stride_tricks.sliding_window_view(filtered, size)[::hop].copy()
        frames -= frames.mean(axis=1, keepdims=True)
        energy = np.mean(frames * frames, axis=1)
        active = energy > max(1e-10, float(energy.max()) * 0.0025)
        windowed = frames * np.hanning(size)
        power = np.abs(np.fft.rfft(windowed, n=512, axis=1)) ** 2
        frequencies = np.fft.rfftfreq(512, 1 / rate)
        band = (frequencies >= 90) & (frequencies <= 3800)
        speech_band = (frequencies >= 300) & (frequencies <= 3400)
        spectrum = power[:, band] + 1e-30
        total = spectrum.sum(axis=1)
        speech_fraction = power[:, speech_band].sum(axis=1) / total
        upper_fraction = power[:, (frequencies >= 700) & (frequencies <= 3400)].sum(axis=1) / total
        flatness = np.exp(np.mean(np.log(spectrum), axis=1)) / np.mean(spectrum, axis=1)
        effective_bins = total ** 2 / np.sum(spectrum ** 2, axis=1)
        # A single sinusoid occupies several Hann-window bins; exclude it explicitly.
        concentration = np.sort(spectrum, axis=1)[:, -3:].sum(axis=1) / total
        fft = np.fft.rfft(frames, n=1024, axis=1)
        correlation = np.fft.irfft(fft * fft.conj(), n=1024, axis=1)[:, :134]
        lag = np.argmax(correlation[:, 20:134], axis=1) + 20
        periodicity = correlation[np.arange(len(frames)), lag] / np.maximum(correlation[:, 0], 1e-30)
        voiced = (active & (periodicity > 0.45) & (speech_fraction > 0.20)
                  & (upper_fraction > 0.03) & (effective_bins > 5) & (flatness < 0.35) & (concentration < 0.80))
        count = int(voiced.sum())
        result['measurements'] = {
            'analysis_sample_rate': rate, 'frame_seconds': size / rate,
            'frame_hop_seconds': hop / rate, 'frames': len(frames),
            'active_frames': int(active.sum()), 'speech_like_frames': count,
            'speech_like_fraction': float(np.mean(voiced)),
        }
        if count < 15 or count / max(1, int(active.sum())) < 0.1:
            result['reason'] = 'insufficient_speech_like_structure'
            return
        result.update(status='inconclusive', reason='screening_only', speech_evidence=True)
        pitch = rate / lag[voiced]
        pitch_cv = float(np.std(pitch) / np.mean(pitch))
        normalized = spectrum / np.linalg.norm(spectrum, axis=1, keepdims=True)
        adjacent = voiced[:-1] & voiced[1:]
        similarity = np.sum(normalized[:-1] * normalized[1:], axis=1)
        stationary = float(np.mean(similarity[adjacent] > 0.995)) if adjacent.any() else None
        rms = np.sqrt(energy[voiced])
        level_cv = float(np.std(rms) / np.mean(rms))
        result['measurements'].update(
            voiced_pitch_cv=pitch_cv, median_periodicity=float(np.median(periodicity[voiced])),
            stationary_spectrum_fraction=stationary, voiced_level_cv=level_cv,
        )
        if stationary is not None and stationary > 0.8 and pitch_cv < 0.015:
            result['indicators'].append({
                'name': 'stationary_voiced_structure', 'kind': 'heuristic_non_specific',
                'detail': 'Highly similar adjacent voiced spectra and nearly constant estimated pitch; also possible for sustained vowels or music.',
            })
        # Compare non-overlapping waveforms one second apart, not overlapping frames.
        offset = rate // hop
        pairs = voiced[:-offset] & voiced[offset:]
        if pairs.any():
            left, right = frames[:-offset][pairs], frames[offset:][pairs]
            similarity = np.abs(np.sum(left * right, axis=1)) / np.maximum(
                np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1), 1e-30)
            repeated = float(np.mean(similarity > 0.9995))
            result['measurements']['one_second_waveform_repeat_fraction'] = repeated
            if repeated > 0.7:
                result['indicators'].append({
                    'name': 'repeated_voiced_waveform', 'kind': 'heuristic_non_specific',
                    'detail': 'Near-identical voiced waveform shapes recur one second apart; looping or periodic non-speech sources can also cause this.',
                })

    def _load_model(self, path):
        if path in self._model_cache:
            return self._model_cache[path]
        try:
            directory = Path(path)
            if not directory.is_dir():
                raise ValueError('model path must be an existing local directory (not a model hub ID)')
            if not ((directory / 'model.safetensors').is_file()
                    or (directory / 'model.safetensors.index.json').is_file()):
                raise ValueError('local model requires model.safetensors or its shard index; pickle weights are not supported')
            import torch
            from transformers import AutoFeatureExtractor, AutoModelForAudioClassification

            extractor = AutoFeatureExtractor.from_pretrained(
                path, local_files_only=True, trust_remote_code=False)
            rate = extractor.sampling_rate
            if (isinstance(rate, bool) or not np.isfinite(rate) or int(rate) != rate
                    or not 8000 <= rate <= 192000):
                raise ValueError('extractor must declare an integral sampling_rate from 8000 to 192000 Hz')
            model = AutoModelForAudioClassification.from_pretrained(
                path, local_files_only=True, trust_remote_code=False, use_safetensors=True)
            labels, semantics = _label_semantics(model.config.id2label)
            if getattr(model.config, 'problem_type', None) not in (None, 'single_label_classification'):
                raise ValueError('model must be a single-label binary anti-spoof classifier, not multilabel or regression')
            model.to('cpu')
            model.eval()
            loaded = (torch, extractor, model, int(rate), labels, semantics)
        except Exception as exc:
            loaded = {'error': f'{type(exc).__name__}: {exc}'}
        self._model_cache[path] = loaded
        return loaded

    def _classify(self, path, mono):
        result = {
            'path': path, 'status': 'error', 'score_interpretation': 'uncalibrated_softmax',
            'provenance': {'local_only': True, 'remote_code': False, 'weights': 'safetensors', 'device': 'cpu'},
        }
        loaded = self._load_model(path)
        if isinstance(loaded, dict):
            result.update(loaded)
            return result
        torch, extractor, model, rate, labels, semantics = loaded
        try:
            # Preserve input bandwidth: the 8 kHz heuristic copy is not model input.
            divisor = gcd(self.sample_rate, rate)
            audio = signal.resample_poly(mono, rate // divisor, self.sample_rate // divisor).astype(np.float32)
            inputs = extractor(audio, sampling_rate=rate, return_tensors='pt', padding=True)
            inputs = {name: tensor.to('cpu') for name, tensor in inputs.items()}
            with torch.no_grad():
                logits = model(**inputs).logits.detach().cpu().numpy()
            logits = np.asarray(logits, dtype=np.float64)
            if logits.shape != (1, 2) or not np.all(np.isfinite(logits)):
                raise ValueError('expected finite logits of shape (1, 2) from a binary audio classifier')
            scores = np.exp(logits[0] - np.max(logits[0]))
            scores /= scores.sum()
            winner = int(np.argmax(scores))
            result.update(
                status='ok', sampling_rate=rate, analyzed_seconds=len(audio) / rate,
                model_type=str(getattr(model.config, 'model_type', 'unknown')),
                prediction=semantics[winner], predicted_label=labels[winner],
                scores=[{'label': label, 'semantic': semantic, 'score': float(score)}
                        for label, semantic, score in zip(labels, semantics, scores)],
            )
        except Exception as exc:
            result['error'] = f'{type(exc).__name__}: {exc}'
        return result
