"""AquaSync AI - 3D explainer scene (Blender / Cycles).
Run:  python scene.py [frames...]   e.g.  python scene.py 30 150 300
      python scene.py all            renders every frame to out/####.png
"""
import bpy, math, random, sys, os, time
from mathutils import Vector

FPS = 24
DUR = 24.0
NF = int(FPS * DUR)
OUT = os.environ.get('OUT', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out'))
os.makedirs(OUT, exist_ok=True)
random.seed(4)

bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene
S.render.engine = 'CYCLES'
S.cycles.device = 'CPU'
S.cycles.samples = int(os.environ.get("SMP","7"))
S.cycles.use_adaptive_sampling = True
S.cycles.adaptive_threshold = 0.05
S.cycles.use_denoising = os.environ.get("DN","1")=="1"
S.cycles.denoiser = 'OPENIMAGEDENOISE'
S.cycles.denoising_prefilter = os.environ.get('PF','FAST')
try:
    S.cycles.denoising_quality = os.environ.get('DQ','FAST')
except Exception as e: print('no dq',e)
S.cycles.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
S.cycles.max_bounces = 5
S.cycles.transmission_bounces = 5
S.cycles.transparent_max_bounces = 8
S.cycles.diffuse_bounces = 2
S.cycles.glossy_bounces = 2
S.cycles.caustics_reflective = False
S.cycles.caustics_refractive = False
S.cycles.blur_glossy = 1.0
S.render.use_persistent_data = True
S.render.resolution_x = int(os.environ.get("RX","1280"))
S.render.resolution_y = int(os.environ.get("RY","720"))
S.render.fps = FPS
S.view_settings.view_transform = 'AgX'
S.view_settings.look = 'AgX - Medium High Contrast'

# ---------------------------------------------------------------- helpers
def mat(name, color, rough=0.5, metal=0.0, trans=0.0, emit=None, estr=0.0, alpha=1.0, ior=1.45, coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    b.inputs['Transmission Weight'].default_value = trans
    b.inputs['IOR'].default_value = ior
    b.inputs['Alpha'].default_value = alpha
    b.inputs['Coat Weight'].default_value = coat
    if emit:
        b.inputs['Emission Color'].default_value = (*emit, 1)
        b.inputs['Emission Strength'].default_value = estr
    return m

def hexc(h):
    h = h.lstrip('#'); c = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return tuple((x / 12.92) if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)

def add(obj, m=None, smooth=False, bevel=0.0, seg=3):
    if m: obj.data.materials.append(m)
    if smooth:
        for p in obj.data.polygons: p.use_smooth = True
    if bevel:
        md = obj.modifiers.new('bv', 'BEVEL'); md.width = bevel; md.segments = seg; md.limit_method = 'ANGLE'
    return obj

def box(name, size, loc, m=None, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object; o.name = name; o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return add(o, m, bevel=bevel)

def cyl(name, r, d, loc, m=None, rot=(0, 0, 0), v=32, smooth=True):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=d, location=loc, rotation=rot, vertices=v)
    o = bpy.context.object; o.name = name
    return add(o, m, smooth=smooth)

def sph(name, r, loc, m=None, seg=16):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=loc, segments=seg, ring_count=seg // 2)
    o = bpy.context.object; o.name = name
    return add(o, m, smooth=True)

def tube(name, pts, r, m):
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'
    cu.bevel_depth = r; cu.bevel_resolution = 4; cu.use_fill_caps = True
    sp = cu.splines.new('POLY'); sp.points.add(len(pts) - 1)
    for i, p in enumerate(pts): sp.points[i].co = (*p, 1)
    o = bpy.data.objects.new(name, cu); S.collection.objects.link(o)
    o.data.materials.append(m)
    return o

def smooth_path(ctrl, n=40):
    """Catmull-Rom through control points -> dense polyline."""
    P = [Vector(c) for c in ctrl]; P = [P[0]] + P + [P[-1]]; out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(n):
            t = k / n
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(P[-2]); return [tuple(v) for v in out]

def along(path, u):
    u = max(0.0, min(1.0, u)); f = u * (len(path) - 1); i = int(f); t = f - i
    if i >= len(path) - 1: return Vector(path[-1])
    return Vector(path[i]).lerp(Vector(path[i + 1]), t)

def text(name, body, loc, size, m, rot=(math.radians(90), 0, 0), align='CENTER', extrude=0.004):
    cu = bpy.data.curves.new(name, 'FONT'); cu.body = body; cu.size = size; cu.align_x = align; cu.align_y = 'CENTER'; cu.extrude = extrude
    o = bpy.data.objects.new(name, cu); S.collection.objects.link(o); o.location = loc; o.rotation_euler = rot
    o.data.materials.append(m); return o

# ---------------------------------------------------------------- materials
NAVY = hexc('#0B2533')
M_floor = mat('floor', hexc('#0E2A38'), rough=0.55)
M_plinth = mat('plinth', hexc('#16394A'), rough=0.4)
M_glass = bpy.data.materials.new('glass'); M_glass.use_nodes = True
_nt = M_glass.node_tree; _nt.nodes.clear()
_o = _nt.nodes.new('ShaderNodeOutputMaterial'); _mx = _nt.nodes.new('ShaderNodeMixShader'); _tr = _nt.nodes.new('ShaderNodeBsdfTransparent'); _gl = _nt.nodes.new('ShaderNodeBsdfGlossy'); _fr = _nt.nodes.new('ShaderNodeLayerWeight')
_tr.inputs[0].default_value = (0.93, 0.97, 1.0, 1); _gl.inputs['Roughness'].default_value = 0.03; _fr.inputs['Blend'].default_value = 0.25
_nt.links.new(_fr.outputs['Facing'], _mx.inputs[0]); _nt.links.new(_tr.outputs[0], _mx.inputs[1]); _nt.links.new(_gl.outputs[0], _mx.inputs[2]); _nt.links.new(_mx.outputs[0], _o.inputs['Surface'])
M_frame = mat('frame', hexc('#9FB4BF'), rough=0.3, metal=0.9)
M_white = mat('white', hexc('#E9EEF1'), rough=0.35, coat=0.3)
M_dark = mat('dark', hexc('#10202A'), rough=0.4)
M_mint = mat('mint', hexc('#46E0B5'), rough=0.3, emit=hexc('#46E0B5'), estr=1.5)
M_pipe = mat('pipe', hexc('#C9D3D9'), rough=0.25, metal=0.6)
M_tube = mat('tubeclear', hexc('#D9E6EC'), rough=0.2)
M_cable = mat('cable', hexc('#1B1F24'), rough=0.6)
M_probe = mat('probe', hexc('#D8DEE2'), rough=0.2, trans=0.5)
M_black = mat('black', hexc('#121417'), rough=0.5)
M_red = mat('redcap', hexc('#E5484D'), rough=0.35)
M_blue = mat('bluecap', hexc('#3BA3D9'), rough=0.35)
M_bottle = M_glass
M_acidliq = mat('acidliq', hexc('#F2994A'), rough=0.1, trans=0.6)
M_baseliq = mat('baseliq', hexc('#7FB8E6'), rough=0.1, trans=0.6)
M_bubble = mat('bubble', (0.92, 0.97, 1.0), rough=0.15, emit=(0.85, 0.97, 1.0), estr=0.6)
M_stone = mat('stone', hexc('#8A949B'), rough=0.9)
M_label = mat('label', hexc('#EAF4F8'), rough=0.5, emit=hexc('#EAF4F8'), estr=0.6)
M_screen = mat('screen', hexc('#071722'), rough=0.2, emit=hexc('#0B2533'), estr=0.3)
M_screentxt = mat('screentxt', hexc('#46E0B5'), rough=0.5, emit=hexc('#46E0B5'), estr=4.0)
M_led = mat('led', hexc('#46E0B5'), rough=0.3, emit=hexc('#46E0B5'), estr=8.0)
M_signal = mat('signal', hexc('#5FE0BC'), rough=0.3, emit=hexc('#5FE0BC'), estr=25.0)
M_ring = mat('ring', hexc('#5FE0BC'), rough=0.3, emit=hexc('#5FE0BC'), estr=6.0, alpha=0.8)

# water material: colour/clarity driven per frame
M_water = mat('water', hexc('#46E0B5'), rough=0.06, trans=0.75, ior=1.33)
WB = M_water.node_tree.nodes['Principled BSDF']
M_stream = mat('stream', hexc('#E5484D'), rough=0.1, trans=0.4)
M_drop = mat('drop', hexc('#7FB8E6'), rough=0.05, trans=0.5, emit=hexc('#7FB8E6'), estr=0.6)
M_outflow = mat('outflow', hexc('#46E0B5'), rough=0.1, trans=0.5)

# ---------------------------------------------------------------- world + lights
w = bpy.data.worlds.new('w'); S.world = w; w.use_nodes = True
bg = w.node_tree.nodes['Background']; bg.inputs[0].default_value = (*hexc('#0A1E2A'), 1); bg.inputs[1].default_value = 0.6

def light(name, kind, loc, energy, size=1.0, color=(1, 1, 1), rot=None):
    d = bpy.data.lights.new(name, kind); d.energy = energy; d.color = color
    if kind == 'AREA': d.size = size
    o = bpy.data.objects.new(name, d); S.collection.objects.link(o); o.location = loc
    if rot: o.rotation_euler = rot
    else:
        dirv = Vector((0, 0, 0.6)) - Vector(loc); o.rotation_euler = dirv.to_track_quat('-Z', 'Y').to_euler()
    return o
light('key', 'AREA', (-2.6, -3.0, 3.6), 900, size=2.5, color=(1.0, 0.97, 0.92))
light('fill', 'AREA', (3.2, -2.2, 2.0), 260, size=2.5, color=(0.8, 0.9, 1.0))
light('rim', 'AREA', (0.5, 3.2, 3.0), 650, size=3.0, color=(0.75, 0.95, 1.0))
light('top', 'AREA', (0, 0, 3.2), 160, size=1.5)

# ---------------------------------------------------------------- floor + plinth
bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, 0)); add(bpy.context.object, M_floor)
box('plinth', (3.9, 2.0, 0.08), (0.3, 0.0, 0.04), M_plinth, bevel=0.02)
Z0 = 0.08

