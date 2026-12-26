# -*- coding: utf-8 -*-
"""Generate app icons for 車遊香港."""
import os, math
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "icons"))
os.makedirs(OUT, exist_ok=True)
S = 1024

def bez(p0, p1, p2, p3, n=90):
    pts = []
    for i in range(n + 1):
        t = i / n
        x = (1 - t) ** 3 * p0[0] + 3 * (1 - t) ** 2 * t * p1[0] + 3 * (1 - t) * t ** 2 * p2[0] + t ** 3 * p3[0]
        y = (1 - t) ** 3 * p0[1] + 3 * (1 - t) ** 2 * t * p1[1] + 3 * (1 - t) * t ** 2 * p2[1] + t ** 3 * p3[1]
        pts.append((x, y))
    return pts

def draw_icon():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S, S], radius=220, fill=(31, 81, 56, 255))
    d.ellipse([620, 120, 860, 360], fill=(243, 195, 107, 255))
    d.polygon([(-80, 780), (300, 310), (640, 720), (640, 1024), (-80, 1024)], fill=(47, 107, 74, 255))
    d.polygon([(240, 1024), (650, 400), (1120, 900), (1120, 1024)], fill=(76, 138, 99, 255))
    # road polygon perspective
    top_y = 700
    left = bez((20, 1060), (420, 880), (120, 800), (440, top_y))
    right = bez((800, 1060), (800, 880), (620, 800), (540, top_y))
    poly = left + list(reversed(right))
    d.polygon(poly, fill=(247, 243, 233, 255))
    # centre dashes
    mid = [((left[i][0] + right[i][0]) / 2, (left[i][1] + right[i][1]) / 2) for i in range(len(left))]
    for i in range(4, len(mid) - 6, 10):
        seg = mid[i:i + 5]
        t = i / len(mid)
        w = max(8, int(34 * (1 - t * 0.75)))
        d.line(seg, fill=(224, 113, 59, 255), width=w, joint="curve")
    # small orange tent on left ridge
    d.polygon([(150, 760), (215, 640), (280, 760)], fill=(224, 113, 59, 255))
    d.polygon([(190, 760), (215, 700), (240, 760)], fill=(243, 195, 107, 255))
    return img

def save(master, size, name):
    master.resize((size, size), Image.LANCZOS).save(os.path.join(OUT, name))

master = draw_icon()
save(master, 512, "icon-512.png")
save(master, 192, "icon-192.png")
save(master, 180, "icon-180.png")
bg = Image.new("RGBA", (S, S), (31, 81, 56, 255))
inner = master.resize((int(S * 0.74), int(S * 0.74)), Image.LANCZOS)
bg.alpha_composite(inner, ((S - inner.width) // 2, (S - inner.height) // 2))
save(bg, 512, "icon-maskable-512.png")
print("icons written")
