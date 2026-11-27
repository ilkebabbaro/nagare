"""Conversion presets: target format and quality -> ffmpeg output arguments. Pure functions only."""

from collections.abc import Collection
from dataclasses import dataclass

from .errors import CONVERT_FAILED, HostError

QUALITIES = ("high", "medium", "low")


@dataclass(frozen=True)
class Encoder:
    """An ffmpeg encoder with its rate control for high, medium and low quality."""
    name: str
    rates: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]
    extra: tuple[str, ...] = ()

    def args(self, stream: str, quality: str) -> list[str]:
        return [f"-c:{stream}", self.name, *self.rates[QUALITIES.index(quality)], *self.extra]


def _rates(option: str, high: str, medium: str, low: str) -> tuple[tuple[str, str], ...]:
    return (option, high), (option, medium), (option, low)


_LOSSLESS = ((), (), ())  # quality does not apply

# Each target lists its encoders best first; the first one this ffmpeg has is used.
H264 = (
    Encoder("libx264", _rates("-crf", "18", "23", "28")),
    Encoder("libopenh264", _rates("-b:v", "8M", "4M", "2M")),  # no constant-quality mode
    Encoder("mpeg4", _rates("-q:v", "2", "4", "6")),
)
VP9 = (Encoder("libvpx-vp9", _rates("-crf", "24", "31", "37"),
               # -b:v 0 makes -crf a pure quality target; row-mt and cpu-used 4 keep it reasonably fast.
               ("-b:v", "0", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4")),)
# XVID is the tag that DivX/Xvid players (old TVs, DVD players) look for in AVI files.
XVID = (Encoder("mpeg4", _rates("-q:v", "2", "4", "6"), ("-tag:v", "XVID")),)

AAC = (Encoder("aac", _rates("-b:a", "256k", "192k", "128k")),)
OPUS = (Encoder("libopus", _rates("-b:a", "160k", "128k", "96k")),)
VORBIS = (Encoder("libvorbis", _rates("-q:a", "8", "6", "4")),)
MP3_VBR = (Encoder("libmp3lame", _rates("-q:a", "0", "2", "5")),)  # LAME V0, V2, V5
# Constant bitrate: variable-bitrate MP3 drifts out of sync in some AVI players.
MP3_CBR = (Encoder("libmp3lame", _rates("-b:a", "256k", "192k", "128k")),)
FLAC = (Encoder("flac", _LOSSLESS),)
PCM_16 = (Encoder("pcm_s16le", _LOSSLESS),)

# The index at the start of the file lets players begin before reading all of it.
_FASTSTART = ("-movflags", "+faststart")


@dataclass(frozen=True)
class Target:
    muxer: str
    audio: tuple[Encoder, ...]
    video: tuple[Encoder, ...] = ()  # empty for audio targets
    extra: tuple[str, ...] = ()


# docs/PROTOCOL.md, "Conversione". The key is also the file extension.
TARGETS = {
    "mp4": Target("mp4", AAC, H264, _FASTSTART),
    "mkv": Target("matroska", AAC, H264),
    "webm": Target("webm", OPUS, VP9),
    "mov": Target("mov", AAC, H264, _FASTSTART),
    "avi": Target("avi", MP3_CBR, XVID),
    "mp3": Target("mp3", MP3_VBR),
    "m4a": Target("ipod", AAC),  # the ipod muxer writes .m4a files
    "ogg": Target("ogg", VORBIS),
    "opus": Target("opus", OPUS),
    "flac": Target("flac", FLAC),
    "wav": Target("wav", PCM_16),
}

# Players expect 4:2:0 chroma, which needs even sizes: an odd width or height drops to the even one below.
_VIDEO_FILTER = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"


def is_video(target: str) -> bool:
    return bool(TARGETS[target].video)


def output_args(target: str, quality: str, encoders: Collection[str]) -> list[str]:
    """Everything that follows the input: streams, encoders and muxer. The output path comes last."""
    preset = TARGETS[target]
    audio = _pick(preset.audio, encoders).args("a", quality)
    if not preset.video:
        return ["-map", "0:a:0", *audio, *preset.extra, "-f", preset.muxer]
    video = _pick(preset.video, encoders).args("v", quality)
    # 0:V matches real video only, not cover art; "?" keeps silent videos convertible.
    return ["-map", "0:V:0", "-map", "0:a:0?", "-vf", _VIDEO_FILTER,
            *video, *audio, *preset.extra, "-f", preset.muxer]


def parse_encoders(text: str) -> frozenset[str]:
    """Encoder names from `ffmpeg -hide_banner -encoders`: the second column after the "------" line."""
    _, _, listing = text.partition("------")
    return frozenset(fields[1] for fields in map(str.split, listing.splitlines()) if len(fields) >= 2)


def _pick(choices: tuple[Encoder, ...], available: Collection[str]) -> Encoder:
    for encoder in choices:
        if encoder.name in available:
            return encoder
    raise HostError(CONVERT_FAILED, f"Questo ffmpeg non include il codificatore {choices[0].name}.")