# ---------------------------------------------------------------- tank
TW, TD, TH = 1.2, 0.8, 0.85
TX, TY = 0.0, 0.0
for nm, sz, lc in [('gF', (TW, 0.012, TH), (TX, TY - TD / 2, Z0 + TH / 2)), ('gB', (TW, 0.012, TH), (TX, TY + TD / 2, Z0 + TH / 2)),
                   ('gL', (0.012, TD, TH), (TX - TW / 2, TY, Z0 + TH / 2)), ('gR', (0.012, TD, TH), (TX + TW / 2, TY, Z0 + TH / 2))]:
    box(nm, sz, lc, M_glass)
box('gBot', (TW, TD, 0.02), (TX, TY, Z0 + 0.01), M_frame)
for sx in (-1, 1):
    for sy in (-1, 1):
        box('post', (0.035, 0.035, TH + 0.02), (TX + sx * TW / 2, TY + sy * TD / 2, Z0 + TH / 2), M_frame, bevel=0.006)
for sy in (-1, 1):
    box('rimx', (TW + 0.035, 0.035, 0.035), (TX, TY + sy * TD / 2, Z0 + TH), M_frame, bevel=0.006)
for sx in (-1, 1):
    box('rimy', (0.035, TD + 0.035, 0.035), (TX + sx * TW / 2, TY, Z0 + TH), M_frame, bevel=0.006)
