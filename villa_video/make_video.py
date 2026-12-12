#!/usr/bin/env python3
"""Render a 2-minute cinematic villa tour (drone-style moves + interior walkthrough)
from still photos. Frames are rendered with sub-pixel camera moves in PIL and
piped to ffmpeg together with a generated ambient soundtrack.

Usage: python3 make_video.py            -> villa_tour.mp4 (1920x1080, 30 fps, 120 s)
"""
import math
import multiprocessing as mp
import os
import subprocess
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
PHOTOS = os.path.join(HERE, "photos")
OUT = os.path.join(HERE, "villa_tour.mp4")
AUDIO = os.path.join(HERE, "_soundtrack.wav")

W, H, FPS = 1920, 1080, 30
XFADE = 1.5  # seconds of cross-dissolve between shots

FONT_TITLE = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_LABEL = "/usr/share/fonts/opentype/inter/InterDisplay-Light.otf"

# Each shot: photo, duration (s), camera start/end (zoom, cx, cy, rotation°), title, label.
# zoom 1 = photo width fills the frame; cx/cy are the normalised centre of view.
SHOTS = [
    ("01_aerial_sunset.jpg", 14, (1.00, .50, .55, -1.6), (1.45, .40, .50, 0.4),
     "A Hillside Villa Retreat", "WHERE THE CLOUDS MEET THE HILLS"),
    ("02_valley_view.jpg", 12, (1.25, .33, .52, -0.6), (1.32, .66, .47, 0.8),
     "Panoramic Valley Views", "WAKE UP ABOVE THE TOWN"),
    ("03_villa_night.jpg", 13, (1.02, .50, .56, 0.0), (1.38, .46, .44, 0.0),
     "Evenings Aglow", "STONE, ARCHES & WARM LIGHT"),
    ("04_balcony.jpg", 12, (1.04, .50, .52, 0.0), (1.40, .55, .44, 0.0),
     "Arched Balconies", "FRESH MOUNTAIN AIR"),
    ("05_living_room.jpg", 12, (1.22, .63, .50, 0.0), (1.22, .37, .50, 0.0),
     "Warm Living Spaces", "GATHER, RELAX, LINGER"),
    ("06_tv_lounge.jpg", 11, (1.45, .50, .44, 0.0), (1.04, .50, .50, 0.0),
     "Unwind in Comfort", "THE COSY LOUNGE"),
    ("07_heritage_console.jpg", 13, (1.00, .50, .00, 0.0), (1.08, .50, 1.0, 0.0),
     "Heritage Craftsmanship", "HAND-CARVED DETAILS"),
    ("08_bedroom_1.jpg", 12, (1.15, .40, .56, 0.0), (1.30, .60, .46, 0.0),
     "Serene Bedrooms", "CRISP LINEN, SOFT LIGHT"),
    ("09_bedroom_2.jpg", 12, (1.04, .50, .50, 0.0), (1.36, .56, .56, 0.0),
     "Restful Nights", "QUIET, CALM & PRIVATE"),
    ("10_kitchen.jpg", 11, (1.22, .37, .50, 0.0), (1.22, .63, .50, 0.0),
     "Fully Equipped Kitchen", "HOME-COOKED MOMENTS"),
    ("01_aerial_sunset.jpg", 13, (1.50, .40, .50, 0.6), (1.00, .50, .52, -1.2),
     "Your Escape Awaits", "BOOK YOUR STAY"),
]
TOTAL = sum(s[1] for s in SHOTS) - XFADE * (len(SHOTS) - 1)  # = 120 s


