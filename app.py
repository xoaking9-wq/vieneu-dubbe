from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

import gradio as gr
from srt_parser import parse_srt
from srt_writer import format_srt


DEFAULT_MODEL = "pnnbao-ump/VieNeu-TTS-0.3B-lora-ngoc-huyen"
BASE_MODEL = "pnnbao-ump/VieNeu-TTS-v3-Turbo"
OUTPUT_DIR = Path(__file__).parent / "outputs"


def _require_media_tools() -> tuple[str, str]:
    if getattr(sys, "frozen", False):
        executable_dir = Path(sys.executable).parent
        bundled_ffmpeg = executable_dir / "ffmpeg.exe"
        bundled_ffprobe = executable_dir / "ffprobe.exe"
        ffmpeg = str(bundled_ffmpeg) if bundled_ffmpeg.is_file() else shutil.which("ffmpeg")
        ffprobe = str(bundled_ffprobe) if bundled_ffprobe.is_file() else shutil.which("ffprobe")
    else:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("Cần cài FFmpeg và FFprobe, rồi thêm chúng vào PATH.")
    return ffmpeg, ffprobe


def _probe_video(path: str, ffprobe: str) -> tuple[float, bool]:
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    info = json.loads(result.stdout)
    duration = float(info["format"]["duration"])
    has_audio = any(stream.get("codec_type") == "audio" for stream in info["streams"])
    if duration <= 0:
        raise RuntimeError("Không xác định được thời lượng video.")
    return duration, has_audio


def load_model(model_repo: str) -> tuple[Any, str]:
    repo = model_repo.strip()
    if not repo:
        raise gr.Error("Nhập LoRA model repository trên Hugging Face.")
    if "lora" not in repo.lower():
        raise gr.Error("Model Ngọc Huyền cần một repository LoRA tương thích với VieNeu-TTS-0.3B.")
    try:
        import torch
        from vieneu import Vieneu

        device = "cuda" if torch.cuda.is_available() else "cpu"
        tts = Vieneu(
            mode="standard",
            backbone_repo=BASE_MODEL,
            backbone_device=device,
            codec_device="cpu",
        )
        tts.load_lora_adapter(repo)
    except Exception as exc:
        raise gr.Error(
            "Không tải được LoRA Ngọc Huyền. Hãy kiểm tra model ID/quyền truy cập, "
            f"kết nối Internet và base model {BASE_MODEL}. Chi tiết: {exc}"
        ) from exc
    return tts, f"Đã nạp LoRA: {repo} trên base model {BASE_MODEL} ({device})."


@lru_cache(maxsize=1)
def _load_asr_model(model_size: str) -> tuple[Any, str]:
    import ctranslate2
    from faster_whisper import WhisperModel

    device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    return WhisperModel(model_size, device=device, compute_type="auto"), device


def transcribe_to_srt(
    video_path: str | None,
    model_size: str,
    language: str | None,
    progress: gr.Progress = gr.Progress(),
) -> tuple[str, str]:
    if not video_path:
        raise gr.Error("Hãy chọn video trước.")
    if model_size not in {"small", "medium", "large-v3-turbo"}:
        raise gr.Error("Kích thước model nhận dạng không hợp lệ.")

    ffmpeg, _ = _require_media_tools()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    audio_path = OUTPUT_DIR / f"asr-{uuid4().hex}.wav"
    srt_path = OUTPUT_DIR / f"subtitles-{uuid4().hex}.srt"
    try:
        extraction = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                video_path,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
        )
        if extraction.returncode:
            details = extraction.stderr.strip().splitlines()
            message = details[-1] if details else "Không trích được âm thanh."
            raise gr.Error(f"Không đọc được âm thanh video: {message}")

        progress(0, desc="Đang nạp model nhận dạng tiếng nói")
        model, device = _load_asr_model(model_size)
        segments, info = model.transcribe(
            str(audio_path),
            language=language or None,
            beam_size=5,
            vad_filter=True,
        )
        rows: list[tuple[float, float, str]] = []
        for segment in segments:
            rows.append((segment.start, segment.end, segment.text))
            progress(None, desc=f"Đã nhận dạng {len(rows)} đoạn")

        contents = format_srt(rows)
        if not contents:
            raise gr.Error("Không nhận diện được lời nói trong video.")
        srt_path.write_text(contents, encoding="utf-8")
        return str(srt_path), (
            f"Đã tạo {len(rows)} đoạn phụ đề "
            f"(ngôn ngữ: {info.language}, model: {model_size}, "
            f"thiết bị: {'NVIDIA CUDA' if device == 'cuda' else 'CPU'}). "
            "Bạn có thể sửa SRT rồi tạo video lồng tiếng."
        )
    except gr.Error:
        raise
    except Exception as exc:
        raise gr.Error(f"Lỗi nhận dạng tiếng nói: {exc}") from exc
    finally:
        audio_path.unlink(missing_ok=True)