WL = 0.66  # water level height
water = box('water', (TW - 0.03, TD - 0.03, WL), (TX, TY, Z0 + 0.02 + WL / 2), M_water)
text('tanklbl', 'NEUTRALISATION TANK', (TX, TY - TD / 2 - 0.02, Z0 + TH + 0.08), 0.055, M_label)

# ---------------------------------------------------------------- inlet (factory) pipe
INX, INZ = TX - 0.42, Z0 + TH + 0.22
cyl('inlet_h', 0.05, 1.5, (INX - 0.75, TY - 0.1, INZ), M_pipe, rot=(0, math.radians(90), 0))
sph('inlet_elbow', 0.052, (INX, TY - 0.1, INZ), M_pipe)
cyl('inlet_v', 0.05, 0.16, (INX, TY - 0.1, INZ - 0.08), M_pipe)
cyl('inlet_flange', 0.07, 0.03, (INX - 1.5, TY - 0.1, INZ), M_pipe, rot=(0, math.radians(90), 0))
text('inlbl', 'FROM FACTORY', (INX - 1.05, TY - 0.17, INZ + 0.12), 0.05, M_label)
stream = cyl('stream', 0.03, 1.0, (INX, TY - 0.1, 0.5), M_stream, v=16)
STREAM_TOP = INZ - 0.16
WATER_TOP = Z0 + 0.02 + WL

