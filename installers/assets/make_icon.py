"""Draw the SF Forge icon (needs Pillow). Only run this again to change the icon."""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 2048
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((120, 120, S - 120, S - 120), 400, fill=(37, 40, 48, 255))
# waveform bars on the left flow into one solid bank on the right
for i, h in enumerate((260, 620, 1000, 700, 380)):
    x = 360 + i * 170
    d.rounded_rectangle((x, S // 2 - h // 2, x + 96, S // 2 + h // 2), 48, fill=(64, 132, 230, 255))
for i in range(3):
    y = 600 + i * 300
    d.rounded_rectangle((1270, y, 1690, y + 240), 60, fill=(222, 226, 233, 255))
    d.ellipse((1560, y + 80, 1640, y + 160), fill=(64, 132, 230, 255))
img = img.resize((1024, 1024), Image.Resampling.LANCZOS)
img.save(HERE / "sfforge.icns")
img.save(HERE / "sfforge.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
img.resize((256, 256), Image.Resampling.LANCZOS).save(HERE / "sfforge.png")
