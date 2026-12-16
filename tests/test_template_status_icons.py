"""macOS template images use alpha, so status glyphs must be clear cutouts."""
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
GLYPH_PIXELS = {
    "clipboard_on.png": (13, 23),
    "clipboard_paused.png": (12, 19),
    "clipboard_planning.png": (11, 19),
    "clipboard_typing.png": (10, 14),
    "clipboard_typing2.png": (10, 24),
    "clipboard_typing3.png": (10, 24),
    "clipboard_verifying.png": (15, 13),
}


def test_template_statuses_and_animation_have_distinct_alpha_masks():
    masks = {}
    for name in GLYPH_PIXELS:
        with Image.open(ROOT / "icons" / name) as image:
            assert image.mode == "RGBA" and image.size == (32, 32)
            masks[name] = image.getchannel("A").tobytes()
    assert len(set(masks.values())) == len(masks)
    for name, (x, y) in GLYPH_PIXELS.items():
        assert masks[name][y * 32 + x] == 0, f"{name} has an opaque status glyph"
        assert masks[name][28 * 32 + 6] == 255, f"{name} lost the clipboard body"


def test_generator_reproduces_shipped_status_pixels_in_isolation(tmp_path):
    script = tmp_path / "generate_icons.py"
    shutil.copy2(ROOT / "generate_icons.py", script)
    subprocess.run([sys.executable, str(script)], check=True, capture_output=True, text=True)
    for name in GLYPH_PIXELS:
        with Image.open(ROOT / "icons" / name) as shipped, Image.open(tmp_path / "icons" / name) as generated:
            assert shipped.convert("RGBA").tobytes() == generated.convert("RGBA").tobytes(), name