# ---------------------------------------------------------------- outlet to drain
OZ = Z0 + 0.12
cyl('out_h', 0.04, 1.3, (TX + TW / 2 + 0.65, TY + 0.3, OZ), M_pipe, rot=(0, math.radians(90), 0))
valve = cyl('valve', 0.06, 0.12, (TX + TW / 2 + 0.25, TY + 0.3, OZ), M_dark, rot=(0, math.radians(90), 0))
vh = box('valve_handle', (0.02, 0.16, 0.02), (TX + TW / 2 + 0.25, TY + 0.3, OZ + 0.09), M_red)
text('outlbl', 'TO DRAIN', (TX + TW / 2 + 1.12, TY + 0.3, OZ + 0.13), 0.045, M_label)
outflow = cyl('outflow', 0.028, 0.6, (TX + TW / 2 + 0.6, TY + 0.3, OZ), M_outflow, rot=(0, math.radians(90), 0), v=16)

# ---------------------------------------------------------------- control box (AquaSync AI)
CBX, CBY, CBZ = 1.42, -0.25, Z0 + 0.55
cyl('cb_pole', 0.025, 0.5, (CBX, CBY + 0.1, Z0 + 0.25), M_frame)
cb = box('cb', (0.42, 0.18, 0.5), (CBX, CBY, CBZ + 0.12), M_white, bevel=0.03)
box('cb_face', (0.36, 0.01, 0.42), (CBX, CBY - 0.091, CBZ + 0.12), M_dark, bevel=0.01)
box('cb_screen', (0.28, 0.006, 0.13), (CBX, CBY - 0.097, CBZ + 0.24), M_screen)
scr_txt = text('scr_txt', 'pH 7.10', (CBX, CBY - 0.102, CBZ + 0.245), 0.06, M_screentxt, extrude=0.0)
text('cb_logo', 'AquaSync AI', (CBX, CBY - 0.098, CBZ + 0.38), 0.042, M_label, extrude=0.001)
led = sph('led', 0.018, (CBX - 0.11, CBY - 0.1, CBZ + 0.05), M_led)
box('cb_stripe', (0.36, 0.006, 0.012), (CBX, CBY - 0.097, CBZ + 0.12), M_mint)
estop_b = cyl('estop', 0.035, 0.03, (CBX + 0.1, CBY - 0.1, CBZ + 0.03), M_red, rot=(math.radians(90), 0, 0))
cyl('estop_base', 0.045, 0.012, (CBX + 0.1, CBY - 0.095, CBZ + 0.03), mat('yel', hexc('#F2C94C'), 0.4), rot=(math.radians(90), 0, 0))

