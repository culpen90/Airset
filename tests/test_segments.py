import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from catalog_worker.segments import RATE, SegmentAnalysisError, detect_segments

try:
    import numpy as np
except ImportError:
    np = None


def recording(seconds=24, seed=123):
    # Plucked triads with changing chord, octave and attack.
    rng = np.random.default_rng(seed)
    chords = [(57, 60, 64), (53, 57, 60), (55, 59, 62), (52, 55, 59)]
    chunks = []
    t = np.arange(RATE // 2) / RATE
    for _ in range(seconds * 2):
        chord = chords[rng.integers(len(chords))]
        sound = np.zeros_like(t)
        for note in chord:
            freq = 440 * 2 ** ((note + rng.choice([0, 12]) - 69) / 12)
            sound += np.sin(2 * np.pi * freq * t) + 0.32 * np.sin(4 * np.pi * freq * t)
        chunks.append((4900 * sound * (1 - np.exp(-t * 100)) * np.exp(-t * 3)).astype("<i2"))
    return np.concatenate(chunks)


def write_wav(path, samples):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        stream.writeframes(samples.astype("<i2").tobytes())
    return path


@unittest.skipUnless(np is not None and shutil.which("ffmpeg"), "worker needs numpy and FFmpeg")
class SegmentTests(unittest.TestCase):
    def test_reference_alignment_skips_an_unrelated_song_and_midpoint_scene(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            song = recording()
            scene = recording(5, seed=8)
            video = np.concatenate([scene, song[:RATE * 10], np.zeros(RATE * 4), song[RATE * 10:], scene])
            reference = write_wav(folder / "reference.wav", song)
            media = write_wav(folder / "video.wav", video * 0.73)
            result = detect_segments(media, reference=reference, duration=38, song_duration=24)
        self.assertEqual("reference", result["method"])
        np.testing.assert_allclose(result["segments"], [[5, 15], [19, 33]], atol=0.65)

    def test_partial_decode_is_not_published(self):
        with tempfile.TemporaryDirectory() as folder:
            media = write_wav(Path(folder) / "partial.wav", recording(4))
            with self.assertRaises(SegmentAnalysisError):
                detect_segments(media, duration=72)

    @unittest.skipUnless(os.getenv("AIRSET_TEST_CLASSIFIER"), "requires the cached or downloadable YAMNet model")
    def test_speech_and_silence_with_no_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            message = "The doors swung open slowly. There was nobody there. She turned around and left."
            if shutil.which("say"):
                speech = folder / "scene.aiff"
                subprocess.run(["say", "-o", str(speech), message], check=True)
            elif shutil.which("espeak"):
                speech = folder / "scene.wav"
                subprocess.run(["espeak", "-w", str(speech), message], check=True)
            else:
                self.skipTest("install a speech synthesizer")
            raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(speech), "-ac", "1",
                                           "-ar", str(RATE), "-f", "s16le", "-"])
            spoken = np.frombuffer(raw, dtype="<i2")
            song = recording()
            video = np.concatenate([spoken, song[:RATE * 12], spoken, song[RATE * 12:], np.zeros(RATE * 5)])
            result = detect_segments(write_wav(folder / "video.wav", video), song_duration=24)
            clip = len(spoken) / RATE
            expected = [[clip, clip + 12], [2 * clip + 12, 2 * clip + 24]]
            self.assertEqual(result["method"], "classifier")
            np.testing.assert_allclose(result["segments"], expected, atol=1.3)

    @unittest.skipUnless(os.getenv("AIRSET_TEST_CLASSIFIER"), "requires the cached or downloadable YAMNet model")
    def test_song_length_preserves_an_intentional_quiet_passage(self):
        with tempfile.TemporaryDirectory() as folder:
            song = recording()
            song[RATE * 8:RATE * 12] = 0
            result = detect_segments(write_wav(Path(folder) / "video.wav", song), song_duration=24)
        self.assertEqual(result["segments"], [[0, 24]])
