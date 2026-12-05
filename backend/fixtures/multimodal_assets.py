from __future__ import annotations

import math
import struct
import wave
from pathlib import Path
from typing import Dict

from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont

from config import FIXTURES_DIR

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _generate_aero_cargo_label(out_path: Path) -> None:
    w, h = 960, 540
    img = Image.new("RGB", (w, h), color=(248, 248, 246))
    draw = ImageDraw.Draw(img)

    # Outer industrial thermal label frame
    draw.rectangle([24, 24, w - 24, h - 24], outline=(20, 20, 19), width=4)
    draw.rectangle([24, 24, w - 24, 108], fill=(20, 20, 19))

    f_header = _load_font(FONT_MONO_BOLD, 30)
    f_sub = _load_font(FONT_MONO, 18)
    f_label = _load_font(FONT_REG, 18)
    f_val = _load_font(FONT_MONO_BOLD, 34)
    f_big = _load_font(FONT_MONO_BOLD, 42)

    draw.text((48, 42), "AERODISPATCH // CARGO TELEMETRY LABEL", fill=(255, 255, 255), font=f_header)
    draw.text((735, 50), "SYS-A · OPT-01", fill=(180, 180, 175), font=f_sub)

    # Mission & Priority header band
    draw.rectangle([48, 128, 600, 226], outline=(20, 20, 19), width=2, fill=(255, 255, 255))
    draw.text((66, 138), "MISSION DESIGNATOR", fill=(100, 100, 95), font=f_label)
    draw.text((66, 168), "MISSION ALPHA-7", fill=(20, 20, 19), font=f_big)

    draw.rectangle([620, 128, w - 48, 226], outline=(190, 18, 60), width=3, fill=(255, 241, 242))
    draw.text((640, 138), "PRIORITY LEVEL", fill=(190, 18, 60), font=f_label)
    draw.text((640, 172), "CRITICAL", fill=(190, 18, 60), font=f_val)

    # Weight & Battery row
    draw.rectangle([48, 246, 510, 368], outline=(20, 20, 19), width=2, fill=(255, 255, 255))
    draw.text((66, 258), "MEASURED CARGO WEIGHT (SCALE)", fill=(100, 100, 95), font=f_label)
    draw.text((66, 296), "CARGO WEIGHT: 44.0 LBS", fill=(20, 20, 19), font=f_val)

    draw.rectangle([530, 246, w - 48, 368], outline=(20, 20, 19), width=2, fill=(255, 255, 255))
    draw.text((550, 258), "ESTIMATED BATTERY REQUIREMENT", fill=(100, 100, 95), font=f_label)
    draw.text((550, 296), "BATTERY REQ: 35%", fill=(20, 20, 19), font=f_val)

    # Footer metadata & barcode stripes
    draw.line([48, 392, w - 48, 392], fill=(20, 20, 19), width=2)
    draw.text(
        (48, 408),
        "MANIFEST: MISSION ALPHA-7 | CARGO WEIGHT: 44.0 LBS | BATTERY REQ: 35% | PRIORITY: CRITICAL",
        fill=(20, 20, 19),
        font=_load_font(FONT_MONO_BOLD, 16),
    )

    # Crisp barcode motif at bottom
    x = 48
    pattern = [4, 2, 6, 2, 3, 5, 2, 4, 7, 2, 3, 2, 6, 3, 2, 5, 4, 2, 6, 3, 2, 4, 5, 2, 3, 6]
    while x < w - 280:
        for idx, bar_w in enumerate(pattern):
            if x >= w - 280:
                break
            if idx % 2 == 0:
                draw.rectangle([x, 444, x + bar_w * 2, 496], fill=(20, 20, 19))
            x += bar_w * 2 + 3

    draw.text((w - 255, 456), "CHANNEL: LABEL_SCAN", fill=(100, 100, 95), font=f_sub)
    img.save(out_path, format="PNG")


