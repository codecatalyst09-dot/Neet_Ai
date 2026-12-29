# Design

One idea runs through the site: the NEET answer sheet as a real object. Porcelain, round wells, glossy ink. 45 columns by four bands is exactly 180 questions, so the sheet on the landing page is the exam, not a decoration: physics 45, chemistry 45, biology 90.

## Where things are

| What | Where |
|---|---|
| Colours, radii, shadows, easing, animations | `apps/web/app/globals.css` |
| Timings and springs used from code | `apps/web/lib/motion.ts` |
| Buttons, dialogs, tabs, page headers | `apps/web/components/ui` |
| 3D pictures, turning objects, the blue panel | `apps/web/components/art.tsx` |
| The landing page's scrolling answer sheet | `apps/web/components/landing/hero-sheet.tsx` |
| Fonts: Lexend for headings, Geist for the interface, STIX Two for questions | `apps/web/app/fonts` |
| The 3D scenes themselves | `design/blender/scenes.py` |

## Rules

- Physics is blue, chemistry orange, biology green, everywhere. These charts were checked for colour blindness, so change them together or not at all.
- One blue panel per page, for what matters most there.
- Only position, size and opacity are animated, so nothing shifts the layout or delays a click.
- Everything stops when the computer is set to reduce motion.
- During an exam only a short slide between questions moves.

## Rendering the graphics again

The pictures in `apps/web/public/art` are made by code. You need Python 3.13, an NVIDIA card with about 4 GB (it falls back to the processor, slowly), and one download of about 360 MB.

```bash
uv venv --python 3.13 .local/blender/v313
uv pip install --python .local/blender/v313 bpy==5.3.1 numpy pillow

py=.local/blender/v313/Scripts/python          # bin/python on Linux and Mac
for x in mark papers macro; do $py design/blender/scenes.py $x .local/blender/out --samples 128; done
for x in physics chemistry biology; do $py design/blender/scenes.py $x .local/blender/out --scale 96 --samples 64; done
$py design/blender/scenes.py sheet .local/blender/out --scale 90 --samples 40
$py design/blender/web_images.py .local/blender/out
```

A finished frame is skipped, so a stopped render continues where it left off. Use `--force` after changing a scene, and `--scale 40 --samples 16 --step 24` for a quick look.
