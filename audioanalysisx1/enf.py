"""Narrow-band electrical-network-frequency (ENF) peak measurements.

These measurements are not grid identity or attribution confidence. Speech can
produce false peaks, and codecs, noise suppression and high-pass filters can
remove hum entirely. SNR is a local spectral peak/noise-floor ratio, not proof
that a peak came from mains electricity. A window measures its average frequency;
rapid intra-window drift broadens peaks and is not resolved as a time series.
"""

import math

import numpy as np
from scipy.fft import next_fast_len, rfft, rfftfreq


class ENFAnalyzer:
    """Measure 50/60 Hz fundamentals and 100/120 Hz second harmonics.

    Multichannel input uses the highest-energy channel, never a channel average
    (which can cancel opposite-phase hum). A quieter channel's hum may be missed.
    Float PCM need not be normalized. Every returned value is JSON-safe.
    """

    def __init__(self, sample_rate, search_hz=0.8, min_snr_db=12.0):
        self.sample_rate = float(sample_rate)
        self.search_hz = float(search_hz)
        self.min_snr_db = float(min_snr_db)
        if not math.isfinite(self.sample_rate) or not 256 <= self.sample_rate <= 384000:
            raise ValueError("sample_rate must be finite and between 256 and 384000 Hz")
        if not math.isfinite(self.search_hz) or not 0 < self.search_hz <= 2:
            raise ValueError("search_hz must be finite and in (0, 2]")
        if not math.isfinite(self.min_snr_db) or self.min_snr_db <= 0:
            raise ValueError("min_snr_db must be finite and positive")

    def analyze(self, audio):
        """Analyze >=4 seconds of finite mono or frames-by-channels float PCM."""
        data = np.asarray(audio)
        if data.ndim not in (1, 2) or data.dtype.kind != 'f':
            raise ValueError("audio must be mono or frames-by-channels float PCM")
        if data.ndim == 2 and not 1 <= data.shape[1] <= 32:
            raise ValueError("audio must have between 1 and 32 channels")
        # shortcut: 4M PCM values/120 seconds per window; use chunked windows for longer input.
        if data.size > 4_000_000 or len(data) / self.sample_rate > 120:
            raise ValueError("audio exceeds the 4M-value/120-second window limit")
        duration = len(data) / self.sample_rate
        if duration < 4:
            raise ValueError("at least 4 seconds of audio are required")
        if not np.isfinite(data).all():
            raise ValueError("audio must contain only finite samples")
        # Scale before centering/energy calculation to avoid overflow for finite PCM.
        scale = float(np.max(np.abs(data)))
        data = data.astype(np.float64) / scale if scale else data.astype(np.float64)
        data = data - np.mean(data, axis=0)
        channel = 0
        if data.ndim == 2:
            channel = int(np.argmax(np.mean(data * data, axis=0)))
            data = data[:, channel]
        size = next_fast_len(4 * len(data))
        power = np.abs(rfft(data * np.hanning(len(data)), n=size)) ** 2
        frequencies = rfftfreq(size, 1 / self.sample_rate)
        spacing = self.sample_rate / size
        # shortcut: ~78dB peak dynamic range at default SNR; model leakage for weaker hum.
        # A distant tone's Hann sidelobes can rise above a purely local floor.
        dynamic_floor = float(np.max(power)) * 1e-9
        bands = []
        for nominal in (50, 60, 100, 120):
            indices = np.flatnonzero(np.abs(frequencies - nominal) <= self.search_hz)
            band = {
                'nominal_hz': nominal,
                'frequency_hz': None,
                'grid_frequency_hz': None,
                'snr_db': None,
                'detected': False,
            }
            if not len(indices):
                bands.append(band)
                continue
            peak = int(indices[np.argmax(power[indices])])
            peak_power = float(power[peak])
            if peak_power > np.finfo(float).tiny:
                neighborhood = np.abs(frequencies - nominal) <= 5
                guard = np.abs(frequencies - frequencies[peak]) > max(1.0, 4 / duration)
                background = power[neighborhood & guard]
                # Do not let the candidate guard hide a louder out-of-band main lobe.
                strongest = float(np.max(power[neighborhood]))
                leakage = strongest * 1e-4 if strongest > peak_power * 1.01 else 0.0
                floor = max(float(np.median(background)), float(np.max(background)) * 1e-4,
                            leakage, dynamic_floor, np.finfo(float).tiny)
                snr = float(10 * (np.log10(peak_power) - np.log10(floor)))
                band['snr_db'] = snr
                local_peak = power[peak] > power[peak - 1] and power[peak] > power[peak + 1]
                if local_peak and snr >= self.min_snr_db:
                    left, center, right = np.log(np.maximum(power[peak - 1:peak + 2],
                                                          np.finfo(float).tiny))
                    denominator = left - 2 * center + right
                    shift = float(0.5 * (left - right) / denominator) if denominator else 0.0
                    estimate = float(frequencies[peak] + np.clip(shift, -0.5, 0.5) * spacing)
                    if abs(estimate - nominal) <= self.search_hz:
                        band['frequency_hz'] = estimate
                        band['grid_frequency_hz'] = estimate / (2 if nominal >= 100 else 1)
                        band['detected'] = True
            bands.append(band)
        return {'sample_rate': self.sample_rate, 'duration_seconds': duration,
                'selected_channel': channel, 'bands': bands}
