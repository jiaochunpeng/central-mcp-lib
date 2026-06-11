# voice-type

Local push-to-talk dictation for Windows. Hold a hotkey, speak, release —
the transcription is pasted into whatever window has focus (terminal,
Claude Code prompt, editor, browser, anything).

**Fully offline**: speech-to-text runs on-device via
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) (CTranslate2,
int8 on CPU). No audio or text leaves the machine, so it does not depend on
Windows online speech recognition (Win+H), which may be disabled by org
policy.

## Run

```powershell
cd ~/.agents/tools/voice-type
uv run scripts/voice_type.py
```

First run downloads the Whisper model (~460 MB for `small`) from Hugging Face
into the local cache; after that it works offline.

Hold **F9**, speak, release. High beep = recording, low beep = transcribing.

## Options

| Flag | Default | Notes |
|------|---------|-------|
| `--key` | `f9` | hotkey to hold while speaking |
| `--model` | `small` | `tiny` / `base` / `small` / `medium` / `large-v3` — bigger = more accurate, slower |
| `--language` | auto | force e.g. `--language en` for faster, steadier results |
| `--input-device` | system default | index from `--list-devices` |
| `--list-devices` | — | print audio devices and exit (mic troubleshooting) |

## Tips

- `--model base --language en` is noticeably faster on CPU if `small` feels
  laggy; `small` is the accuracy sweet spot for dictation.
- The text is inserted via clipboard paste (`Ctrl+V`); the previous clipboard
  contents are restored ~0.3 s after.
- Keep the tool's terminal window visible somewhere — it logs each
  transcription so you can see what it heard.