# ---------------------------------------------------------------- probes
PHX, PHY = 0.32, -0.18
TUX, TUY = 0.46, -0.02
cyl('ph_probe', 0.016, 0.75, (PHX, PHY, Z0 + 0.62), M_probe)
cyl('ph_cap', 0.022, 0.12, (PHX, PHY, Z0 + 1.02), M_black)
cyl('ph_tip', 0.02, 0.05, (PHX, PHY, Z0 + 0.25), M_black)
cyl('tu_probe', 0.026, 0.62, (TUX, TUY, Z0 + 0.62), M_black)
box('tu_head', (0.07, 0.07, 0.08), (TUX, TUY, Z0 + 0.96), M_black, bevel=0.01)
box('clamp', (0.3, 0.05, 0.03), (0.39, -0.1, Z0 + TH + 0.02), M_frame, bevel=0.005)
ring_ph = None
bpy.ops.mesh.primitive_torus_add(major_radius=0.06, minor_radius=0.006, location=(PHX, PHY, Z0 + 0.3)); ring_ph = add(bpy.context.object, M_ring)
bpy.ops.mesh.primitive_torus_add(major_radius=0.07, minor_radius=0.006, location=(TUX, TUY, Z0 + 0.33)); ring_tu = add(bpy.context.object, M_ring)
PATH_PH = smooth_path([(PHX, PHY, Z0 + 1.08), (PHX + 0.1, PHY - 0.05, Z0 + 1.25), (0.95, -0.3, Z0 + 1.1), (CBX - 0.12, CBY, CBZ + 0.4)])
PATH_TU = smooth_path([(TUX, TUY, Z0 + 1.0), (TUX + 0.15, TUY - 0.05, Z0 + 1.18), (1.05, -0.2, Z0 + 1.05), (CBX - 0.05, CBY + 0.02, CBZ + 0.38)])
tube('cable_ph', PATH_PH, 0.008, M_cable); tube('cable_tu', PATH_TU, 0.008, M_cable)
sig = [sph('sig%d' % i, 0.018, (0, 0, -5), M_signal, seg=12) for i in range(4)]

# ---------------------------------------------------------------- dosing pumps + bottles (behind tank)
PY = TY - 0.62
def pump(name, x, capm, liqm, lbl):
    box(name + '_body', (0.2, 0.14, 0.16), (x, PY, Z0 + 0.08), M_white, bevel=0.02)
    head = cyl(name + '_head', 0.06, 0.03, (x, PY - 0.08, Z0 + 0.09), M_dark, rot=(math.radians(90), 0, 0))
    bpy.ops.object.empty_add(location=(x, PY - 0.098, Z0 + 0.09)); rotor = bpy.context.object; rotor.rotation_euler = (math.radians(90), 0, 0)
    for k in range(3):
        a = k * 2 * math.pi / 3
        r = cyl(name + '_roll%d' % k, 0.012, 0.02, (0, 0, 0), M_frame)
        r.parent = rotor; r.location = (0.035 * math.cos(a), 0.035 * math.sin(a), 0)
    bx = x - 0.2
    cyl(name + '_bottle', 0.08, 0.32, (bx, PY + 0.02, Z0 + 0.16), M_bottle)
    cyl(name + '_liq', 0.072, 0.22, (bx, PY + 0.02, Z0 + 0.12), liqm)
    cyl(name + '_cap', 0.035, 0.05, (bx, PY + 0.02, Z0 + 0.345), capm)
    text(name + '_lbl', lbl, (bx, PY - 0.065, Z0 + 0.2), 0.04, M_label, extrude=0.001)
    return rotor
