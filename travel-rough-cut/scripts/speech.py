"""可选的本地语音复核，拒绝远程模型 ID。"""
import os
from pathlib import Path
import subprocess
import numpy as np
from media import check, write, binary


def transcribe(job, model, language):
    meta = check(job)
    if not meta["audio"]:
        raise ValueError("原片无音轨")
    model = Path(model).resolve(strict=True)
    for name in ("model.bin", "tokenizer.json", "config.json"):
        if not (model / name).is_file():
            raise ValueError(f"本地模型缺少 {name}")
    os.environ["HF_HUB_OFFLINE"] = "1"
    from faster_whisper import WhisperModel
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    wh = WhisperModel(str(model), device="cpu", compute_type="int8", cpu_threads=4,
                      local_files_only=True)
    pcm = subprocess.check_output([binary("ffmpeg"), "-nostdin", "-v", "error", "-i",
                                   meta["path"], "-map", "0:a:0", "-ar", "16000",
                                   "-ac", "1", "-af", "aresample=async=1:first_pts=0",
                                   "-f", "f32le", "-"])
    wave = np.frombuffer(pcm, dtype="<f4")
    vad = VadOptions(min_silence_duration_ms=600, speech_pad_ms=350)
    spans = get_speech_timestamps(wave, vad)
    write(job / "voice.json", [[s["start"]/16000, s["end"]/16000] for s in spans])
    segments, info = wh.transcribe(wave, language=language, beam_size=3,
                                   vad_filter=True, vad_parameters=vad, word_timestamps=True,
                                   condition_on_previous_text=False)
    result = [{"start": round(s.start, 3), "end": round(s.end, 3),
               "text": s.text.strip(), "avg_logprob": round(s.avg_logprob, 3)}
              for s in segments]
    write(job / "speech.json", dict(model=model.name, language=info.language,
                                    segments=result))
    print(f"主音轨识别出 {len(result)} 段，文字与时间均可能有误")
