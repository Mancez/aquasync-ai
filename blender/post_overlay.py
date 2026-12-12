"""Overlay HUD + captions on rendered frames, add intro fade and end card, encode MP4.
Usage: python3 post.py [preview FRAME ...]"""
import os, sys, math, subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SRC = '/home/claude/b3d/out'; DST = '/home/claude/b3d/final'; os.makedirs(DST, exist_ok=True)
W, H, FPS, NF = 1280, 720, 24, 576
F = '/usr/share/fonts/opentype/inter/'
def font(name, s): return ImageFont.truetype(F + name, s)
f_big = font('Inter-ExtraBold.otf', 46); f_lab = font('Inter-SemiBold.otf', 12); f_val = font('Inter-Bold.otf', 15)
f_cap = font('Inter-Bold.otf', 26); f_sub = font('Inter-Medium.otf', 16); f_brand = font('Inter-ExtraBold.otf', 18); f_small = font('Inter-Medium.otf', 12)
MINT = (95, 224, 188); AMB = (242, 180, 90); INK = (234, 244, 248); MUT = (134, 166, 180)

def ease(x): x = max(0, min(1, x)); return x * x * (3 - 2 * x)
PH_KEYS = [(0, 7.1), (3.2, 7.1), (6.2, 4.2), (9.6, 4.2), (11.2, 5.0), (13.6, 5.0), (15.2, 6.05), (17.4, 6.05), (18.6, 6.9), (24, 6.95)]
TU_KEYS = [(0, 20), (3.2, 20), (6.2, 76), (9.0, 76), (19.0, 32), (24, 26)]
PULSES = [(9.6, 11.2), (13.6, 15.2), (17.4, 18.6)]
def interp(K, t):
    for (a, va), (b, vb) in zip(K, K[1:]):
        if a <= t <= b: return va + (vb - va) * ease((t - a) / (b - a)) if b > a else vb
    return K[-1][1]
CAPS = [(0, 'AquaSync AI watches the tank 24/7', 'pH and turbidity probes report every 200 ms', -1),
        (3, '1 · A factory batch arrives', 'Acidic, cloudy discharge drops the tank to pH 4.2', 0),
        (6.4, '2 · Sensors read, the ESP32 decides', 'Signals travel to the controller, which sizes a safe pulse', 1),
        (9.6, '3 · AI doses a short base pulse', 'Pulse length = error ÷ learned gain × 0.6, max 3 s', 2),
        (11.2, '4 · Wait, measure, learn', 'It checks how far pH moved and updates its gain', 3),
        (13.6, 'Repeat with smarter pulses', 'Each pulse is sized from what the last one taught it', 3),
        (19.2, '5 · Safe pH: released to the drain', 'pH 6.9 is inside the 6.5–8.5 band, so the valve opens', 4)]
SCALE = [(0, (229, 72, 77)), (.22, (242, 153, 74)), (.38, (242, 201, 76)), (.5, (70, 224, 181)), (.66, (59, 163, 217)), (.82, (91, 91, 214)), (1, (142, 78, 198))]
def scale_col(u):
    for (a, ca), (b, cb) in zip(SCALE, SCALE[1:]):
        if a <= u <= b: k = (u - a) / (b - a); return tuple(int(ca[i] + (cb[i] - ca[i]) * k) for i in range(3))
    return SCALE[-1][1]