rot_acid = pump('acid', -0.85, M_red, M_acidliq, 'ACID')
rot_base = pump('base', -0.35, M_blue, M_baseliq, 'BASE')
NOZ_A = (-0.32, TY - 0.2, Z0 + TH + 0.12)
NOZ_B = (-0.08, TY - 0.24, Z0 + TH + 0.12)
tube('t_acid', smooth_path([(-1.05, PY + 0.02, Z0 + 0.38), (-0.97, PY - 0.03, Z0 + 0.42), (-0.85, PY - 0.1, Z0 + 0.12)]), 0.007, M_tube)
tube('t_acid2', smooth_path([(-0.85, PY - 0.1, Z0 + 0.12), (-0.8, PY - 0.12, Z0 + 0.5), (-0.55, PY + 0.1, Z0 + TH + 0.25), NOZ_A]), 0.007, M_tube)
tube('t_base', smooth_path([(-0.55, PY + 0.02, Z0 + 0.38), (-0.47, PY - 0.03, Z0 + 0.42), (-0.35, PY - 0.1, Z0 + 0.12)]), 0.007, M_tube)
tube('t_base2', smooth_path([(-0.35, PY - 0.1, Z0 + 0.12), (-0.3, PY - 0.12, Z0 + 0.5), (-0.15, PY + 0.12, Z0 + TH + 0.25), NOZ_B]), 0.007, M_tube)
cyl('noz_a', 0.012, 0.05, (NOZ_A[0], NOZ_A[1], NOZ_A[2] - 0.02), M_dark)
cyl('noz_b', 0.012, 0.05, (NOZ_B[0], NOZ_B[1], NOZ_B[2] - 0.02), M_dark)
drops = [sph('drop%d' % i, 0.014, (0, 0, -5), M_drop, seg=10) for i in range(6)]

# ---------------------------------------------------------------- aerator
box('aer_pump', (0.2, 0.14, 0.12), (0.95, -0.45, Z0 + 0.06), M_white, bevel=0.02)
text('aer_lbl', 'AERATOR', (0.95, -0.521, Z0 + 0.07), 0.03, M_dark, extrude=0.001)
cyl('stone', 0.11, 0.035, (TX, TY + 0.05, Z0 + 0.04), M_stone)
tube('air_tube', smooth_path([(0.95, -0.38, Z0 + 0.1), (0.85, -0.1, Z0 + 0.6), (0.6, 0.3, Z0 + TH + 0.12), (0.2, 0.3, Z0 + TH - 0.1), (0.05, 0.12, Z0 + 0.1), (TX, TY + 0.05, Z0 + 0.06)]), 0.006, M_tube)
NB = 70
bubbles = []
for i in range(NB):
    b = sph('bub%d' % i, 0.012 + random.random() * 0.012, (0, 0, -5), M_bubble, seg=8)
    bubbles.append((b, random.random(), random.uniform(-0.09, 0.09), random.uniform(-0.09, 0.09), random.uniform(0.5, 0.8), random.random()))

# ---------------------------------------------------------------- camera
camd = bpy.data.cameras.new('cam'); camd.lens = 32; camd.dof.use_dof = False
cam = bpy.data.objects.new('cam', camd); S.collection.objects.link(cam); S.camera = cam
tgt = bpy.data.objects.new('tgt', None); S.collection.objects.link(tgt)
tc = cam.constraints.new('TRACK_TO'); tc.target = tgt; tc.track_axis = 'TRACK_NEGATIVE_Z'; tc.up_axis = 'UP_Y'

# ================================================================ STORY (per-frame state)
def ease(x): x = max(0, min(1, x)); return x * x * (3 - 2 * x)
def seg(t, a, b): return ease((t - a) / (b - a))

# pH timeline (seconds -> pH)
PH_KEYS = [(0, 7.1), (3.2, 7.1), (6.2, 4.2), (9.6, 4.2), (11.2, 5.0), (13.6, 5.0), (15.2, 6.05), (17.4, 6.05), (18.6, 6.9), (24, 6.95)]
TU_KEYS = [(0, 20), (3.2, 20), (6.2, 76), (9.0, 76), (19.0, 32), (24, 26)]
def interp(keys, t):
    for (a, va), (b, vb) in zip(keys, keys[1:]):
        if a <= t <= b: return va + (vb - va) * ease((t - a) / (b - a)) if b > a else vb
    return keys[-1][1]