def _generate_grid_scada_meter(out_path: Path) -> None:
    w, h = 960, 540
    img = Image.new("RGB", (w, h), color=(244, 246, 248))
    draw = ImageDraw.Draw(img)

    # SCADA panel border
    draw.rectangle([24, 24, w - 24, h - 24], outline=(20, 20, 19), width=3, fill=(255, 255, 255))
    draw.rectangle([24, 24, w - 24, 104], fill=(20, 30, 48))

    f_header = _load_font(FONT_MONO_BOLD, 28)
    f_sub = _load_font(FONT_MONO, 18)
    f_label = _load_font(FONT_REG, 18)
    f_val = _load_font(FONT_MONO_BOLD, 36)
    f_big = _load_font(FONT_MONO_BOLD, 40)

    draw.text((48, 44), "SCADA TELEMETRY // MICRORRED ELECTRICA", fill=(255, 255, 255), font=f_header)
    draw.text((735, 50), "SYS-B · METER-04", fill=(170, 190, 220), font=f_sub)

    # Substation + Alert status
    draw.rectangle([48, 126, 610, 226], outline=(203, 213, 225), width=2, fill=(248, 250, 252))
    draw.text((68, 138), "NODO DE SUBESTACION", fill=(71, 85, 105), font=f_label)
    draw.text((68, 170), "SUBESTACION NORTE-4", fill=(15, 23, 42), font=f_big)

    draw.rectangle([630, 126, w - 48, 226], outline=(190, 18, 60), width=3, fill=(255, 241, 242))
    draw.text((650, 138), "ESTADO OPERATIVO", fill=(190, 18, 60), font=f_label)
    draw.text((650, 172), "ESTADO: ALERTA", fill=(190, 18, 60), font=f_val)

    # Demand peak in kW + Target Battery Bank
    draw.rectangle([48, 248, 520, 376], outline=(20, 20, 19), width=2, fill=(239, 246, 255))
    draw.text((68, 260), "LECTURA DEL MEDIDOR SCADA (kW)", fill=(30, 64, 175), font=f_label)
    draw.text((68, 300), "DEMANDA PICO: 4500 kW", fill=(15, 23, 42), font=f_val)

    draw.rectangle([540, 248, w - 48, 376], outline=(203, 213, 225), width=2, fill=(248, 250, 252))
    draw.text((560, 260), "BANCO ASIGNADO / CAPACIDAD", fill=(71, 85, 105), font=f_label)
    draw.text((560, 294), "BANCO B-02", fill=(15, 23, 42), font=f_val)
    draw.text((560, 340), "CAPACIDAD NOMINAL: 5.0 MW", fill=(4, 120, 87), font=f_sub)

    # Telemetry line summary
    draw.line([48, 404, w - 48, 404], fill=(203, 213, 225), width=2)
    draw.text(
        (48, 424),
        "SUBESTACION NORTE-4 | DEMANDA PICO: 4500 kW | BANCO B-02 | ESTADO: ALERTA",
        fill=(15, 23, 42),
        font=_load_font(FONT_MONO_BOLD, 17),
    )
    draw.text(
        (48, 462),
        "FRECUENCIA RED: 59.82 Hz   |   FACTOR POTENCIA: 0.94   |   CANAL: SCADA_OPTICAL",
        fill=(71, 85, 105),
        font=f_sub,
    )
    img.save(out_path, format="PNG")


def _write_fallback_wav(out_path: Path, duration_sec: float = 2.0) -> None:
    sample_rate = 16000
    n_samples = int(sample_rate * duration_sec)
    with wave.open(str(out_path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(12000 * math.sin(2 * math.pi * 440.0 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def _generate_spoken_mp3(out_path: Path, text: str, lang: str = "en") -> None:
    try:
        tts = gTTS(text=text, lang=lang, slow=False)
        tts.save(str(out_path))
    except Exception:
        # Clean WAV fallback if offline
        fallback = out_path.with_suffix(".wav")
        _write_fallback_wav(fallback)
        out_path.write_bytes(fallback.read_bytes())


def ensure_all_fixtures(force: bool = False) -> Dict[str, Path]:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "aero_cargo_label.png": FIXTURES_DIR / "aero_cargo_label.png",
        "aero_radio_dispatch.mp3": FIXTURES_DIR / "aero_radio_dispatch.mp3",
        "grid_scada_meter.png": FIXTURES_DIR / "grid_scada_meter.png",
        "grid_operator_voice.mp3": FIXTURES_DIR / "grid_operator_voice.mp3",
    }

    if force or not files["aero_cargo_label.png"].exists():
        _generate_aero_cargo_label(files["aero_cargo_label.png"])

    if force or not files["aero_radio_dispatch.mp3"].exists():
        _generate_spoken_mp3(
            files["aero_radio_dispatch.mp3"],
            (
                "Emergency radio dispatch for Mission Alpha 7. "
                "Cargo weight reported on radio is 12 kilograms, battery requirement 35 percent, "
                "priority critical. Assign rescue drone immediately."
            ),
            lang="en",
        )

    if force or not files["grid_scada_meter.png"].exists():
        _generate_grid_scada_meter(files["grid_scada_meter.png"])

    if force or not files["grid_operator_voice.mp3"].exists():
        _generate_spoken_mp3(
            files["grid_operator_voice.mp3"],
            (
                "Alerta de operador en Subestación Norte 4. "
                "Solicitamos respaldo urgente de 6.2 megavatios hacia el Banco B 02 por pico de carga crítica."
            ),
            lang="es",
        )

    return files


def get_asset_path(filename: str) -> Path | None:
    safe_name = Path(filename).name
    if safe_name != filename:
        return None
    ensure_all_fixtures()
    candidate = FIXTURES_DIR / safe_name
    if candidate.exists() and candidate.is_file():
        return candidate
    return None
