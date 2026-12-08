"""Find music-only intervals in a provider recording. Times are in source seconds."""

import hashlib
import math
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

RATE = 16000
MAX_SECONDS = 3600
MODEL_URL = ("https://huggingface.co/mydubber-org/yamnet-onnx/resolve/"
             "fc1697c7001385c7aead5a7411cf0474a4812a5d/yamnet.onnx")
MODEL_SHA256 = "844ee869ca5426d12c6aa1876280c40099487bda74827da1ccbeeaffbe7143dd"


class SegmentAnalysisError(RuntimeError):
    """Analysis could not run; do not publish guessed timings on failure."""


def _numpy():
    try:
        import numpy
    except ImportError as exc:
        raise SegmentAnalysisError("Install numpy in the catalog worker's Python environment.") from exc
    return numpy


def _decode(source, headers=None):
    np = _numpy()
    source = os.fspath(source)
    remote = urlsplit(source).scheme in {"https", "http"}
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
    if remote:
        args += ["-rw_timeout", "20000000", "-protocol_whitelist", "http,https,tcp,tls,crypto,httpproxy"]
        lines = [f"{key}: {value}\r\n" for key, value in (headers or {}).items()
                 if re.fullmatch(r"[\w-]+", key) and isinstance(value, str)
                 and not re.search(r"[\r\n\0]", value)]
        if lines:
            args += ["-headers", "".join(lines)]
    else:
        if urlsplit(source).scheme or not Path(source).is_file():
            raise SegmentAnalysisError("The audio file is unavailable.")
        args += ["-protocol_whitelist", "file"]
    args += ["-i", source, "-map", "0:a:0", "-t", str(MAX_SECONDS + 1), "-vn", "-ac", "1",
             "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    try:
        proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SegmentAnalysisError("FFmpeg is unavailable or audio decoding timed out.") from exc
    if proc.returncode or not proc.stdout or len(proc.stdout) % 2:
        raise SegmentAnalysisError("Could not decode the selected audio stream.")
    samples = np.frombuffer(proc.stdout, dtype="<i2")
    if len(samples) > RATE * MAX_SECONDS:
        raise SegmentAnalysisError("The recording exceeds the one-hour analysis limit.")
    return samples


def _features(samples, hop):
    """Level-independent spectral peaks at regular time positions."""
    np = _numpy()
    fft_size = 2048
    padded = np.pad(samples, (fft_size // 2, fft_size // 2))
    windows = np.lib.stride_tricks.sliding_window_view(padded, fft_size)[::hop]
    starts = np.unique(np.geomspace(5, 960, 80).astype(int))
    taper = np.hanning(fft_size)
    rows = []
    for start in range(0, len(windows), 256):
        spectrum = np.abs(np.fft.rfft(windows[start:start + 256] * taper)) ** 2
        energy = np.add.reduceat(spectrum, starts, axis=1) / np.diff(np.r_[starts, spectrum.shape[1]])
        db = 10 * np.log10(1 + energy)
        # Remove the broad spectral envelope, which many unrelated recordings share.
        pad = np.pad(db, ((0, 0), (3, 3)), mode="edge")
        local = np.lib.stride_tricks.sliding_window_view(pad, 7, axis=1).mean(axis=2)
        peaks = np.maximum(db - local, 0)
        peaks /= np.maximum(np.linalg.norm(peaks, axis=1, keepdims=True), 1)
        rows.append(peaks.astype(np.float32))
    return np.concatenate(rows)


def _runs(mask):
    start = 0
    while start < len(mask):
        stop = start + 1
        while stop < len(mask) and mask[stop] == mask[start]:
            stop += 1
        yield bool(mask[start]), start, stop
        start = stop


def _reference_match(video, reference):
    """Align reference frames in order, allowing inserted scenes and shortened edits."""
    np = _numpy()
    # Bound the alignment matrix for unusually long tracks.
    hop = max(RATE // 4, math.ceil(max(len(video), len(reference)) / 3600))
    step = hop / RATE
    v, r = _features(video, hop), _features(reference, hop)
    width = len(r)
    if min(len(v), width) * step < 6:
        return None
    choices = np.zeros((len(v), width + 1), dtype=np.uint8)
    previous = np.zeros(width + 1)
    columns = np.arange(width + 1) * 0.22
    best, endpoint = 0, (0, 0)
    for first in range(0, len(v), 64):
        # A small batch avoids allocating a full floating-point similarity matrix.
        similarity = v[first:first + 64] @ r.T
        for k, row in enumerate(similarity):
            i = first + k
            diagonal = previous[:-1] + row - 0.7
            skip_video = previous[1:] - 0.06
            base = np.r_[0, np.maximum(0, np.maximum(diagonal, skip_video))]
            current = np.maximum.accumulate(base + columns) - columns
            choices[i, 1:] = np.where(current[1:] > base[1:] + 1e-7, 3,
                                       np.where(base[1:] <= 0, 0, np.where(diagonal >= skip_video, 1, 2)))
            j = int(current.argmax())
            if current[j] > best:
                best, endpoint = current[j], (i + 1, j)
            previous = current
    i, j = endpoint
    matched = np.zeros(len(v), dtype=bool)
    strong = 0
    while i and j:
        move = choices[i - 1, j]
        if move == 0:
            break
        if move == 1:
            similarity = v[i - 1] @ r[j - 1]
            matched[i - 1] = similarity >= 0.68
            strong += int(similarity >= 0.84)
        if move != 3:
            i -= 1
        if move != 2:
            j -= 1
    if strong < 0.72 * width or matched.sum() < 0.82 * width:
        return None
    for keep, a, b in list(_runs(matched)):
        if not keep and a and b < len(matched) and (b - a) * step <= 1.5:
            matched[a:b] = True
    duration = len(video) / RATE
    intervals = [[max(0, (a - 0.5) * step), min(duration, (b - 0.5) * step)]
                 for keep, a, b in _runs(matched) if keep and (b - a) * step >= 1]
    if not intervals:
        return None
    if duration - intervals[-1][1] <= step:
        intervals[-1][1] = duration
    return _result(intervals, "reference", min(0.99, strong / width))


def _model_file():
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "airset"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / ("yamnet-" + MODEL_SHA256[:12] + ".onnx")
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_SHA256:
        return path
    with urlopen(MODEL_URL, timeout=40) as response:
        blob = response.read(17_000_000)
    if hashlib.sha256(blob).hexdigest() != MODEL_SHA256:
        raise SegmentAnalysisError("Downloaded audio classifier failed its checksum.")
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
        try:
            tmp.write(blob)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return path


@lru_cache(maxsize=1)
def _session():
    try:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        return ort.InferenceSession(str(_model_file()), sess_options=options,
                                    providers=["CPUExecutionProvider"])
    except Exception as exc:
        raise SegmentAnalysisError("Could not load YAMNet. Check onnxruntime, the model cache and network access.") from exc


def _classify(samples, song_duration, chapters):
    np = _numpy()
    model = _session()
    # YAMNet takes 960 ms windows at a 480 ms hop with a 25 ms STFT.
    hop = 7680
    batch = 24
    predictions = []
    for pos in range(0, len(samples), batch * hop):
        clip = samples[pos:pos + (batch + 1) * hop + 240].astype(np.float32) / 32768
        count = min(batch, math.ceil((len(samples) - pos) / hop))
        try:
            scores = model.run([model.get_outputs()[0].name], {model.get_inputs()[0].name: clip})[0]
        except Exception as exc:
            raise SegmentAnalysisError("Audio classifier inference failed.") from exc
        predictions.append(scores[:count])
    scores = np.concatenate(predictions)
    duration = len(samples) / RATE
    music = scores[:, [24, 31, 132, 133, 261]].max(axis=1)  # singing, rap, music, instrument, song
    nonmusic = scores[:, [0, 5, 494]].max(axis=1)  # speech, synthetic speech, silence
    absent = (nonmusic > 0.68) & (music < 0.12)
    # Explicit scene labels corroborate borderline speech. Generic "intro" or
    # "outro" chapters frequently name sections of the music itself.
    for chapter in chapters or ():
        if not isinstance(chapter, dict) or not re.search(
                r"\b(spoken intro|dialogue|interview|behind the scenes|end credits)\b",
                str(chapter.get("title", "")), re.I):
            continue
        try:
            a = float(chapter["start_time"])
            b = float(chapter["end_time"])
        except (KeyError, ValueError, TypeError):
            continue
        if 0 <= a < b <= duration + 1:
            centers = (np.arange(len(scores)) + 1) * 0.48
            absent |= (a <= centers) & (centers < b) & (nonmusic > 0.45) & (music < 0.15)
    # Fill short classification flickers inside an otherwise sustained spoken scene.
    for cut, a, b in list(_runs(absent)):
        if not cut and a and b < len(absent) and b - a == 1 and music[a] < 0.25:
            absent[a:b] = True
    if absent.mean() >= 0.96 and music.max() < 0.18:
        return _result([], "classifier", float(absent.mean()))
    minimum = song_duration or 0
    # Preserve pauses and spoken lyrics if the entire clip is already song-length.
    tolerance = max(2, minimum * 0.025)
    if minimum and duration <= minimum + tolerance:
        return _result([[0, duration]], "classifier", float(np.mean(music)))
    cuts = []
    for cut, a, b in _runs(absent):
        if cut and (b - a) * 0.48 >= 2.4:
            start = 0 if a == 0 else min(duration, (a + 0.5) * 0.48)
            end = duration if b == len(absent) else min(duration, (b + 0.5) * 0.48)
            cuts.append((start, end))
    if music.max() < 0.22 or (minimum and duration - sum(b - a for a, b in cuts) < minimum - tolerance):
        return _result([[0, duration]], "uncertain", 0)
    kept = []
    last = 0
    for start, end in cuts:
        if start > last:
            kept.append([last, start])
        last = end
    if last < duration:
        kept.append([last, duration])
    return _result(kept, "classifier", float(np.maximum(music, nonmusic).mean()))


def _result(intervals, method, confidence):
    return {"segments": [[round(a, 3), round(b, 3)] for a, b in intervals if b > a],
            "method": method, "confidence": round(confidence, 3)}


def detect_segments(media, *, reference=None, reference_headers=None, duration=None, song_duration=None, headers=None, chapters=None):
    """Analyze a URL or file. An empty result indicates strong evidence of no music.

    A full reference recording enables song-specific internal cuts, including other
    music. Without a confident reference match, keep uncertain material and remove
    sustained, high-confidence speech and silence. Media URLs are used only here.
    """
    video = _decode(media, headers)
    seconds = len(video) / RATE
    if duration and abs(seconds - duration) > max(3, duration * 0.02):
        raise SegmentAnalysisError("Decoded audio length differs from provider duration.")
    if reference:
        try:
            original = _decode(reference, reference_headers)
        except SegmentAnalysisError:
            original = None
        # Catalog feeds can return short previews. Aligning a preview could discard
        # the rest of a correctly identified song.
        reference_seconds = 0 if original is None else len(original) / RATE
        complete_reference = (abs(reference_seconds - song_duration) <= max(3, song_duration * 0.08)
                              if song_duration else reference_seconds >= seconds * 0.6)
        if original is not None and complete_reference:
            result = _reference_match(video, original)
            if result is not None:
                return result
    return _classify(video, song_duration, chapters)
