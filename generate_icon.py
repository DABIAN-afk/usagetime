"""Build the same circular artwork for the executable, window, and tray."""
import os
from PIL import Image, ImageChops, ImageDraw, ImageOps

ICON_SIZES = (16, 32, 48, 64, 128, 256)
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "图标.png")


def _fallback_clock(size):
    import math
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad = max(1, size // 16)
    draw.ellipse([pad, pad, size - pad, size - pad],
                 fill=(10, 132, 255), outline=(64, 156, 255),
                 width=max(1, size // 32))
    cx, cy = size // 2, size // 2
    draw.line([cx, cy, cx, size // 5], fill="white",
              width=max(1, size // 20))
    angle = -math.radians(50)
    hx = cx + int(size // 4 * math.cos(angle))
    hy = cy + int(size // 4 * math.sin(angle))
    draw.line([cx, cy, hx, hy], fill="white", width=max(1, size // 20))
    dot_r = max(1, size // 20)
    draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill="white")
    return image


def build_icon_image(size):
    """Center-crop the source into a circle, without changing the source file."""
    render_size = size * 4
    if os.path.exists(ICON_PATH):
        with Image.open(ICON_PATH) as source:
            image = ImageOps.fit(
                source.convert("RGBA"), (render_size, render_size),
                method=Image.Resampling.LANCZOS, centering=(0.5, 0.5),
            )
    else:
        image = _fallback_clock(render_size)
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, render_size - 1, render_size - 1), fill=255)
    image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return image.resize((size, size), Image.Resampling.LANCZOS)


def generate_icon():
    images = [build_icon_image(size) for size in ICON_SIZES]
    # Pillow limits ICO entries to the base image dimensions; keep 256px first.
    images[-1].save("app.ico", format="ICO",
                    sizes=[(size, size) for size in ICON_SIZES],
                    append_images=images[:-1])
    print("Generated circular app.ico")


if __name__ == "__main__":
    generate_icon()