def dub_video(
    video_path: str | None,
    srt_path: str | None,
    tts: Any,
    reference_audio: str | None,
    reference_text: str,
    original_volume: float,
    voice_volume: float,
    progress: gr.Progress = gr.Progress(),
) -> tuple[str | None, str]:
    if tts is None:
        raise gr.Error("Hãy nạp model trước.")
    if not video_path or not srt_path:
        raise gr.Error("Hãy chọn cả video và file SRT.")
    if not reference_audio:
        raise gr.Error("Hãy tải audio mẫu giọng Ngọc Huyền lên.")
    if not reference_text.strip():
        raise gr.Error("Nhập chính xác nội dung được nói trong audio mẫu.")

    ffmpeg, ffprobe = _require_media_tools()
    try:
        srt_contents = Path(srt_path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise gr.Error(f"Không đọc được file SRT: {exc}") from exc
    cues = parse_srt(srt_contents)
    if not cues:
        raise gr.Error("Không tìm thấy câu thoại hợp lệ trong file SRT.")

    import numpy as np
    import soundfile as sf

    try:
        duration, has_audio = _probe_video(video_path, ffprobe)
    except (subprocess.CalledProcessError, KeyError, ValueError, json.JSONDecodeError) as exc:
        details = getattr(exc, "stderr", None)
        message = details.strip().splitlines()[-1] if details and details.strip() else str(exc)
        raise gr.Error(f"Không đọc được video: {message}") from exc
    sample_rate = int(getattr(tts, "sample_rate", 48_000))
    track = np.zeros(int(np.ceil(duration * sample_rate)), dtype=np.float32)
    try:
        reference_codes = tts.encode_reference(reference_audio)
    except Exception as exc:
        raise gr.Error(f"Không xử lý được audio mẫu giọng: {exc}") from exc
    for index, cue in enumerate(cues, start=1):
        progress(index / len(cues), desc=f"Đang đọc câu {index}/{len(cues)}")
        if cue.start_ms / 1000 >= duration:
            continue
        try:
            speech = tts.infer(
                cue.text,
                ref_codes=reference_codes,
                ref_text=reference_text.strip(),
                show_progress=False,
                apply_watermark=False,
            )
        except Exception as exc:
            raise gr.Error(f"Lỗi tạo giọng ở câu {index}: {exc}") from exc

        speech = np.asarray(speech, dtype=np.float32).reshape(-1)
        start = int(cue.start_ms * sample_rate / 1000)
        count = min(len(speech), len(track) - start)
        if count > 0:
            track[start : start + count] += speech[:count]

    peak = float(np.max(np.abs(track))) if track.size else 0.0
    if peak > 1:
        track /= peak

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix="narration-", suffix=".wav", dir=OUTPUT_DIR, delete=False
    ) as wav_file:
        narration_path = Path(wav_file.name)
    output_path = OUTPUT_DIR / f"dubbed-{uuid4().hex}.mp4"
    sf.write(str(narration_path), track, sample_rate, subtype="PCM_16")

    narration_gain = max(0.0, float(voice_volume)) / 100
    original_gain = max(0.0, float(original_volume)) / 100
    filters = (
        f"[0:a]volume={original_gain}[original];"
        f"[1:a]volume={narration_gain}[voice];"
        "[original][voice]amix=inputs=2:duration=longest:dropout_transition=0,"
        "alimiter=limit=0.95[mix]"
        if has_audio
        else f"[1:a]volume={narration_gain},alimiter=limit=0.95[mix]"
    )
    command = [ffmpeg, "-y", "-i", video_path, "-i", str(narration_path)]
    command += ["-filter_complex", filters, "-map", "0:v:0", "-map", "[mix]"]
    command += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{duration:.3f}",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            details = result.stderr.strip().splitlines()
            raise RuntimeError(details[-1] if details else "FFmpeg không xuất được video.")
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError("FFmpeg kết thúc nhưng không tạo được file video.")
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise gr.Error(f"Lỗi ghép video: {exc}") from exc
    finally:
        narration_path.unlink(missing_ok=True)

    return str(output_path), f"Hoàn tất: {len(cues)} câu thoại. Âm thanh gốc được giữ ở mức {original_volume:.0f}%."


