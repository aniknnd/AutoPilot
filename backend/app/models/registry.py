"""Verified model catalog (Phase 2).

Every entry pins exact download URLs, sha256 hashes and byte sizes,
fetched from the Hugging Face tree API (``lfs.oid``) / direct download
for non-LFS files and the Silero GitHub release file.  ``sha256 == ""``
means "no pinned hash known" (only the gated IndicF5 repo, whose blobs
are not visible without a token); the verifier then records the computed
hash in registry.json without failing the download.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelFile:
    name: str            # path relative to the model dest dir
    url: str
    sha256: str = ""     # "" = unpinned (gated repo, see module docstring)
    size: int = 0


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    kind: str            # stt | tts | vad
    dest: str            # dir relative to settings.models_dir
    files: tuple[ModelFile, ...]
    required: bool = True
    license: str = ""
    description: str = ""
    language: str = ""   # bn | en | multilingual | ""
    gated: bool = False  # needs HF_TOKEN with repo access

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "dest": self.dest,
            "required": self.required,
            "license": self.license,
            "description": self.description,
            "language": self.language,
            "gated": self.gated,
            "total_bytes": self.total_bytes,
            "files": [
                {"name": f.name, "url": f.url, "sha256": f.sha256, "size": f.size}
                for f in self.files
            ],
        }


def _hf(repo: str, path: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/main/{path}"


WHISPER_SMALL = ModelSpec(
    id="whisper-small",
    name="Whisper Small (faster-whisper, multilingual STT)",
    kind="stt",
    dest="stt/whisper",
    required=True,
    license="MIT",
    language="multilingual",
    description="Systran faster-whisper-small CT2 build; auto language detection.",
    files=(
        ModelFile("config.json", _hf("Systran/faster-whisper-small", "config.json"),
                  "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828", 2370),
        ModelFile("model.bin", _hf("Systran/faster-whisper-small", "model.bin"),
                  "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671", 483546902),
        ModelFile("tokenizer.json", _hf("Systran/faster-whisper-small", "tokenizer.json"),
                  "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab", 2203239),
        ModelFile("vocabulary.txt", _hf("Systran/faster-whisper-small", "vocabulary.txt"),
                  "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913", 459861),
    ),
)

BANGLA_ASR = ModelSpec(
    id="bangla-asr-ct2",
    name="Bangla ASR (Whisper Medium CT2 fine-tune)",
    kind="stt",
    dest="stt/bangla-asr",
    required=True,
    license="Apache-2.0",
    language="bn",
    description="OmiKhan/bangla-asr-whisper-medium-ct2 — dedicated Bengali STT.",
    files=(
        ModelFile("config.json", _hf("OmiKhan/bangla-asr-whisper-medium-ct2", "config.json"),
                  "66405922f47151019e6444d77c63baf22f51c6f87f8ade31f6bd265676d7c4fc", 8115),
        ModelFile("model.bin", _hf("OmiKhan/bangla-asr-whisper-medium-ct2", "model.bin"),
                  "bf08ab5414b6eba6e306a8df75c00cc3eb6b3f4fe6cd1b1f56e3f646ff7bba42", 1527906453),
        ModelFile("tokenizer.json", _hf("OmiKhan/bangla-asr-whisper-medium-ct2", "tokenizer.json"),
                  "f02df3d916779576f7bab77e5cab63a697da50d19ae61767a681b9aca7b0b6d8", 2104154),
        ModelFile("vocabulary.json", _hf("OmiKhan/bangla-asr-whisper-medium-ct2", "vocabulary.json"),
                  "c69af9b09d38409b51f7388a6b7938f4397d2208587497a9032b71690bd570e7", 1651591),
        ModelFile("processor_config.json",
                  _hf("OmiKhan/bangla-asr-whisper-medium-ct2", "processor_config.json"),
                  "8c648fa85aafc59a07435ed751322499bd4238b819ca9200ddd2b5ba4df50e68", 409),
    ),
)

PIPER_BN = ModelSpec(
    id="piper-bn-google-medium",
    name="Piper Bangla voice (bn_BD/google/medium)",
    kind="tts",
    dest="tts/bangla",
    required=True,
    license="MIT",
    language="bn",
    description="rhasspy/piper-voices bn_BD-google-medium ONNX voice.",
    files=(
        ModelFile("bn_BD-google-medium.onnx",
                  _hf("rhasspy/piper-voices", "bn/bn_BD/google/medium/bn_BD-google-medium.onnx"),
                  "825dd8c2315957e0287a14b9744eca1852a688bc369ae33cf8d005b28d9e4ab1", 76782515),
        ModelFile("bn_BD-google-medium.onnx.json",
                  _hf("rhasspy/piper-voices", "bn/bn_BD/google/medium/bn_BD-google-medium.onnx.json"),
                  "d33f871f293f8351498884ee61b23eba39daf92e760e997d7532d819258788fb", 6556),
    ),
)

PIPER_EN = ModelSpec(
    id="piper-en-lessac-medium",
    name="Piper English voice (en_US/lessac/medium)",
    kind="tts",
    dest="tts/english",
    required=True,
    license="MIT",
    language="en",
    description="rhasspy/piper-voices en_US-lessac-medium ONNX voice.",
    files=(
        ModelFile("en_US-lessac-medium.onnx",
                  _hf("rhasspy/piper-voices", "en/en_US/lessac/medium/en_US-lessac-medium.onnx"),
                  "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f", 63201294),
        ModelFile("en_US-lessac-medium.onnx.json",
                  _hf("rhasspy/piper-voices", "en/en_US/lessac/medium/en_US-lessac-medium.onnx.json"),
                  "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0", 4885),
    ),
)

SILERO_VAD = ModelSpec(
    id="silero-vad",
    name="Silero VAD (ONNX)",
    kind="vad",
    dest="vad",
    required=True,
    license="MIT",
    language="",
    description="snakers4/silero-vad silero_vad.onnx — speech activity detection.",
    files=(
        ModelFile("silero_vad.onnx",
                  "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx",
                  "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31", 2204103),
    ),
)

INDICF5 = ModelSpec(
    id="indicf5",
    name="IndicF5 (optional, gated — Bengali/Indic TTS)",
    kind="tts",
    dest="tts/indicf5",
    required=False,
    license="MIT",
    language="bn",
    gated=True,
    description=("ai4bharat/IndicF5 — GATED on Hugging Face: needs HF_TOKEN with "
                 "approved access. Adapter additionally needs torch/transformers."),
    files=(
        ModelFile("config.json", _hf("ai4bharat/IndicF5", "config.json"), "", 350),
        ModelFile("model.py", _hf("ai4bharat/IndicF5", "model.py"), "", 5774),
        ModelFile("model.safetensors", _hf("ai4bharat/IndicF5", "model.safetensors"), "", 1402789408),
        ModelFile("checkpoints/vocab.txt", _hf("ai4bharat/IndicF5", "checkpoints/vocab.txt"), "", 11283),
    ),
)

QWEN3_TTS = ModelSpec(
    id="qwen3-tts-0.6b",
    name="Qwen3-TTS 0.6B CustomVoice (optional, English only)",
    kind="tts",
    dest="tts/qwen3",
    required=False,
    license="Apache-2.0",
    language="en",
    description=("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice. English only — no official "
                 "Bengali support. Adapter needs optional torch/qwen-tts deps."),
    files=(
        ModelFile("config.json", _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "config.json"),
                  "81aca2b6fac304944d8acf345272d8a9a727d5fc2e2e66b222ab4729340c7455", 4908),
        ModelFile("generation_config.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "generation_config.json"),
                  "f1b90b4513f3b34c62851049e2492d7b4c5940daf1276f89c82b8ef04127f3aa", 245),
        ModelFile("merges.txt", _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "merges.txt"),
                  "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3", 1671839),
        ModelFile("model.safetensors", _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "model.safetensors"),
                  "bc3c7e785eb961179c25450d1acff03f839e0002f2f3a5aeb67b5735c0fa2adb", 1811626576),
        ModelFile("preprocessor_config.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "preprocessor_config.json"),
                  "effdde1022ea9d76928bf7a9cd53139138f5ba2e466e837f08f6105ab1af1c119", 127),
        ModelFile("speech_tokenizer/config.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "speech_tokenizer/config.json"),
                  "ee65bb901c876664ab8707c487157aa1a6ee57c65969b28fb5ec9dc211e68167", 2336),
        ModelFile("speech_tokenizer/configuration.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "speech_tokenizer/configuration.json"),
                  "6bc26d64eb5024b4d1dab5a52371958b429256d6c9d59787f1f5294a54e0cebd", 76),
        ModelFile("speech_tokenizer/model.safetensors",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "speech_tokenizer/model.safetensors"),
                  "836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258", 682293092),
        ModelFile("speech_tokenizer/preprocessor_config.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "speech_tokenizer/preprocessor_config.json"),
                  "fcb3805e597e786d4067706e602f6688524640f8d3396790e2e09b5942fcbdfb", 234),
        ModelFile("tokenizer_config.json",
                  _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "tokenizer_config.json"),
                  "dc3c31c3bdaedd5016382bb3cbe07323026775ad51f5a4fb564505992ae4a670", 7344),
        ModelFile("vocab.json", _hf("Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice", "vocab.json"),
                  "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910", 2776833),
    ),
)

CATALOG: dict[str, ModelSpec] = {
    s.id: s for s in (WHISPER_SMALL, BANGLA_ASR, PIPER_BN, PIPER_EN, SILERO_VAD, INDICF5, QWEN3_TTS)
}


def get_spec(model_id: str) -> ModelSpec:
    try:
        return CATALOG[model_id]
    except KeyError:
        raise KeyError(
            f"unknown model id {model_id!r}; known ids: {sorted(CATALOG)}") from None
