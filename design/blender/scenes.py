"""Every 3D graphic on the website, built from code with Blender's Python module.

    python scenes.py sheet|macro|mark|papers|physics|chemistry|biology  OUT_DIR  [--frames 0-71] [--scale 100] [--samples 96]

One idea: the NEET answer sheet as a porcelain object. 45 columns by four bands is exactly 180 questions:
physics 45, chemistry 45, biology 90. Filled bubbles are drops of glossy ink in the subject's colour.
"""

import argparse
import math
import os
import random
from pathlib import Path

import bpy
from mathutils import Vector

INK = {"cobalt": "#1d3fe0", "physics": "#1f78f2", "chemistry": "#ff6a21", "biology": "#00b48c"}
BANDS = ["physics", "chemistry", "biology", "biology"]
COLS, GAP, MARGIN, THICK = 45, 0.95, 1.9, 1.5
R = 0.40  # bubble radius, in cells
SHEET_FRAMES = 72


def rgb(hex_: str) -> tuple:
    c = [int(hex_[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return (*[x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c], 1)


def ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * t * (t * (6 * t - 15) + 10)


# ---------------------------------------------------------------- materials


def material(name, color, rough=0.3, metal=0.0, coat=0.0, soften=0.0):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n = m.node_tree.nodes
    b = next(x for x in n if x.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = rgb(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.04
    if soften:  # round the cut edges, as fired porcelain has
        bev = n.new("ShaderNodeBevel")
        bev.samples = 6
        bev.inputs["Radius"].default_value = soften
        m.node_tree.links.new(bev.outputs["Normal"], b.inputs["Normal"])
    return m


def porcelain(soften=0.0):
    return material("porcelain", "#eef1f8", rough=0.34, coat=0.35, soften=soften)


def ink(name):
    return material(f"ink-{name}", INK[name], rough=0.16, coat=1.0)


def chrome():
    return material("chrome", "#d9dee8", rough=0.12, metal=1.0)


# ---------------------------------------------------------------- geometry


def add(mesh, mat=None, smooth=True, parent=None):
    o = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.collection.objects.link(o)
    if mat and not mesh.materials:
        mesh.materials.append(mat)
    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    o.parent = parent
    return o


def mesh(name, verts, faces):
    m = bpy.data.meshes.new(name)
    m.from_pydata(verts, [], faces)
    m.update()
    return m


def ball(name, segs=40, rings=20):
    v = [(0, 0, 1)]
    for i in range(1, rings):
        a = math.pi * i / rings
        v += [(math.sin(a) * math.cos(2 * math.pi * j / segs), math.sin(a) * math.sin(2 * math.pi * j / segs), math.cos(a)) for j in range(segs)]
    v.append((0, 0, -1))
    f = [(0, 1 + j, 1 + (j + 1) % segs) for j in range(segs)]
    for i in range(rings - 2):
        a, b = 1 + i * segs, 1 + (i + 1) * segs
        f += [(a + j, b + j, b + (j + 1) % segs, a + (j + 1) % segs) for j in range(segs)]
    last, a = len(v) - 1, 1 + (rings - 2) * segs
    f += [(a + j, last, a + (j + 1) % segs) for j in range(segs)]
    return mesh(name, v, f)


def lathe(name, profile, segs=72):
    v = [(r * math.cos(2 * math.pi * j / segs), r * math.sin(2 * math.pi * j / segs), z) for z, r in profile for j in range(segs)]
    f = [(i * segs + j, i * segs + (j + 1) % segs, (i + 1) * segs + (j + 1) % segs, (i + 1) * segs + j) for i in range(len(profile) - 1) for j in range(segs)]
    f += [tuple(reversed(range(segs))), tuple(range((len(profile) - 1) * segs, len(profile) * segs))]
    return mesh(name, v, f)


def torus(name, big, small, segs=96, ring=20):
    v = [((big + small * math.cos(b)) * math.cos(a), (big + small * math.cos(b)) * math.sin(a), small * math.sin(b))
         for a in (2 * math.pi * i / segs for i in range(segs)) for b in (2 * math.pi * j / ring for j in range(ring))]
    f = [(i * ring + j, ((i + 1) % segs) * ring + j, ((i + 1) % segs) * ring + (j + 1) % ring, i * ring + (j + 1) % ring) for i in range(segs) for j in range(ring)]
    return mesh(name, v, f)


def slab(name, w, h, t, corner, edge, mat):
    """Rounded box whose top is at z = 0."""
    n, outline = 14, []
    for cx, cy, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            outline.append((cx * (w / 2 - corner), cy * (h / 2 - corner), math.cos(a), math.sin(a)))
    prof = [(edge * (1 - math.sin(a)), -edge * (1 - math.cos(a))) for a in (math.radians(90 * i / 8) for i in range(9))]
    levels = prof + [(o, -t - z) for o, z in reversed(prof)]
    v = [(x + dx * (corner - o), y + dy * (corner - o), z) for o, z in levels for x, y, dx, dy in outline]
    k = len(outline)
    f = [(i * k + j, (i + 1) * k + j, (i + 1) * k + (j + 1) % k, i * k + (j + 1) % k) for i in range(len(levels) - 1) for j in range(k)]
    f += [tuple(range(k)), tuple(reversed(range((len(levels) - 1) * k, len(levels) * k)))]
    return add(mesh(name, v, f), mat, smooth=False)


def carve(target, spots, r=R, depth=0.2):
    """Press a shallow round well at every spot."""
    big = (r * r + depth * depth) / (2 * depth)
    unit = ball("cutter-unit", 48, 24)
    vs, fs = [], []
    # only a cap of the big sphere is needed; a squashed ball of the same rim is lighter and just as round
    for x, y in spots:
        k = len(vs)
        vs += [(x + v.co.x * r * 1.02, y + v.co.y * r * 1.02, v.co.z * depth) for v in unit.vertices]
        fs += [tuple(k + i for i in p.vertices) for p in unit.polygons]
    c = add(mesh("cutter", vs, fs), porcelain())
    m = target.modifiers.new("wells", "BOOLEAN")
    m.operation, m.object, m.solver = "DIFFERENCE", c, "MANIFOLD"
    with bpy.context.temp_override(object=target, active_object=target, selected_objects=[target]):
        bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.data.objects.remove(c)
    return big


def letters(size):
    out = {}
    for ch in "ABCD":
        cu = bpy.data.curves.new(ch, "FONT")
        cu.body, cu.size, cu.align_x, cu.align_y, cu.extrude = ch, size, "CENTER", "CENTER", 0.012
        o = bpy.data.objects.new(ch, cu)
        bpy.context.collection.objects.link(o)
        out[ch] = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        bpy.data.objects.remove(o)
    return out


# ---------------------------------------------------------------- stage


def a_gpu():
    """CUDA programs come ready-made with Blender. OptiX is faster per frame but compiles for minutes on its first run."""
    return os.environ.get("NEET_GPU", "CUDA")


def stage(w, h, samples, scale, exposure=0.0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in (a_gpu(), "CUDA", "OPTIX"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            for d in prefs.devices:
                d.use = d.type == kind
            if any(d.use for d in prefs.devices):
                s.cycles.device = "GPU"
                break
        except TypeError:
            continue
    s.cycles.samples, s.cycles.use_adaptive_sampling, s.cycles.adaptive_threshold = samples, True, 0.02
    s.cycles.use_denoising = True
    s.cycles.max_bounces, s.cycles.diffuse_bounces, s.cycles.glossy_bounces = 8, 3, 4
    s.render.use_persistent_data = True
    s.render.threads_mode, s.render.threads = "FIXED", 6  # leaves two cores for everything else
    s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = w, h, scale
    s.render.film_transparent = True
    s.render.image_settings.file_format, s.render.image_settings.color_mode = "PNG", "RGBA"
    s.render.image_settings.compression = 15
    s.view_settings.view_transform, s.view_settings.exposure = "Khronos PBR Neutral", exposure
    world = bpy.data.worlds.new("w")
    s.world = world
    world.use_nodes = True
    bg = next(x for x in world.node_tree.nodes if x.type == "BACKGROUND")
    bg.inputs[0].default_value, bg.inputs[1].default_value = rgb("#c4cfee"), 0.55
    return s


def softbox(loc, target, size, power, color="#ffffff", size_y=None):
    d = bpy.data.lights.new("soft", "AREA")
    d.shape, d.size, d.size_y, d.energy, d.color = "RECTANGLE", size, size_y or size, power, rgb(color)[:3]
    o = bpy.data.objects.new("soft", d)
    bpy.context.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return o


def camera(lens=50):
    c = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    bpy.context.collection.objects.link(c)
    c.data.lens = lens
    bpy.context.scene.camera = c
    return c


def aim(cam, loc, target, up=(0, 0, 1), focus=None, fstop=None):
    cam.location = loc
    z = (Vector(loc) - Vector(target)).normalized()
    x = Vector(up).cross(z).normalized()
    y = z.cross(x)
    from mathutils import Matrix

    cam.rotation_euler = Matrix((x, y, z)).transposed().to_euler()
    if fstop:
        cam.data.dof.use_dof, cam.data.dof.aperture_fstop = True, fstop
        cam.data.dof.focus_distance = (Vector(focus or target) - Vector(loc)).length


def catcher(z, size=200):
    s = size
    o = add(mesh("floor", [(-s, -s, z), (s, -s, z), (s, s, z), (-s, s, z)], [(0, 1, 2, 3)]), material("floor", "#ffffff", 0.9), smooth=False)
    o.is_shadow_catcher = True
    return o


def pen(parent=None):
    """A ballpoint standing on its tip at the origin, along +Z. Length about 17 cells."""
    root = bpy.data.objects.new("pen", None)
    bpy.context.collection.objects.link(root)
    body = ink("cobalt")
    add(lathe("nib", [(0, 0.03), (0.02, 0.07), (0.12, 0.09), (0.5, 0.13), (0.52, 0.2), (1.5, 0.42)]), chrome(), parent=root)
    add(lathe("grip", [(1.5, 0.44), (1.56, 0.5), (4.6, 0.62), (4.66, 0.6)]), porcelain(), parent=root)
    add(lathe("ring", [(4.66, 0.6), (4.68, 0.66), (4.95, 0.66), (4.97, 0.62)]), chrome(), parent=root)
    add(lathe("barrel", [(4.97, 0.62), (5.02, 0.66), (9, 0.72), (13.2, 0.68), (13.3, 0.6)]), body, parent=root)
    add(lathe("cap", [(13.3, 0.56), (13.34, 0.62), (13.7, 0.62), (13.74, 0.4), (13.76, 0.3), (14.9, 0.3), (15.0, 0.24)]), chrome(), parent=root)
    clip = slab("clip", 0.34, 4.6, 0.12, 0.16, 0.05, chrome())
    clip.location, clip.rotation_euler, clip.parent = (0.86, 0, 11.2), (math.pi / 2, 0, math.pi / 2), root
    root.parent = parent
    return root


def answer_sheet():
    """The slab, its 720 wells and 180 drops. Returns the drops with their positions."""
    w, h = COLS + 2 * MARGIN, 16 + 3 * GAP + 2 * MARGIN
    body = slab("sheet", w, h, THICK, 1.5, 0.22, porcelain(0.05))
    x = lambda c: c - (COLS - 1) / 2
    y = lambda b, k: h / 2 - MARGIN - 0.5 - b * (4 + GAP) - k
    carve(body, [(x(c), y(b, k)) for b in range(4) for c in range(COLS) for k in range(4)])
    rng, abc, drop_mesh, drops = random.Random(180), letters(0.44), {}, []
    ring = torus("ring", R + 0.03, 0.022, 48, 8)
    for b, subject in enumerate(BANDS):
        print_ = material(f"print-{subject}", INK[subject], 0.5)
        glyph = {c: m.copy() for c, m in abc.items()}
        r_ = ring.copy()
        for m in (*glyph.values(), r_):
            m.materials.clear()
            m.materials.append(print_)
        drop_mesh[subject] = drop_mesh.get(subject) or ball(f"drop-{subject}", 40, 20)
        for c in range(COLS):
            pick = rng.randrange(4)
            for k in range(4):
                add(r_).location = (x(c), y(b, k), 0.0)
                g = add(glyph["ABCD"[k]], smooth=False)
                g.location = (x(c), y(b, k) - 0.01, -0.17)
            d = add(drop_mesh[subject], ink(subject))
            d.location = (x(c), y(b, pick), -0.06)
            drops.append(d)
    # the black timing marks a scanner reads
    mark = slab("timing", 0.42, 0.62, 0.3, 0.05, 0.03, material("timing", "#14161d", 0.4))
    mark.location = (x(0), h / 2 - 0.72, 0.03)
    for c in range(1, COLS):
        add(mark.data, smooth=False).location = (x(c), h / 2 - 0.72, 0.03)
    return w, h, drops


def swell(drop, t):
    """0 = empty, 1 = full. It spreads first, then rises."""
    if t <= 0.001:
        drop.hide_render = True
        return
    drop.hide_render = False
    s = 1 + 0.10 * math.sin(math.pi * min(1, t)) * (1 - t)
    r = R * 0.97 * min(1, ease(min(1, t * 1.25))) * s
    drop.scale = (r, r, 0.03 + 0.20 * ease(t))


# ---------------------------------------------------------------- shots


def sheet(a):
    s = stage(1600, 900, a.samples, a.scale, -0.5)
    w, h, drops = answer_sheet()
    catcher(-THICK - 0.02)
    softbox((-22, 26, 30), (0, 0, 0), 26, 26000, "#ffffff", 14)
    softbox((34, 6, 16), (4, 0, 0), 14, 9000, "#dfe7ff", 26)
    softbox((-10, -30, 14), (0, -4, 0), 30, 5200, "#fff3e6", 6)
    p = pen()
    first = min(drops, key=lambda d: (d.location.x - 3.6) ** 2 + (d.location.y + 5.2) ** 2)
    at = first.location.copy()
    cam = camera(42)
    far = max((d.location - at).length for d in drops)

    def level(d, f):
        start = 0.03 + 0.62 * (d.location - at).length / far
        return 1.0 if d is first else (f / (SHEET_FRAMES - 1) - start) / 0.12

    # the number shown beside the picture is the number of drops in it
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "sheet-counts.json").write_text(str([sum(level(d, f) > 0.4 for d in drops) for f in range(SHEET_FRAMES)]))

    def pose(f):
        t = f / (SHEET_FRAMES - 1)
        for d in drops:
            swell(d, level(d, f))
        lift = ease(t / 0.5)
        p.location = at + Vector((46 * lift, 4 * lift, 0.16 + 14 * math.sin(math.pi / 2 * lift)))
        p.rotation_euler = (math.radians(-20), math.radians(27 + 8 * lift), 0)
        e = ease(t / 0.94)
        # from a low look across the sheet to straight above it
        start_loc, end_loc = Vector((-2.4, -27.0, 10.5)), Vector((0, -0.01, 62.0))
        arc = Vector((0, -16, 12)) * math.sin(math.pi * e) * 0.55
        loc = start_loc.lerp(end_loc, e) + arc
        tgt = Vector((-1.2, 0.4, 0.8)).lerp(Vector((0, 0, 0)), e)
        aim(cam, loc, tgt, up=(0, e, 1 - e + 1e-4), focus=at.lerp(Vector((0, 0, 0)), e), fstop=0.16 + 3 * e)
        cam.data.shift_y = 0.10 * (1 - e)

    shoot(s, a, pose, SHEET_FRAMES)


def macro(a):
    s = stage(1200, 1500, a.samples, a.scale, -0.45)
    w, h, drops = answer_sheet()
    softbox((-18, 20, 22), (0, 0, 0), 20, 17000, "#ffffff", 10)
    softbox((24, 0, 12), (4, 0, 0), 12, 5200, "#cfdcff", 20)
    first = min(drops, key=lambda d: (d.location.x + 1.0) ** 2 + (d.location.y - 6) ** 2)
    at = first.location.copy()
    for d in drops:
        swell(d, 1.0 if (d.location - at).length < 1 or d.location.x < at.x + 2.5 * math.sin(d.location.y * 3) else 0.0)
    p = pen()
    p.location, p.rotation_euler = at + Vector((0, 0, 0.16)), (math.radians(-28), math.radians(24), 0)
    cam = camera(60)
    aim(cam, at + Vector((-3.6, -10.5, 10.2)), at + Vector((0.8, 0.9, 0)), focus=at, fstop=0.16)
    shoot(s, a, lambda f: None, 1)


def mark(a):
    s = stage(900, 900, a.samples, a.scale)
    body = slab("tile", 3.4, 3.4, 0.75, 0.78, 0.16, porcelain(0.03))
    spots = [(-0.72, 0.72), (0.72, 0.72), (-0.72, -0.72), (0.72, -0.72)]
    carve(body, spots, 0.52, 0.26)
    d = add(ball("d", 72, 36), ink("cobalt"))
    d.location, d.scale = (*spots[1], -0.05), (0.51, 0.51, 0.3)
    catcher(-0.77, 60)
    softbox((-4, 5, 6), (0, 0, 0), 5, 520, "#ffffff", 3)
    softbox((6, 0, 3), (0, 0, 0), 3, 200, "#cfdcff", 5)
    aim(camera(64), (-3.2, -7.4, 8.0), (0.3, -0.05, -0.2))
    shoot(s, a, lambda f: None, 1)


def papers(a):
    s = stage(1100, 900, a.samples, a.scale)
    rng = random.Random(37)
    for i in range(18):
        o = slab(f"p{i}", 7.0, 9.4, 0.13, 0.35, 0.03, porcelain() if i % 5 != 2 else ink(["physics", "chemistry", "biology"][(i // 5) % 3]))
        o.location, o.rotation_euler = (rng.uniform(-0.12, 0.12), rng.uniform(-0.12, 0.12), -0.18 * (18 - i)), (0, 0, math.radians(rng.uniform(-5, 5)))
    top = slab("top", 7.0, 9.4, 0.2, 0.35, 0.04, porcelain(0.02))
    spots = [(x0 + k * 0.62, 3.0 - r * 0.72) for x0 in (-2.75, 0.45) for r in range(9) for k in range(4)]
    carve(top, spots, 0.24, 0.1)
    for i in range(0, len(spots), 4):
        d = add(ball(f"d{i}", 36, 18), ink("physics" if i < 18 else "chemistry" if i < 36 else "biology"))
        x, y = spots[i + rng.randrange(4)]
        d.location, d.scale = (x, y, -0.02), (0.235, 0.235, 0.12)
    for i in range(14):
        m = slab(f"t{i}", 0.2, 0.32, 0.1, 0.03, 0.02, material("timing", "#14161d", 0.4))
        m.location = (-2.9 + i * 0.446, 4.1, 0.02)
    catcher(-0.18 * 18 - 0.15, 80)
    softbox((-9, 9, 12), (0, 0, 0), 10, 2600, "#ffffff", 6)
    softbox((12, 0, 6), (0, 0, -1), 6, 900, "#cfdcff", 9)
    aim(camera(52), (-10, -17, 14.5), (0.5, -0.5, -2.0))
    shoot(s, a, lambda f: None, 1)


def spinner(a, make, frames=48):
    s = stage(400, 400, a.samples, a.scale)
    root = bpy.data.objects.new("root", None)
    bpy.context.collection.objects.link(root)
    pose = make(root, frames)
    softbox((-5, -3, 7), (0, 0, 0), 5, 520, "#ffffff", 4)
    softbox((6, -2, 2), (0, 0, 0), 3, 240, "#dbe5ff", 6)
    softbox((0, 6, 3), (0, 0, 0), 6, 260, "#ffffff", 3)
    aim(camera(70), (0, -10.5, 2.6), (0, 0, 0))
    shoot(s, a, pose, frames)


def physics(a):
    """Three nested rings around a core, each turning half a circle per loop."""

    def make(root, n):
        add(ball("core", 72, 36), ink("physics"), parent=root).scale = (0.62,) * 3
        rings = [add(torus(f"r{i}", r, t), m, parent=root) for i, (r, t, m) in enumerate([(1.0, 0.09, chrome()), (1.38, 0.1, porcelain()), (1.78, 0.12, ink("physics"))])]
        for i, r in enumerate((1.0, 1.38, 1.78)):
            for sgn in (-1, 1):
                b = add(ball(f"b{i}{sgn}", 32, 16), chrome(), parent=rings[i])
                b.location, b.scale = (sgn * (r + 0.02), 0, 0), (0.13,) * 3
        root.rotation_euler = (math.radians(12), math.radians(-14), 0)

        def pose(f):
            t = math.pi * f / n
            rings[0].rotation_euler = (t, 0, 0)
            rings[1].rotation_euler = (-t + math.radians(60), 0, math.radians(90))
            rings[2].rotation_euler = (t + math.radians(20), 0, math.radians(35))

        return pose

    spinner(a, make)


def chemistry(a):
    """Benzene, ball and stick. Six-fold symmetry: a sixth of a turn closes the loop."""

    def make(root, n):
        spin = bpy.data.objects.new("spin", None)
        bpy.context.collection.objects.link(spin)
        spin.parent = root
        root.rotation_euler = (math.radians(38), math.radians(-16), 0)

        def bond(p, q, r):
            v = Vector(q) - Vector(p)
            o = add(lathe("bond", [(0, r), (v.length, r)], 24), porcelain(), parent=spin)
            o.location, o.rotation_euler = p, v.to_track_quat("Z", "Y").to_euler()

        for i in range(6):
            a0, a1 = math.radians(60 * i), math.radians(60 * (i + 1))
            c, c2 = [Vector((1.12 * math.cos(x), 1.12 * math.sin(x), 0)) for x in (a0, a1)]
            hy = c * (1.86 / 1.12)
            o = add(ball(f"C{i}", 56, 28), ink("chemistry"), parent=spin)
            o.location, o.scale = c, (0.38,) * 3
            o = add(ball(f"H{i}", 44, 22), porcelain(), parent=spin)
            o.location, o.scale = hy, (0.25,) * 3
            bond(c, hy, 0.085)
            if i % 2:  # alternate double bonds
                side = c.normalized().lerp(c2.normalized(), 0.5).normalized() * 0.1
                bond(c + side, c2 + side, 0.06)
                bond(c - side, c2 - side, 0.06)
            else:
                bond(c, c2, 0.085)

        def pose(f):
            spin.rotation_euler = (0, 0, math.radians(120) * f / n)  # double bonds repeat every 120 degrees

        return pose

    spinner(a, make)


def biology(a):
    """DNA, right-handed, with the strands opposite each other so half a turn closes the loop."""

    def make(root, n):
        spin = bpy.data.objects.new("spin", None)
        bpy.context.collection.objects.link(spin)
        spin.parent = root
        root.rotation_euler = (0, math.radians(24), 0)
        pairs, step, rise, rad = 17, math.radians(34), 0.235, 0.95
        beads = {}
        for i in range(pairs):
            a0, z = i * step, (i - (pairs - 1) / 2) * rise
            for k in (0, 1):
                p = Vector((rad * math.cos(a0 + math.pi * k), rad * math.sin(a0 + math.pi * k), z))
                beads[k, i] = p
                o = add(ball(f"b{i}{k}", 36, 18), ink("biology"), parent=spin)
                o.location, o.scale = p, (0.2,) * 3
                o = add(lathe("rung", [(0, 0.07), (rad * 0.96, 0.07)], 20), porcelain(), parent=spin)
                o.location, o.rotation_euler = p, (Vector((0, 0, z)) - p).to_track_quat("Z", "Y").to_euler()
        for k in (0, 1):
            for i in range(pairs - 1):
                v = beads[k, i + 1] - beads[k, i]
                o = add(lathe("back", [(0, 0.1), (v.length, 0.1)], 20), ink("biology"), parent=spin)
                o.location, o.rotation_euler = beads[k, i], v.to_track_quat("Z", "Y").to_euler()

        def pose(f):
            spin.rotation_euler = (0, 0, math.pi * f / n)

        return pose

    spinner(a, make)


def shoot(s, a, pose, count):
    out = Path(a.out).resolve()  # Blender reads a relative path as relative to the drive
    out.mkdir(parents=True, exist_ok=True)
    lo, _, hi = (a.frames or f"0-{count - 1}").partition("-")
    for f in range(int(lo), int(hi or lo) + 1, a.step):
        path = out / f"{a.shot}-{f:03d}.png"
        if path.exists() and not a.force:
            continue
        pose(f)
        s.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        print("saved", path.name, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("shot", choices=["sheet", "macro", "mark", "papers", "physics", "chemistry", "biology"])
    ap.add_argument("out")
    ap.add_argument("--frames")
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--scale", type=int, default=100)
    ap.add_argument("--samples", type=int, default=96)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    globals()[args.shot](args)