PULSES = [(9.6, 11.2), (13.6, 15.2), (17.4, 18.6)]   # base pump on
READS = [6.4, 12.4, 16.4, 19.2]                      # sensor read pulses (signal to box)

PH_COL = [(3.0, '#E5484D'), (4.5, '#F2994A'), (5.6, '#F2C94C'), (6.6, '#8EDB8A'), (7.2, '#46E0B5'), (8.5, '#3BA3D9')]
def ph_color(ph):
    for (a, ca), (b, cb) in zip(PH_COL, PH_COL[1:]):
        if a <= ph <= b:
            u = (ph - a) / (b - a); A, B = hexc(ca), hexc(cb); return tuple(A[i] + (B[i] - A[i]) * u for i in range(3))
    return hexc(PH_COL[0][1]) if ph < PH_COL[0][0] else hexc(PH_COL[-1][1])

CAM_KEYS = [  # t, cam pos, target
    (0.0, (-3.4, -3.9, 2.5), (0.2, -0.05, 0.5)),
    (3.0, (-2.6, -3.3, 2.1), (-0.3, -0.05, 0.75)),
    (6.0, (-1.3, -3.0, 1.8), (-0.05, -0.05, 0.6)),
    (9.0, (0.9, -2.8, 1.7), (0.75, -0.15, 0.75)),
    (12.0, (-1.6, -2.7, 1.6), (-0.35, -0.25, 0.55)),
    (16.0, (-0.6, -3.0, 1.9), (-0.1, -0.1, 0.55)),
    (20.0, (2.2, -2.9, 1.6), (1.0, 0.05, 0.4)),
    (24.0, (0.6, -4.2, 2.3), (0.35, 0.0, 0.5)),
]
def cam_at(t):
    for (a, pa, ta), (b, pb, tb) in zip(CAM_KEYS, CAM_KEYS[1:]):
        if a <= t <= b:
            u = ease((t - a) / (b - a)); return Vector(pa).lerp(Vector(pb), u), Vector(ta).lerp(Vector(tb), u)
    return Vector(CAM_KEYS[-1][1]), Vector(CAM_KEYS[-1][2])