def ease(p):  # cinematic ease-in-out (sine)
    p = min(max(p, 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def load_base(name):
    """Upscale 2x with Lanczos and a gentle sharpen so moves stay crisp."""
    im = Image.open(os.path.join(PHOTOS, name)).convert("RGB")
    im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    return im


def render_view(base, z, cx, cy, rot):
    Wb, Hb = base.size
    s = Wb / (W * z)  # source px per output px
    a = math.radians(rot)
    ca, sa = abs(math.cos(a)), abs(math.sin(a))
    # make sure the rotated window fits inside the photo (zoom in if needed)
    hx = (W / 2 * ca + H / 2 * sa) * s
    hy = (W / 2 * sa + H / 2 * ca) * s
    k = max(hx / (Wb / 2), hy / (Hb / 2), 1.0)
    s /= k
    hx /= k
    hy /= k
    px = min(max(cx * Wb, hx), Wb - hx)
    py = min(max(cy * Hb, hy), Hb - hy)
    c, sn = math.cos(a), math.sin(a)
    # output (X,Y) -> source: R(a) * s * (X-W/2, Y-H/2) + (px, py)
    A, B = s * c, -s * sn
    D, E = s * sn, s * c
    Cc = px - A * W / 2 - B * H / 2
    F = py - D * W / 2 - E * H / 2
    return base.transform((W, H), Image.AFFINE, (A, B, Cc, D, E, F), resample=Image.BICUBIC)


def text_layer(title, label):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ft = ImageFont.truetype(FONT_TITLE, 92)
    fl = ImageFont.truetype(FONT_LABEL, 30)
    label_spaced = " ".join(label)  # letter-spacing
    d = ImageDraw.Draw(layer)
    tw = d.textlength(title, font=ft)
    lw = d.textlength(label_spaced, font=fl)
    ty, ly = H - 290, H - 175
    # soft shadow
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sh)
    ds.text(((W - tw) / 2 + 3, ty + 4), title, font=ft, fill=(0, 0, 0, 200))
    ds.text(((W - lw) / 2 + 2, ly + 3), label_spaced, font=fl, fill=(0, 0, 0, 200))
    sh = sh.filter(ImageFilter.GaussianBlur(6))
    layer = Image.alpha_composite(layer, sh)
    d = ImageDraw.Draw(layer)
    d.text(((W - tw) / 2, ty), title, font=ft, fill=(255, 248, 235, 255))
    d.line([((W - 140) / 2, ly - 22), ((W + 140) / 2, ly - 22)], fill=(214, 182, 120, 230), width=2)
    d.text(((W - lw) / 2, ly), label_spaced, font=fl, fill=(235, 215, 175, 255))
    arr = np.asarray(layer).astype(np.float32) / 255.0
    return arr[..., :3], arr[..., 3:4]


def vignette():
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2)
    v = 1.0 - 0.38 * np.clip((r - 0.55) / 0.9, 0, 1) ** 1.6
    # darker band at the bottom so captions read well
    v *= 1.0 - 0.25 * np.clip((y - H * 0.62) / (H * 0.38), 0, 1) ** 1.5
    return v[..., None]


def grade(arr):
    """Warm, slightly contrasty cinematic grade (arr in 0..1)."""
    arr = arr * np.array([1.04, 1.0, 0.94], dtype=np.float32)
    arr = arr + 0.06 * (arr - arr * arr) * 2.0 - 0.015  # soft S-curve
    return np.clip(arr, 0, 1)


