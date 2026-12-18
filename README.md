# AUDIOANALYSISX1: Voice Modification and Audio Analysis

**Status: incomplete, experimental prototype. Not production-ready.**

AUDIOANALYSISX1 contains real Python implementations for live voice effects and
file-based audio analysis: a microphone-to-output DSP voice changer, Gradio
controls, a five-stage analysis pipeline and an analysis API. Substantial work
remains to make these reliable and to finish the advanced integrations. The
presence of code or a successful launch does not establish validated results.

The implementation is not equally complete across all subsystems. The standalone
DSP voice changer is separate from the experimental FVOAS kernel controller and
OpenVINO integration. Neural conversion quality, operational anonymity, forensic
accuracy and federal compliance have not been established by the included tests.

[Implementation status](#implementation-status) · [Installation](#installation) ·
[Voice changer](#voice-changer) · [Audio analysis](#audio-analysis) ·
[Live calls](#live-incoming-calls) ·
[Documentation](#documentation)

## Implementation status

| Area | What is built | Limits and dependencies |
| --- | --- | --- |
| Standalone voice changer | sounddevice capture/output; pitch, formant-style spectral warping, time stretch, gate, compression, echo and reverb; CLI and Gradio controls | Conventional DSP, not trained neural conversion. Quality and sustained end-to-end latency need validation on the intended hardware. |
| Male-to-female effects | Male-to-female and subtle presets feed the actual audio processor | Pitch/timbre transformation, not a guarantee of a natural female voice or identity concealment. |
| Forensic analysis | Pitch extraction, Praat formants, artifact heuristics, pretrained AI classifier, plots and JSON/Markdown reports | Investigative signals, not proof of manipulation or biological sex. Confidence scores are not calibrated accuracy rates. |
| Analysis API | FastAPI jobs, uploads, batch handling, result retrieval, webhooks and WebSocket chunk ingestion | WebSocket chunks are assembled and then analyzed. This is not a live voice-conversion endpoint. |
| Live call analysis | Linux per-stream Telegram/64Gram attachment or explicit sink-monitor capture, rolling ENF peaks, grid-reference comparison and additional synthetic-voice screening | App tags do not prove call membership; sink-monitor mode needs manual isolation. Heuristics are non-specific; local model weights are optional and not bundled. ENF cannot establish recording authenticity, time or location. |
| FVOAS controller | Driver bindings, preset/state management, telemetry interfaces and adaptive parameter calculations | Requires external DSMIL driver/services for system integration. Without the driver it uses simulation, not the standalone DSP audio stream. |
| OpenVINO | Model-loading/inference wrappers and device configuration | Supply a compatible trained conversion model. The controller ML hook only reads statistics; no-model fallbacks return unchanged audio. Female target conditioning is not implemented. |
| Integrity and crypto | Report hashes; optional external DSSSL crypto integration | Unkeyed hashes are not authenticated signatures or a trusted chain of custody. DSSSL services are not bundled here. |
| Deployment | Python launchers, Dockerfile and Compose configuration | Provided assets, not a certification of production readiness. Dependencies, devices, models and container behavior require environment-specific validation. |

Source entry points: [processor](audioanalysisx1/voicemod/processor.py),
[effects](audioanalysisx1/voicemod/effects.py),
[audio I/O](audioanalysisx1/voicemod/realtime.py),
[analysis pipeline](audioanalysisx1/pipeline.py),
[FVOAS controller](audioanalysisx1/fvoas/controller.py) and
[OpenVINO integration](audioanalysisx1/fvoas/openvino_ml.py).

## Installation

Python 3.10 or later is declared by the package. Work from a source checkout:

```bash
git clone https://github.com/SWORDIntel/AUDIOANALYSISX1.git
cd AUDIOANALYSISX1
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Requirements include audio/UI and AI/server dependencies, not just the voice
changer. Real-time I/O needs a working PortAudio backend and input/output
devices. Platform packages such as PortAudio, libsndfile or FFmpeg may be needed;
see [getting started](docs/getting-started.md).

The analysis detector eagerly loads
`mo-thecreator/Deepfake-audio-detection` from Hugging Face. An initial download
or existing local model cache is required; model-load failure can block analysis
startup. Standalone DSP effects do not require trained conversion weights.
Optional FVOAS services and voice-conversion models are not installed here.

## Voice changer

### Male-to-female: the implemented path

```bash
python run_voice_modifier.py --list-devices
python run_voice_modifier.py --list-presets
python run_voice_modifier.py --preset male_to_female
# Optional device selection:
python run_voice_modifier.py --preset male_to_female --input-device 1 --output-device 2
# Manual overrides:
python run_voice_modifier.py --preset male_to_female --pitch 5 --formant 1.12
```

The male-to-female preset applies **+6 semitones**, a **1.15 formant ratio**,
a **0.95 time-stretch rate**, noise gating and compression. The subtle variant
uses +3 semitones, 1.08 and 0.98 respectively. Names describe intended effects,
not validated perceptual outcomes.

The path is `run_voice_modifier.py → AudioProcessor → effects → sounddevice`.
Pitch shifting uses librosa. The formant effect warps STFT magnitudes while
retaining phase; it is a simplified spectral transformation, not a trained
vocal-tract or speaker model.

### GUI

```bash
python run_voice_modifier_gui.py
```

Open `http://localhost:7861`. Select a preset and click **Load Preset Settings**
before Start. Selecting the dropdown alone does not synchronize the controls:
Start applies the preset, then overwrites it with the current slider values.
The initial sliders are neutral even though the dropdown names a preset.
Manual changes override the loaded values. Stop and restart to apply changes
to an already-running session. GUI compatibility and device selection still
need end-to-end validation with the installed Gradio version.

The page controls audio devices on the **Python host**, not the visiting
browser's microphone. For Discord, Zoom, OBS or another application, configure
a separate virtual audio device and route the modifier's output to that
application's input. No virtual microphone driver is bundled.

### Python API

```python
from audioanalysisx1.voicemod import AudioProcessor, VoiceModifier

processor = AudioProcessor()
processor.apply_preset_by_name("male_to_female")
modifier = VoiceModifier()
modifier.add_effect(processor)
try:
    modifier.start()
    input("Press Enter to stop.")
finally:
    modifier.stop()
```

### Known audio limitations

- Default: mono float32 audio, 48 kHz, 2048-sample blocks. The displayed
  **42.7 ms** is block duration, not measured microphone-to-speaker latency.
- Pitch/formant processing is block-local, without stateful streaming
  overlap/phase handling. Time stretching crops or pads each block to its input
  length. Discontinuities and speech-quality loss need testing.
- Effect/processor exceptions can return original audio. Do not rely on this
  prototype for fail-closed privacy protection.
- “Anonymous” preset names do not establish resistance to re-identification.
  No voiceprint-protection percentage is demonstrated here.

## Audio analysis

```bash
python scripts/analyze suspicious_call.wav
python run_gui.py
```

The analysis GUI uses `http://localhost:7860`.

```python
from audioanalysisx1.pipeline import VoiceManipulationDetector

detector = VoiceManipulationDetector()
report = detector.analyze("sample.wav", output_dir="results/")
print(report["ALTERATION_DETECTED"])
print(report["CONFIDENCE"])
```

The pipeline performs:
1. F0/pitch extraction with librosa.
2. F1–F3 formant extraction with Praat.
3. Pitch/formant mismatch, spectral and phase/transient heuristics.
4. Pretrained AI audio classification.
5. Report and visualization generation with hash-based integrity metadata.

**Known AI input-rate bug:** the current AI stage labels input samples as
16 kHz without resampling from their actual rate, and truncates to 80,000
samples. That is five seconds only for 16 kHz input. Other rates are interpreted
incorrectly. A sample-rate fix is still separate from main. This is not a
whole-recording deepfake scan.
Fixed acoustic thresholds and combined confidence scores require independent
validation. A flagged recording is not conclusive evidence of alteration.
Hash verification checks consistency with recorded hashes, not authenticity
against a trusted signer.

### Live incoming calls

```bash
# Start/join a Telegram or 64Gram call first, then discover its playback:
python -m audioanalysisx1.cli.live --list-call-streams
python -m audioanalysisx1.cli.live --attach-app telegram
# If multiple streams exist, choose an index from the listing:
python -m audioanalysisx1.cli.live --attach-app 64gram --stream-index 123
# Existing explicit monitor mode (Signal label only; isolate by routing):
python -m audioanalysisx1.cli.live --list-sources
python -m audioanalysisx1.cli.live \
  --source 'YOUR_OUTPUT_SINK.monitor' --application signal
```

Telegram/64Gram attachment monitors one selected playback stream without changing
its output or microphone route; unrelated same-sink playback is excluded. App
tags are self-reported, and a stream may include notifications/media as well as
a call. This is not an account API, call-state detector or voice-only filter.
Stream disappearance/output changes fail closed; no automatic reattachment.

The Linux desktop monitor path measures 50/60 Hz fundamentals and 100/120 Hz
harmonics in rolling windows, and screens for additional synthetic-voice
indicators. Supply `--reference` plus region/source metadata for historical grid
correlation, and repeat `--ai-model /local/model` for local model-backed TTS or
voice-cloning classification. No audio is saved or models downloaded implicitly.

```bash
python -m audioanalysisx1.cli.live --list-grid-regions --country UK
python -m audioanalysisx1.cli.live --list-grid-regions --country US --us-state TX
python -m audioanalysisx1.cli.live --list-grid-regions --country Israel
```

The source catalogue covers UK grids, all 50 US states plus DC as candidate-grid
mappings, and Israel. Verified historical samples exist for GB and the continental
US interconnections; other catalogue entries explicitly disclose unverified
historical coverage. State selection is not state geolocation from ENF.

```bash
# Explicit delayed-current GB reference collection; no audio is opened.
python -m audioanalysisx1.cli.grid_feed --grid-region uk-gb \
  --feed elexon-gb-frequency --once
```

[Current feed collection](docs/CURRENT_GRID_FEEDS.md) has a verified GB preset;
US/Israel/NI current-feed gaps remain explicit, with an operator-provided HTTPS
JSON option. The [state fingerprint audit](docs/US_STATE_ENF_FINGERPRINTS.md)
records 9 measured-site research candidates, 42 jurisdictional evidence gaps,
and **no validated state-specific fingerprints**. No state classifier is claimed.
Large local campaigns also support [offline date/quality indexing and bounded,
quality-preserving window extraction](docs/GRID_ARCHIVE_INDEX.md).
See [live capture, routing, references and limits](docs/LIVE_CALL_ANALYSIS.md).

### Analysis API and deployment

```bash
python run_api_server.py
# Optional configuration:
python run_api_server.py --port 9000 --workers 4 --max-workers 8
```

API documentation: `http://localhost:8000/docs` and
`http://localhost:8000/redoc`.

```python
from audioanalysisx1.api import AudioAnalysisClient

client = AudioAnalysisClient("http://localhost:8000")
job = client.analyze_file("audio.wav", asset_id="test_001")
result = client.wait_for_result(job["job_id"])
print(result["ALTERATION_DETECTED"])
```

See [API features](docs/API_FEATURES.md) and the [API guide](docs/API_GUIDE.md).
The provided container configuration can be built with:

```bash
docker build -t fvoas:latest .
docker compose up
```

These assets target the API workflow. Container startup does not verify host
microphone routing, an external driver or model inference. See
[deployment notes](docs/deployment.md); validate before exposing a service.

## Experimental FVOAS integration

FVOAS has separate TUI, web and Electron entry points:

```bash
python run_fvoas_tui.py list-presets
python run_fvoas_tui.py interactive
python run_fvoas_tui.py start --preset dynamic_neutral --dashboard
python run_fvoas_web.py
python run_fvoas_electron.py
```

`FVOASController` configures external `/dev/dsmil_audio_fvoas`. Without that
driver it uses simulated state and empty telemetry. A running dashboard or
successful preset selection in simulation does **not** mean microphone audio
is being transformed. Use the standalone voice changer for local DSP.

Dynamic profiles calculate target parameters; adaptive audio processing depends
on the external integration. OpenVINO has model loading/inference code, but
supplying a model alone does not connect it to the controller's audio path.
ML fallback copies input audio, and `target_profile` does not currently
condition inference. Completing neural conversion requires model-specific
preprocessing, target conditioning, stream integration and validation.

## Compliance and security status

This repository does **not** establish CNSA, NIST, FIPS or other federal
compliance, certification, a mandated pitch-shift threshold, or a guaranteed
level of anonymity. Names and classification labels in code are integration
metadata, not authorization or certification.

`verify_compliance()` reports internal checks such as crypto availability,
preset ranges and whether the controller is running. Those booleans are not
independent security assessments and can describe a simulated controller.
Optional crypto operations require a compatible external DSSSL installation.

The [federal integration notes](docs/FEDERAL_COMPLIANCE.md) and older guides
contain design goals and claims that have not all been validated. Read them
with the implementation status above, not as production acceptance criteria.

## Tests and validation

The GUI preset and AI sample-rate fixes, with focused regression tests, are
being developed separately and are **not part of main**. No GitHub CI test
workflows are configured. Test commands below are for optional local use; they
do not establish validation of this prototype.

The existing synthetic detection demonstration requires analysis dependencies
and the classifier model:

```bash
python -m tests.test_pipeline
```

It generates synthetic signals and analyzes pitch/time modifications. It is not
a representative real-speech benchmark or male-to-female listening test.
Remaining validation includes conversion intelligibility/naturalness,
re-identification resistance, real speech across sample rates, sustained
latency/underruns, and hardware/UI end-to-end checks.

## Roadmap

- Correct GUI preset synchronization and AI input sample-rate handling.
- Stateful streaming DSP and continuous time-stretch behavior.
- Explicit privacy-mode failure behavior instead of original-audio fallback.
- Trained voice-conversion models and connected neural audio processing.
- Independent detector evaluation and calibrated uncertainty.
- Authenticated report signatures where required.
- Deployment validation and independent security/compliance assessment.

## Documentation

- [Complete documentation index](docs/README.md)
- [Getting started](docs/getting-started.md)
- [Voice modification guide](docs/VOICE_MODIFICATION_GUIDE.md) and [features](docs/VOICE_MOD_FEATURES.md)
- [Usage](docs/usage.md) and [technical notes](docs/technical.md)
- [Live Telegram/64Gram attachment, Signal capture, ENF and synthetic-voice screening](docs/LIVE_CALL_ANALYSIS.md)
- [API reference](docs/api-reference.md), [API guide](docs/API_GUIDE.md) and [features](docs/API_FEATURES.md)
- [Deployment](docs/deployment.md), [AVX2 quick start](docs/AVX2_QUICKSTART.md) and [build guide](docs/AVX2_BUILD_GUIDE.md)
- [FVOAS overview](docs/FVOAS_OVERVIEW.md) and [dynamic integration](docs/DYNAMIC_ANONYMIZATION.md)
- [OpenVINO integration](docs/OPENVINO_ML_INTEGRATION.md)
- [Federal integration notes](docs/FEDERAL_COMPLIANCE.md)

Older guides may describe intended behavior beyond the connected implementation.
See the status and limitations above first.

## Responsible use

Use with consent for voice effects, research and authorized testing. Do not use
for impersonation without consent, fraud, harassment, unauthorized surveillance
or discrimination based on voice characteristics. Follow applicable rules and
platform policies. Do not rely on prototype output for safety-critical source
protection or conclusive forensic decisions.

## License

This project is licensed under the **SWORD Restricted Source Licence v1.1 (SRSL-1.1)**. Personal and non-commercial use is permitted under its terms; commercial exploitation requires a separate written agreement. See [LICENSE](LICENSE) and [licence scope notes](docs/SRSL_MIGRATION.md). Electron app packaging independently declares MIT; prior rights and independently licensed components are not overridden.

## Acknowledgments and support

Built with librosa, Praat-Parselmouth, NumPy, SciPy, sounddevice, Gradio, Rich,
FastAPI and the referenced model/runtime libraries. See their respective
projects and licenses.

For issues or contributions, include the entry point, input/sample rate,
platform, dependency versions, expected behavior and observed result.