with gr.Blocks(title="VieNeu Dubber") as app:
    gr.Markdown(
        "# VieNeu Dubber\n"
        "Tạo SRT từ tiếng video, đọc phụ đề bằng VieNeu-TTS, ghép giọng và chỉnh âm lượng tiếng gốc."
    )
    model_state = gr.State(None)
    with gr.Row():
        model_repo = gr.Textbox(
            label="Ngọc Huyền LoRA (Hugging Face model)",
            value=os.getenv("VIENEU_MODEL_REPO", DEFAULT_MODEL),
            info=f"LoRA dùng chung base model {BASE_MODEL}.",
        )
        load_button = gr.Button("Nạp model", variant="primary")
    model_status = gr.Markdown("Model chưa được nạp.")
    load_button.click(load_model, inputs=model_repo, outputs=[model_state, model_status])

    with gr.Row():
        video_input = gr.File(label="Video", file_types=["video"], type="filepath")
        srt_input = gr.File(label="Phụ đề .srt", file_types=[".srt"], type="filepath")
    with gr.Accordion("Tạo phụ đề tự động từ tiếng video", open=True):
        with gr.Row():
            asr_model = gr.Dropdown(
                choices=[
                    ("Nhẹ, nhanh (small)", "small"),
                    ("Cân bằng (medium)", "medium"),
                    ("Chính xác hơn (large-v3-turbo)", "large-v3-turbo"),
                ],
                value="large-v3-turbo",
                label="Model nhận dạng",
            )
            asr_language = gr.Dropdown(
                choices=[
                    ("Tự nhận diện", ""),
                    ("Tiếng Việt", "vi"),
                    ("English", "en"),
                ],
                value="",
                label="Ngôn ngữ âm thanh",
            )
        transcribe_button = gr.Button("Nghe video và tạo SRT")
        transcribe_status = gr.Markdown()
        transcribe_button.click(
            transcribe_to_srt,
            inputs=[video_input, asr_model, asr_language],
            outputs=[srt_input, transcribe_status],
        )
    reference_audio = gr.Audio(
        label="Audio mẫu giọng Ngọc Huyền (nên dùng đoạn rõ tiếng)",
        type="filepath",
        format="wav",
    )
    reference_text = gr.Textbox(
        label="Nội dung chính xác trong audio mẫu",
        placeholder="Gõ đúng từng từ được nói trong audio mẫu",
    )
    original_volume = gr.Slider(0, 150, value=20, step=1, label="Âm lượng tiếng gốc (%)")
    voice_volume = gr.Slider(0, 200, value=100, step=1, label="Âm lượng giọng đọc (%)")
    render_button = gr.Button("Tạo video lồng tiếng", variant="primary")
    output_video = gr.Video(label="Video hoàn tất")
    status = gr.Markdown()
    render_button.click(
        dub_video,
        inputs=[
            video_input,
            srt_input,
            model_state,
            reference_audio,
            reference_text,
            original_volume,
            voice_volume,
        ],
        outputs=[output_video, status],
    )


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        ffmpeg, ffprobe = _require_media_tools()
        from faster_whisper import WhisperModel
        import ctranslate2

        if not callable(WhisperModel):
            raise RuntimeError("Faster-Whisper did not load correctly.")
        from peft import PeftModel
        from transformers import AutoModelForCausalLM
        from vieneu.standard import VieNeuTTS

        if not callable(PeftModel) or not callable(AutoModelForCausalLM) or not callable(VieNeuTTS):
            raise RuntimeError("VieNeu LoRA dependencies did not load correctly.")
        cuda_devices = ctranslate2.get_cuda_device_count()
        for tool in (ffmpeg, ffprobe):
            result = subprocess.run([tool, "-version"], capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"{Path(tool).name} failed to start: {result.stderr.strip()}")
        asr_device = (
            f"NVIDIA CUDA ({cuda_devices} device(s))"
            if cuda_devices
            else "CPU (CUDA unavailable)"
        )
        print(
            f"VieNeu Dubber runtime ready (CTranslate2 {ctranslate2.__version__}; "
            f"ASR device: {asr_device})."
        )
    else:
        app.launch(server_name="127.0.0.1", inbrowser=True)