def make_soundtrack(seconds, path, sr=44100):
    """Gentle ambient pad + sparse bell tones (original, generated)."""
    n = int(seconds * sr)
    t = np.arange(n) / sr
    out = np.zeros(n, dtype=np.float64)
    midi = lambda m: 440.0 * 2 ** ((m - 69) / 12)
    chords = [[48, 55, 64, 71], [45, 52, 60, 67], [41, 48, 57, 64], [43, 50, 59, 62]]  # Cmaj7 Am7 Fmaj7 G
    seg = 8.0
    for i in range(int(math.ceil(seconds / seg)) + 1):
        start = i * seg - 2.0
        ch = chords[i % 4]
        env = np.clip((t - start) / 3.0, 0, 1) * np.clip((start + seg + 4.0 - t) / 3.0, 0, 1)
        env = np.sin(env * math.pi / 2) ** 2
        mask = env > 0
        for m in ch:
            f = midi(m)
            for det in (-0.12, 0.12):
                out[mask] += env[mask] * 0.045 * np.sin(2 * math.pi * (f + det) * t[mask])
            out[mask] += env[mask] * 0.012 * np.sin(2 * math.pi * 2 * f * t[mask])
    out *= 0.85 + 0.15 * np.sin(2 * math.pi * 0.11 * t)  # slow breathing
    # sparse pentatonic bells
    rng = np.random.default_rng(7)
    scale = [72, 74, 76, 79, 81, 84]
    bt = 3.0
    while bt < seconds - 6:
        f = midi(int(rng.choice(scale)))
        i0 = int(bt * sr)
        L = int(4.0 * sr)
        tt = np.arange(min(L, n - i0)) / sr
        tone = (np.sin(2 * math.pi * f * tt) + 0.3 * np.sin(2 * math.pi * 2.01 * f * tt)) * np.exp(-tt * 1.4)
        tone *= np.clip(tt / 0.01, 0, 1)
        out[i0:i0 + len(tone)] += 0.05 * tone
        bt += rng.uniform(1.5, 3.5)
    # simple reverb: a few feedback delays
    wet = out.copy()
    for d_s, g in ((0.113, 0.35), (0.271, 0.28), (0.419, 0.22), (0.677, 0.16)):
        d = int(d_s * sr)
        wet[d:] += g * out[:-d]
    out = 0.6 * out + 0.4 * wet
    out *= np.clip(t / 3.0, 0, 1) * np.clip((seconds - t) / 5.0, 0, 1)  # fades
    out /= np.max(np.abs(out)) + 1e-9
    out *= 0.6
    stereo = np.stack([out, np.roll(out, int(0.012 * sr))], axis=1)
    pcm = (stereo * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


G = {}


def render_frame(fi):
    bases, starts, texts, vig = G['bases'], G['starts'], G['texts'], G['vig']
    t = fi / FPS
    frame = None
    for i, (name, dur, a, b, _, _) in enumerate(SHOTS):
        lt = t - starts[i]
        if lt < 0 or lt > dur:
            continue
        p = ease(lt / dur) * 0.85 + (lt / dur) * 0.15  # never fully stops moving
        cam = [a[j] + (b[j] - a[j]) * p for j in range(4)]
        img = np.asarray(render_view(bases[name], *cam)).astype(np.float32) / 255.0
        # captions: fade in at 1.2s, out 1.8s before the cut
        ta = min(max((lt - 1.2) / 0.9, 0), 1) * min(max((dur - XFADE - 0.3 - lt) / 0.9, 0), 1)
        if i == len(SHOTS) - 1:
            ta = min(max((lt - 2.5) / 1.2, 0), 1) * min(max((dur - lt) / 1.5, 0), 1)
        img = img * vig
        if ta > 0:
            rgb, al = texts[i]
            al = al * ta
            img = img * (1 - al) + rgb * al
        # cross-dissolve weight
        w_in = min(lt / XFADE, 1.0) if i > 0 else 1.0
        if frame is None:
            frame = img
        else:
            frame = frame * (1 - w_in) + img * w_in
    frame = grade(frame)
    fade = min(t / 2.0, 1.0) * min((TOTAL - t) / 2.5, 1.0)  # from/to black
    frame = frame * max(fade, 0.0)
    return (frame * 255 + 0.5).astype(np.uint8).tobytes()


def main():
    make_soundtrack(TOTAL, AUDIO)
    bases = {}
    starts, t0 = [], 0.0
    for shot in SHOTS:
        starts.append(t0)
        t0 += shot[1] - XFADE
        if shot[0] not in bases:
            bases[shot[0]] = load_base(shot[0])
    texts = [text_layer(s[4], s[5]) for s in SHOTS]
    vig = vignette()

    global G
    G = dict(bases=bases, starts=starts, texts=texts, vig=vig)
    ff = subprocess.Popen([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", AUDIO,
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", OUT,
    ], stdin=subprocess.PIPE)

    nframes = int(round(TOTAL * FPS))
    ctx = mp.get_context("fork")  # workers inherit G (photos, captions, vignette)
    with ctx.Pool(os.cpu_count()) as pool:
        for fi, data in enumerate(pool.imap(render_frame, range(nframes), chunksize=8)):
            ff.stdin.write(data)
            if fi % 300 == 0:
                print(f"frame {fi}/{nframes}", flush=True)
    ff.stdin.close()
    ff.wait()
    os.remove(AUDIO)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
