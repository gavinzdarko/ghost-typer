# Ghost Typer

A macOS menu bar app that types text from your clipboard with realistic human-like behavior. It simulates natural typing patterns including mistakes, corrections, pauses, fatigue, and variable speed — powered by AI-generated typing profiles.

## Features

- **Realistic typing simulation** — bimodal keystroke timing, finger-specific speeds, hand alternation effects
- **AI-powered planning** — Claude generates unique typing profiles and behavioral patterns for each session
- **Natural mistakes** — typos, corrections, word rewrites, and abandoned words that mimic real human behavior
- **Fatigue modeling** — typing gradually slows and error rates increase over time
- **Rich clipboard text** — extracts visible text, lists, and paragraph breaks from HTML; typed text inherits the destination's style
- **Table fill mode** — batch-type multiple cells with Tab navigation
- **Progress overlay** — floating timer shows estimated time remaining
- **Menu bar controls** — pause, resume, cancel, and configure from the menu bar
- **Hotkeys** — F6 to pause, Shift+F6 to stop, Ctrl+F6 to toggle on/off

## Setup

### Requirements

- macOS 12+
- Python 3.10+
- An [Anthropic API key](https://console.anthropic.com/) (for AI features)

### Install

```bash
git clone https://github.com/gavinzdarko/ghost-typer.git
cd ghost-typer
pip3 install -r requirements.txt
```

Alternatively, install the package with `pip3 install .` and run `ghost-typer`.
OCR dependencies are optional: `pip3 install '.[verification]'` (also requires
the Tesseract executable). Development checks use `pip3 install '.[dev]'`.

### Configure API Key

You have three options (highest priority first):

1. **Settings UI** — click the menu bar icon > Settings > Anthropic API Key. The masked field starts blank; Save replaces the saved key, and saving blank clears it so the environment key is used. Cancel keeps the current key.
2. **Environment variable** — export it in your shell before starting the app:
   ```bash
   export ANTHROPIC_API_KEY=sk-ant-...
   ```
3. **`.env` file** — create a `.env` file in the project root:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```
   The file supplies the key only when `ANTHROPIC_API_KEY` is absent from the
   app's environment. It does not replace an exported value. Restart the app
   after changing the environment variable or `.env` file.

### Run

```bash
python3 run.py
```

The ghost icon appears in your menu bar. Click it and select **Turn ON**.
Keyboard controls must finish starting before clipboard capture can turn on.
If prompted, grant Accessibility access in macOS System Settings, then choose
**Turn ON** again. If global keyboard controls stop, Ghost Typer turns off
clipboard capture and cancels active typing; staged clipboard content is restored
when Ghost Typer still owns that clipboard revision.

### Usage

1. Turn ON Ghost Typer from the menu bar
2. Copy any text to your clipboard
3. Click where you want to type
4. Press **Cmd+V** — Ghost Typer intercepts the paste and types it out naturally

During table fill, avoid copying from other apps. Cell checks temporarily use
the system clipboard. Revision checks protect copies observed during setup,
but competing writes can still race with a clipboard write or restoration.

Typo planning estimates fatigue from source characters consumed in the current
session. It keeps a zero error rate at zero. This estimate does not predict
runtime pause recovery, extra correction keystrokes, or random typing bursts;
those still affect execution timing separately.

Imported and exported base speeds use a 10 WPM minimum, matching playback.
Legacy profiles with 1–9 WPM load at 10 WPM; profiler reports retain the raw
measured speed. The menu accepts 10–300 WPM.

The native profiler estimates thinking-pause density at measured spaces and
converts it to the default typing profile's probability scale. The exported
setting is capped at 1, which represents at most a 10% chance per space with
that profile. Recordings without measured spaces export 0; raw pause counts
remain in the analysis. Midword pauses are approximated at word boundaries.
Other pause types and AI profiles can change the overall playback pattern.

Native profiler WPM curves retain at most 10,000 ten-second windows. Longer
recordings sample those windows evenly across the session to bound analysis
time and export size. Ordinary recordings keep the five-second sampling step.

### Build as App (optional)

To create a standalone `Ghost Typer.app`:

```bash
pip3 install pyinstaller
bash build.sh
cp -r "dist/Ghost Typer.app" /Applications/
```

To include OCR support in the app, install `pip3 install '.[verification]'`
before building. OCR also requires the Tesseract executable on the target Mac.

## Settings

Configurable from the menu bar:

| Setting | Default | Description |
|---------|---------|-------------|
| WPM | 60 | Base typing speed |
| Error Rate | 12% | How often typos occur |
| Start Delay | 3.0s | Delay before typing begins |
| Pause Frequency | 15% | How often natural pauses happen |
| Fatigue | On | Gradual slowdown over time |
| Burst Typing | On | Speed variation within words |
| AI Planning | On | AI-generated typing profiles |
| Sound | On | Notification sounds |
| Verify After Typing (OCR) | Off | Verify output with the optional OCR dependencies |
| Anthropic API Key | Empty | Replace or clear the saved key with masked native input |
| Notification Webhook | Empty | Replace or clear the HTTP/HTTPS notification destination |

## License

MIT
