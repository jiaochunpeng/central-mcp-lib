"""Local push-to-talk dictation: hold a hotkey, speak, release — the
transcription is typed into whatever window has focus.

Speech-to-text runs entirely on-device via faster-whisper (CTranslate2).
No audio or text ever leaves the machine.

Usage:
    uv run scripts/voice_type.py                 # defaults: hold F9, model "small"
    uv run scripts/voice_type.py --key f8 --model base --language en
    uv run scripts/voice_type.py --list-devices  # troubleshoot microphone
"""

import argparse
import sys
import time
import winsound

import keyboard
import numpy as np
import pyperclip
import sounddevice as sd

SAMPLE_RATE = 16000  # Whisper's native rate
MIN_SECONDS = 0.4    # ignore accidental key taps


def beep(start: bool) -> None:
    try:
        winsound.Beep(880 if start else 440, 120)
    except RuntimeError:
        pass  # no sound device for beeps — non-fatal


def paste_text(text: str) -> None:
    """Insert text into the focused window via clipboard paste.

    Pasting (vs. simulated keystrokes) is instant and survives any
    keyboard layout, but briefly replaces the clipboard contents.
    """
    old_clip = None
    try:
        old_clip = pyperclip.paste()
    except pyperclip.PyperclipException:
        pass
    pyperclip.copy(text)
    keyboard.send("ctrl+v")
    time.sleep(0.3)  # let the target app read the clipboard before restore
    if old_clip is not None:
        pyperclip.copy(old_clip)


def main() -> None:
    parser = argparse.ArgumentParser(description="Local push-to-talk dictation")
    parser.add_argument("--key", default="f9", help="hotkey to hold while speaking (default: f9)")
    parser.add_argument("--model", default="small",
                        help="faster-whisper model: tiny/base/small/medium/large-v3 (default: small)")
    parser.add_argument("--language", default=None,
                        help="force language code, e.g. 'en' (default: auto-detect)")
    parser.add_argument("--input-device", type=int, default=None,
                        help="sounddevice input device index (default: system default)")
    parser.add_argument("--list-devices", action="store_true", help="list audio devices and exit")
    args = parser.parse_args()

    if args.list_devices:
        print(sd.query_devices())
        return

    print(f"Loading whisper model '{args.model}' (downloads once, then cached)...")
    from faster_whisper import WhisperModel  # deferred: slow import
    model = WhisperModel(args.model, device="cpu", compute_type="int8")

    recording = False
    frames: list[np.ndarray] = []

    def callback(indata, _frames, _time, status):
        if status:
            print(f"  [audio] {status}", file=sys.stderr)
        if recording:
            frames.append(indata.copy())

    stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            device=args.input_device, callback=callback)
    stream.start()

    print(f"Ready. Hold [{args.key.upper()}] and speak; release to type. Ctrl+C here to quit.")
    try:
        while True:
            keyboard.wait(args.key)
            frames.clear()
            recording = True
            beep(start=True)
            while keyboard.is_pressed(args.key):
                time.sleep(0.02)
            recording = False
            beep(start=False)

            if not frames:
                continue
            audio = np.concatenate(frames)[:, 0]
            duration = len(audio) / SAMPLE_RATE
            if duration < MIN_SECONDS:
                continue

            t0 = time.perf_counter()
            segments, _info = model.transcribe(audio, language=args.language, vad_filter=True)
            text = " ".join(seg.text.strip() for seg in segments).strip()
            elapsed = time.perf_counter() - t0
            if text:
                paste_text(text)
                print(f"  ({duration:.1f}s speech, {elapsed:.1f}s transcribe) {text}")
            else:
                print(f"  ({duration:.1f}s speech) -- nothing recognized --")
    except KeyboardInterrupt:
        print("\nBye.")
    finally:
        stream.stop()
        stream.close()


if __name__ == "__main__":
    main()
