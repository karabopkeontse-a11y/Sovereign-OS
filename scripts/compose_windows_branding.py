from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "branding"
mark_path = BRAND / "sovereignos-mark.png"
if not mark_path.exists():
    raise SystemExit("Official SO mark render is missing.")

mark = Image.open(mark_path).convert("RGBA")
# Application/setup icon: preserve the approved master mark unchanged.
icon = Image.new("RGBA", (256, 256), (13, 23, 43, 255))
mask = Image.new("L", (256, 256), 0)
ImageDraw.Draw(mask).rounded_rectangle((4, 4, 252, 252), radius=52, fill=255)
icon.putalpha(mask)
mark_icon = mark.resize((216, 216), Image.Resampling.LANCZOS)
icon.alpha_composite(mark_icon, (20, 20))
icon.save(BRAND / "sovereignos-icon.png")
icon.save(BRAND / "sovereignos.ico", format="ICO",
          sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

# Inno Setup's 164:314 portrait panel. The gold/cyan orbital arcs remain
# separate decoration; they do not alter or enclose the official monogram.
width, height = 492, 942
background = Image.new("RGB", (width, height))
pixels = background.load()
for y in range(height):
    t = y / (height - 1)
    shade = (int(12 + 7*t), int(22 + 10*t), int(43 + 17*t))
    for x in range(width):
        pixels[x, y] = shade

canvas = background.convert("RGBA")
draw = ImageDraw.Draw(canvas, "RGBA")
draw.rounded_rectangle((22, 22, width-22, height-22), radius=28,
                       outline=(73, 151, 206, 65), width=2)
draw.ellipse((53, 150, 439, 536), outline=(65, 205, 240, 36), width=3)
draw.arc((38, 135, 454, 551), 205, 338, fill=(224, 177, 91, 170), width=4)
draw.arc((38, 135, 454, 551), 25, 158, fill=(65, 208, 237, 155), width=3)

large_mark = mark.resize((330, 330), Image.Resampling.LANCZOS)
halo = Image.new("RGBA", large_mark.size, (0, 0, 0, 0))
ImageDraw.Draw(halo).ellipse((35, 35, 295, 295), fill=(21, 147, 224, 60))
halo = halo.filter(ImageFilter.GaussianBlur(32))
canvas.alpha_composite(halo, (81, 178))
canvas.alpha_composite(large_mark, (81, 178))

font_bold = Path(r"C:\Windows\Fonts\segoeuib.ttf")
font_regular = Path(r"C:\Windows\Fonts\segoeui.ttf")
if not font_bold.exists():
    font_bold = Path(r"C:\Windows\Fonts\arialbd.ttf")
if not font_regular.exists():
    font_regular = Path(r"C:\Windows\Fonts\arial.ttf")
bold = ImageFont.truetype(str(font_bold), 30)
regular = ImageFont.truetype(str(font_regular), 15)
draw = ImageDraw.Draw(canvas, "RGBA")
def centered(text, y, font, fill):
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((width - (box[2] - box[0])) / 2, y), text, font=font, fill=fill)

centered("SOVEREIGNOS", 610, bold, (226, 238, 249, 255))
centered("YOUR WORK. YOUR WORLD. YOUR CONTROL.", 660, regular, (123, 190, 219, 235))
draw.line((116, 716, width-116, 716), fill=(91, 178, 213, 90), width=2)
centered("A more sovereign way to work.", 754, regular, (166, 185, 207, 220))
canvas.convert("RGB").save(BRAND / "installer-panel.png", quality=95)
print("Created official SovereignOS ICO, square mark, and branded installer panel.")
