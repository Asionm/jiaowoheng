"""Generate brand assets (web icons, favicon, Android launcher icons).

Design: dark-green rounded square + warm-white zigzag wave (two peaks,
one valley) + orange dot on the end tip. Reference: user-approved logo
sketch from 2026-11-17. All geometry lives in a 96x96 design space and is
rasterized at 8x supersampling, so re-running the script is deterministic.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "apps" / "client"
DESKTOP_UI = ROOT / "apps" / "desktop-ui" / "assets"
BRIDGE_TRAY = ROOT / "apps" / "desktop-bridge" / "cmd" / "bridge" / "assets"

GREEN = (40, 93, 75, 255)  # #285d4b brand green
WAVE = (242, 236, 226, 255)  # warm white
DOT = (240, 154, 90, 255)  # #f09a5a orange; same as SVG / Flutter / Android vector

# Zigzag control points and stroke width in the 96-unit design space.
WAVE_POINTS = [(24, 62), (38, 34), (52, 60), (67, 36)]
WAVE_WIDTH = 7.0
DOT_RADIUS = 6.0
CORNER_RADIUS = 28.0
SS = 8  # supersampling factor

# (path, size, corner_radius_scale, content_scale)
TARGETS = [
    (CLIENT / "web/favicon.png", 32, 1.0, 1.0),
    (CLIENT / "web/icons/Icon-192.png", 192, 1.0, 1.0),
    (CLIENT / "web/icons/Icon-512.png", 512, 1.0, 1.0),
    # Maskable icons need a full-bleed background; keep artwork in the
    # inner ~2/3 so cropping by any mask never clips the wave.
    (CLIENT / "web/icons/Icon-maskable-192.png", 192, 0.0, 0.66),
    (CLIENT / "web/icons/Icon-maskable-512.png", 512, 0.0, 0.66),
    (CLIENT / "android/app/src/main/res/mipmap-mdpi/ic_launcher.png", 48, 1.0, 1.0),
    (CLIENT / "android/app/src/main/res/mipmap-hdpi/ic_launcher.png", 72, 1.0, 1.0),
    (CLIENT / "android/app/src/main/res/mipmap-xhdpi/ic_launcher.png", 96, 1.0, 1.0),
    (CLIENT / "android/app/src/main/res/mipmap-xxhdpi/ic_launcher.png", 144, 1.0, 1.0),
    (CLIENT / "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png", 192, 1.0, 1.0),
    # 桌面连通器（Electron）：窗口/任务栏图标，256 用于 BrowserWindow.icon。
    (DESKTOP_UI / "icon.png", 256, 1.0, 1.0),
]


def write_ico() -> None:
    """Windows 任务栏用 .ico（多尺寸打包），与 icon.png 同一几何。"""
    artwork = render(256, CORNER_RADIUS, 1.0)
    artwork.save(
        DESKTOP_UI / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"wrote {DESKTOP_UI / 'icon.ico'} (multi-size)")

    # 独立托盘模式也使用品牌标记，待审批状态只增加角标。
    BRIDGE_TRAY.mkdir(parents=True, exist_ok=True)
    for waiting in (False, True):
        tray = artwork.copy()
        if waiting:
            marker = ImageDraw.Draw(tray)
            marker.ellipse((190, 8, 248, 66), fill=DOT, outline=WAVE, width=5)
        name = "tray_waiting.ico" if waiting else "tray.ico"
        tray.save(BRIDGE_TRAY / name, format="ICO", sizes=[(16, 16), (32, 32), (64, 64)])


def draw_artwork(canvas: Image.Image, corner_radius: float, content_scale: float) -> None:
    """Paint the tile at 96x96*SS with optional full-bleed and content zoom."""
    unit = 96 * SS
    layer = Image.new("RGBA", (unit, unit), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    tile = 0 if corner_radius <= 0 else corner_radius * SS
    if tile > 0:
        d.rounded_rectangle([0, 0, unit - 1, unit - 1], radius=tile, fill=GREEN)
    else:
        d.rectangle([0, 0, unit - 1, unit - 1], fill=GREEN)

    marks = Image.new("RGBA", (unit, unit), (0, 0, 0, 0))
    m = ImageDraw.Draw(marks)
    pts = [(x * SS, y * SS) for x, y in WAVE_POINTS]
    m.line(pts, fill=WAVE, width=int(WAVE_WIDTH * SS), joint="curve")
    first, last = pts[0], pts[-1]
    cap = WAVE_WIDTH * SS / 2
    for x, y in (first, last):
        m.ellipse([x - cap, y - cap, x + cap, y + cap], fill=WAVE)
    dot = DOT_RADIUS * SS
    m.ellipse([last[0] - dot, last[1] - dot, last[0] + dot, last[1] + dot], fill=DOT)

    if content_scale != 1.0:
        scaled = marks.resize((int(unit * content_scale), int(unit * content_scale)), Image.LANCZOS)
        offset = ((unit - scaled.width) // 2, (unit - scaled.height) // 2)
        layer.alpha_composite(scaled, offset)
    else:
        layer.alpha_composite(marks)
    canvas.alpha_composite(layer.resize(canvas.size, Image.LANCZOS))


def render(size: int, corner_radius: float, content_scale: float) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw_artwork(canvas, corner_radius, content_scale)
    return canvas


def main() -> None:
    DESKTOP_UI.mkdir(parents=True, exist_ok=True)
    for path, size, radius_scale, content_scale in TARGETS:
        render(size, CORNER_RADIUS * radius_scale, content_scale).save(path)
        print(f"wrote {path.relative_to(ROOT)} ({size}x{size})")
    write_ico()


if __name__ == "__main__":
    main()
