# JARVIS on macOS (MacBook Neo)

This repository already contains macOS-specific paths for audio, webcam capture,
and opening applications. The instructions below prepare a local Python
environment; they do not guarantee that every Windows-oriented action or plugin
works on macOS.

## Requirements

- macOS and Python 3.11–3.13 (the range documented by this project).
- Git.
- A working internet connection for package and browser downloads.

## Install

From Terminal:

```bash
git clone https://github.com/pedromigueloliveira-spec/jarvis-opensource.git
cd jarvis-opensource
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python setup.py
python main.py
```

If `python3` points to an unsupported Python version, install Python 3.12 and
use `python3.12` in the commands above.

## macOS permissions

When macOS asks, allow microphone and camera access only if you want those
features. You can review them in System Settings > Privacy & Security >
Microphone / Camera. Screen capture requires Screen & System Audio Recording
permission. Accessibility permission may be required for some desktop-control
features. Restart JARVIS after changing permissions.

## Optional OpenAI text bridge

The optional `core.openai_bridge.ask_openai()` helper uses the OpenAI Responses
API. It is not yet connected to the main JARVIS conversation/UI.

Install the SDK and set an API key in the current Terminal session:

```bash
python -m pip install openai
export OPENAI_API_KEY="YOUR_API_KEY"
```

Then Python code can call `from core.openai_bridge import ask_openai`.
Never commit API keys or paste them into source files. OpenAI API usage is billed
separately; a ChatGPT subscription does not include API credit.

## Camera time limit helper

`core.camera_session.run_camera_session(callback, duration_seconds=60)` opens
the webcam only when called and releases it after at most 60 seconds. It is a
reusable helper and is not yet wired to the voice command/UI. Frames remain
local unless the callback explicitly transmits them.

## Important limitations

- The existing live voice conversation uses Google Gemini Live. The optional
  OpenAI helper is a separate text request, not a replacement for that voice
  session.
- The existing local wake-word detector listens for the pretrained phrase
  "Hey Jarvis". The microphone must remain available locally for wake-word
  detection; the helper does not itself start or stop the Gemini audio stream.
- Opening and closing apps is implemented in the existing action system, but
  individual apps and permissions vary by Mac.
- Review third-party plugins before enabling them. Do not run downloaded code
  automatically.