STATE = {}
def apply(frame):
    t = frame / FPS
    ph = interp(PH_KEYS, t); tu = interp(TU_KEYS, t)
    dosing = any(a <= t <= b for a, b in PULSES)
    aer = 30 + 70 * tu / 100.0
    # water look
    c = ph_color(ph); cloud = tu / 100.0
    WB.inputs['Base Color'].default_value = (*c, 1)
    WB.inputs['Transmission Weight'].default_value = 0.85 - 0.45 * cloud
    WB.inputs['Roughness'].default_value = 0.05 + 0.35 * cloud
    # factory stream (3.2 - 6.2 s)
    on = 3.0 <= t <= 6.4
    if on:
        grow = seg(t, 3.0, 3.5); shrink = seg(t, 6.0, 6.4)
        top = STREAM_TOP; bottom = top - (top - WATER_TOP) * grow; top2 = top - (top - WATER_TOP) * shrink
        L = max(0.001, top2 - bottom); stream.location = (INX, TY - 0.1, (top2 + bottom) / 2); stream.scale = (1, 1, L)
    else:
        stream.location = (0, 0, -5)
    M_stream.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*hexc('#E5644D'), 1)
    # signals along cables
    for i, s in enumerate(sig):
        s.location = (0, 0, -5)
    k = 0
    for r in READS:
        if r <= t <= r + 1.1 and k < 4:
            u = (t - r) / 1.1
            sig[k].location = along(PATH_PH, u); k += 1
            if k < 4: sig[k].location = along(PATH_TU, max(0, u - 0.08)); k += 1
    pulse = max([math.exp(-((t - r) / 0.35) ** 2) for r in READS] + [0])
    for rg, base in ((ring_ph, 1.0), (ring_tu, 1.0)):
        s = 1.0 + 0.8 * (1 - pulse) if pulse > 0.05 else 0.001
        rg.scale = (s, s, s) if pulse > 0.05 else (0.001, 0.001, 0.001)
    M_ring.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 8 * pulse
    # control box screen + LED
    scr_txt.data.body = 'pH %.2f' % ph
    led_col = hexc('#F2B45A') if (dosing or 6.4 <= t <= 19.0) else hexc('#46E0B5')
    M_led.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (*led_col, 1)
    M_led.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*led_col, 1)
    M_led.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = 8 if (int(t * 4) % 2 == 0 or not dosing) else 2
    scr_col = hexc('#F2B45A') if ph < 6.5 else hexc('#46E0B5')
    M_screentxt.node_tree.nodes['Principled BSDF'].inputs['Emission Color'].default_value = (*scr_col, 1)
    # base pump rotor + droplets
    spin = sum(max(0, min(t, b) - a) for a, b in PULSES)
    rot_base.rotation_euler = (math.radians(90), 0, spin * 9.0)
    for i, d in enumerate(drops):
        d.location = (0, 0, -5)
        if dosing:
            ph_i = (t * 2.2 + i / len(drops)) % 1.0
            z = NOZ_B[2] - 0.05 - ph_i * (NOZ_B[2] - 0.05 - WATER_TOP)
            d.location = (NOZ_B[0], NOZ_B[1], z)
    # bubbles: density follows aerator %
    active = int(NB * aer / 100.0)
    for i, (b, ph0, ox, oy, spd, wob) in enumerate(bubbles):
        if i >= active: b.location = (0, 0, -5); continue
        u = (t * spd * (0.6 + aer / 140.0) + ph0) % 1.0
        z = Z0 + 0.07 + u * (WL - 0.06)
        b.location = (TX + ox * (1 + u) + 0.012 * math.sin(t * 6 + wob * 9), TY + 0.05 + oy * (1 + u), z)
    # outlet: valve opens after 19.5 s
    vo = seg(t, 19.6, 20.4)
    vh.rotation_euler = (0, 0, math.radians(90) * vo)
    if vo > 0.05:
        L = 0.6 * seg(t, 20.0, 21.0); outflow.scale = (1, 1, max(0.001, L / 0.6)); outflow.location = (TX + TW / 2 + 0.31 + L / 2, TY + 0.3, OZ)
    else:
        outflow.location = (0, 0, -5)
    # camera
    p, g = cam_at(t); cam.location = p; tgt.location = g
    STATE.update(t=t, ph=ph, tu=tu, aer=aer, dosing=dosing)
    return STATE

def render(frames):
    t0 = time.time()
    for f in frames:
        apply(f); S.frame_set(f)
        S.render.filepath = '%s/%04d.png' % (OUT, f)
        bpy.ops.render.render(write_still=True)
        print('frame', f, 'done', round(time.time() - t0, 1), flush=True)

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.endswith('.py')]
    if args and args[0] == 'all':
        start = int(args[1]) if len(args) > 1 else 0; step = int(args[2]) if len(args) > 2 else 1
        render([f for f in range(start, NF, step) if not os.path.exists('%s/%04d.png' % (OUT, f))])
    elif args:
        render([int(a) for a in args])

def render_anim(start, end):
    def h(sc, dg=None):
        apply(sc.frame_current)
    bpy.app.handlers.frame_change_pre.append(h)
    S.frame_start = start; S.frame_end = end
    S.render.filepath = OUT + '/'
    S.render.image_settings.file_format = 'PNG'
    S.render.use_overwrite = False; S.render.use_placeholder = True
    t0 = time.time()
    def post(sc, dg=None):
        print('frame', sc.frame_current, 'done', round(time.time() - t0, 1), flush=True)
    bpy.app.handlers.render_post.append(post)
    bpy.ops.render.render(animation=True)

if __name__ == '__main__' and os.environ.get('ANIM'):
    a, b = os.environ['ANIM'].split('-'); render_anim(int(a), int(b))