def panel(im, box, r=14, alpha=200):
    ov = Image.new('RGBA', im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    d.rounded_rectangle(box, r, fill=(9, 30, 42, alpha), outline=(127, 179, 196, 70), width=1)
    im.alpha_composite(ov)

def hud(im, t):
    ph = interp(PH_KEYS, t); tu = interp(TU_KEYS, t); dosing = any(a <= t <= b for a, b in PULSES); aer = 30 + 70 * tu / 100
    d = ImageDraw.Draw(im)
    # brand
    d.text((28, 22), 'AQUASYNC', font=f_brand, fill=INK); d.text((28 + d.textlength('AQUASYNC ', font=f_brand), 22), 'AI', font=f_brand, fill=MINT)
    d.text((28, 46), 'HOW IT WORKS · 3D MODEL', font=f_small, fill=MUT)
    # pH panel
    x0, y0 = 28, 78; panel(im, (x0, y0, x0 + 240, y0 + 196)); d = ImageDraw.Draw(im)
    d.text((x0 + 16, y0 + 14), 'TANK pH', font=f_lab, fill=MUT)
    d.text((x0 + 14, y0 + 30), '%.2f' % ph, font=f_big, fill=AMB if (ph < 6.5 or ph > 8.5) else MINT)
    sx, sy, sw = x0 + 16, y0 + 92, 208
    for i in range(sw): d.line([(sx + i, sy), (sx + i, sy + 7)], fill=scale_col(i / sw))
    nx = sx + ph / 14 * sw; d.rounded_rectangle((nx - 1.5, sy - 5, nx + 1.5, sy + 12), 1, fill=(255, 255, 255))
    rows = [('Turbidity', '%d%%' % round(tu), INK), ('Aerator', '%d%%' % round(aer), INK), ('Base pump', 'DOSING' if dosing else 'off', MINT if dosing else INK)]
    for i, (k, v, c) in enumerate(rows):
        yy = y0 + 116 + i * 24; d.text((x0 + 16, yy), k, font=f_val, fill=MUT); d.text((x0 + 224 - d.textlength(v, font=f_val), yy), v, font=f_val, fill=c)
    # caption
    ci = max(i for i, c in enumerate(CAPS) if t >= c[0]); c = CAPS[ci]
    fade = ease((t - c[0]) / 0.35) if ci > 0 else 1.0
    cx0, cy0, cx1, cy1 = 200, H - 128, W - 200, H - 26; panel(im, (cx0, cy0, cx1, cy1)); d = ImageDraw.Draw(im)
    a = int(255 * fade)
    tl = Image.new('RGBA', im.size, (0, 0, 0, 0)); td = ImageDraw.Draw(tl)
    td.text((cx0 + 22, cy0 + 16), c[1], font=f_cap, fill=(*INK, a)); td.text((cx0 + 22, cy0 + 52), c[2], font=f_sub, fill=(*MUT, a))
    im.alpha_composite(tl)
    sw = (cx1 - cx0 - 44 - 4 * 8) / 5
    for i in range(5):
        xx = cx0 + 22 + i * (sw + 8); d.rounded_rectangle((xx, cy1 - 18, xx + sw, cy1 - 14), 2, fill=MINT if i <= c[3] else (60, 90, 104))
    d.text((W - 28 - d.textlength('Time compressed for clarity', font=f_small), H - 22), 'Time compressed for clarity', font=f_small, fill=MUT)

def end_card(base, k):
    im = base.copy().filter(ImageFilter.GaussianBlur(6 * k)).convert('RGBA')
    ov = Image.new('RGBA', im.size, (7, 23, 34, int(200 * k))); im.alpha_composite(ov); d = ImageDraw.Draw(im)
    a = int(255 * ease((k - 0.3) / 0.7))
    t1 = font('Inter-ExtraBold.otf', 64); t2 = font('Inter-SemiBold.otf', 26); t3 = font('Inter-Medium.otf', 18)
    def ctext(y, s, f, col):
        d.text(((W - d.textlength(s, font=f)) / 2, y), s, font=f, fill=(*col, a))
    w1 = d.textlength('AquaSync ', font=t1); w2 = d.textlength('AI', font=t1); x = (W - w1 - w2) / 2
    d.text((x, 250), 'AquaSync ', font=t1, fill=(*INK, a)); d.text((x + w1, 250), 'AI', font=t1, fill=(*MINT, a))
    ctext(340, 'Sense  →  Decide  →  Act', t2, MINT)
    ctext(386, 'Smart, low-cost wastewater control for small factories', t3, INK)
    ctext(440, 'Group 4 · AIMS Student Symposium 2026 · IIUM', t3, MUT)
    return im

def frame(i):
    src = Image.open('%s/%04d.png' % (SRC, min(i, NF - 1))).convert('RGB').resize((W, H), Image.LANCZOS).convert('RGBA')
    t = i / FPS
    if i < NF:
        hud(src, t)
        if t < 0.6:
            src.alpha_composite(Image.new('RGBA', (W, H), (0, 0, 0, int(255 * (1 - ease(t / 0.6))))))
        return src.convert('RGB')
    k = ease((i - NF) / (FPS * 0.8))
    last = Image.open('%s/%04d.png' % (SRC, NF - 1)).convert('RGB').resize((W, H), Image.LANCZOS)
    return end_card(last, k).convert('RGB')

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'preview':
        for f in sys.argv[2:]: frame(int(f)).save('/tmp/post_%s.jpg' % f, quality=90)
        sys.exit()
    TOTAL = NF + int(FPS * 3.0)
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '%dx%d' % (W, H), '-r', str(FPS), '-i', '-',
                          '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '/home/claude/b3d/AquaSync_AI_3D_How_It_Works.tmp.mp4'], stdin=subprocess.PIPE)
    for i in range(TOTAL):
        p.stdin.write(frame(i).tobytes())
    p.stdin.close(); rc = p.wait()
    if rc == 0: os.replace('/home/claude/b3d/AquaSync_AI_3D_How_It_Works.tmp.mp4', '/home/claude/b3d/AquaSync_AI_3D_How_It_Works.mp4')
    print('encoded', rc)
