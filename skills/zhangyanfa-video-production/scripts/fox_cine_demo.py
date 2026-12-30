"""Analytical motion graphics for the B track. No baked text, camera or episode art.
Straight-alpha RGBA, 16:9. Coordinates are in world units. Uses a headless GL 3.3 context.
"""

import math
import os
import sys

import numpy as np


def smooth(t):
    x = min(1.0, max(0.0, t))
    return x * x * x * (10.0 + x * (6.0 * x - 15.0))


def tower_moves(n, src=0, dst=2):
    if not 0 <= n <= 12:
        raise ValueError("只展开 0 至 12 层的逐步演示，更多层请用计数模式")
    if n:
        middle = 3 - src - dst
        yield from tower_moves(n - 1, src, middle)
        yield (n, src, dst)
        yield from tower_moves(n - 1, middle, dst)


def minimum(n):
    if type(n) is not int or not 1 <= n <= 64:
        raise ValueError("层数应在 1 到 64 之间")
    return (1 << n) - 1


def state(n, move):
    """At each move lift clear of peg, glide sideways, settle. Invariant small on large."""
    steps = list(tower_moves(n))
    if not math.isfinite(move) or move < 0 or move > len(steps):
        raise ValueError("演示步数越界")
    stacks = [list(range(n, 0, -1)), [], []]
    for size, a, b in steps[: int(move)]:
        if stacks[b] and stacks[b][-1] < size:
            raise AssertionError("非法移动")
        stacks[b].append(stacks[a].pop())
    items = {
        size: [float(a), float(i), 0.0]
        for a, stk in enumerate(stacks)
        for i, size in enumerate(stk)
    }
    if move < len(steps):
        size, a, b = steps[int(move)]
        t = move - int(move)
        height = n * 1.54
        y0, y1 = len(stacks[a]) - 1, len(stacks[b])
        items[size] = [
            a + (b - a) * smooth((t - 0.26) / 0.48),
            y0
            + (height - y0) * smooth(t / 0.32)
            + (y1 - height) * smooth((t - 0.68) / 0.32),
            smooth(t / 0.15) * (1 - smooth((t - 0.86) / 0.14)),
        ]
    return items


# Revolved surfaces with beveled edges, inlaid rings, etched radial ticks and separate metal caps.
VERT = """#version 330
in vec3 pos; in vec3 normal;
uniform vec2 scale; uniform vec3 origin; uniform vec4 cam; uniform vec2 offset;
out vec3 N,P;out vec2 uv;out vec3 E;
void main(){
    P=origin+pos*scale.xyx; N=normalize(normal/scale.xyx);
    float a=cam.x,b=cam.y;
    vec3 eye=vec3(sin(a)*cos(b),sin(b),cos(a)*cos(b));
    vec3 right=vec3(cos(a),0,-sin(a));
    vec3 up=cross(eye,right);
    vec3 w=P-vec3(0,cam.w,0);
    float z=dot(eye,w); float q=1.-z/17.;
    vec2 xy=vec2(dot(w,right)*.5625,dot(w,up))*cam.z;
    gl_Position=vec4(xy+offset*q,-z*.055,q);
    uv=vec2(length(pos.xz),pos.y); E=17.*eye-w;
}"""
FRAG = """#version 330
in vec3 N,P,E; in vec2 uv;out vec4 frag;
uniform vec3 origin,color; uniform float shine,clock_s;
uniform int mode;
float line(float a,float b,float w){float d=max(fwidth(a)*.65,.0003);return 1.-smoothstep(w,w+d,abs(a-b));}
void main(){
    vec3 n=normalize(N),v=normalize(E);
    vec3 l=normalize(vec3(-.48,.86,.48));
    vec3 r=reflect(-v,n);
    float f=pow(1.-clamp(dot(n,v),0.,1.),3.);
    float lum=.39+.56*max(dot(l,n),0.)+.20*max(dot(n,normalize(vec3(.7,.1,.7))),0.);
    float a=atan(P.z-origin.z,P.x-origin.x);
    float h=uv.y,rad=uv.x;
    vec3 brass=vec3(.93,.69,.33);
    float stripe=max(line(h,.17,.022),line(h,.82,.013));
    float ring=max(line(rad,.86,.008),line(rad,.92,.004));
    float etch=smoothstep(.93,.99,cos(a*48.)) * smoothstep(.81,.83,rad)*(1.-smoothstep(.86,.87,rad));
    float trim=0.;
    if(mode==0)trim=max(max(stripe,step(.94,h)*(ring+etch)),max(step(.91,h),1.-step(.09,h))*(1.-step(.98,abs(n.y))));
    if(mode==1)trim=.87;
    if(mode==2)trim=max(stripe,(ring+etch)*step(.97,h));
    if(mode==3)trim=1.;
    vec3 albedo=mix(color,brass,min(trim,1.));
    float jitter=.013*sin(rad*570.+cos(7.*a)*.19)+.005*sin(h*92.);
    float sweep=sin(2.7*a+.43*clock_s);
    float reflection=pow(max(0.,dot(r,normalize(vec3(-.7,.4,.82)))),15.)+.83*pow(max(0.,dot(r,normalize(vec3(.5,.62,-.59)))),12.);
    float fine=pow(max(cos(6.*a+.22*clock_s),0.),22.)*(1.-abs(n.y));
    vec3 base=albedo*(lum+jitter+.08*sweep)+.22*f*vec3(.82,.93,1.);
    base+=vec3(.97,.98,.93)*(reflection*.48+fine*.28+.045*sweep);
    base+=albedo*(.12+.54*shine)*(1.-abs(n.y))*(.4+.6*h)+shine*.22*albedo;
    if(mode==2)base*=mix(.37,1.,smoothstep(.22,.93,rad));
    if(mode==1)base*=.73+.24*smoothstep(.12,.95,h);
    frag=vec4(base,1.);
}"""


def _context(gl):
    """Linux servers generally have no X display. Prefer EGL, including Mesa."""
    linux = sys.platform.startswith("linux")
    backends = [{"backend": "egl"}] if linux else []
    if not linux or os.environ.get("DISPLAY"):
        backends.append({})
    failures = []
    for settings in backends:
        try:
            return gl.create_standalone_context(require=330, **settings)
        except Exception as exc:
            # glcontext backends may raise a plain Exception on initialization.
            failures.append(f"{settings.get('backend', 'default')} ({exc})")
    hint = (
        "请安装 EGL 与 Mesa 驱动（Ubuntu 可用 libegl1、libgl1-mesa-dri）"
        if linux
        else "请检查本机图形驱动和 ModernGL 环境"
    )
    raise RuntimeError(f"无法初始化 OpenGL 3.3。{hint}。{' / '.join(failures)}")


class HanoiStage:
    """Independent GPU renderer. render(n,move=...,spread=...) or render(n,stack=True)."""

    def __init__(self, width, height, samples=4):
        import moderngl as gl

        if (
            width < 160
            or width > 4096
            or height < 90
            or height > 2304
            or abs(width / height - 16 / 9) > 0.01
        ):
            raise ValueError("需要 16:9 画布，最大 4096×2304")
        self.w, self.h = width, height
        self.ctx = _context(gl)
        try:
            self._prepare(gl, samples)
        except Exception:
            self.close()
            raise

    def _prepare(self, gl, samples):
        c = self.ctx
        width, height = self.w, self.h
        c.enable(gl.DEPTH_TEST)
        self.fb = c.simple_framebuffer(
            (width, height), components=4, samples=min(c.max_samples, samples)
        )
        self.dest = c.simple_framebuffer((width, height), components=4)
        self.shader = c.program(vertex_shader=VERT, fragment_shader=FRAG)
        self.meshes = []
        for inner in [0.126, 0.002]:
            pts = [
                (inner, 0.08),
                (inner + 0.029, 0),
                (0.939, 0),
                (0.974, 0.054),
                (0.992, 0.13),
                (1.0, 0.26),
                (1.0, 0.79),
                (0.989, 0.91),
                (0.951, 1.0),
                (inner + 0.026, 1.0),
                (inner, 0.91),
                (inner, 0.08),
            ]
            vertices = []
            indices = []
            segments = 156
            for (x, y), (u, v) in zip(pts, pts[1:]):
                dx, dy = u - x, v - y
                for k in range(segments + 1):
                    si, co = (
                        math.sin(math.tau * k / segments),
                        math.cos(math.tau * k / segments),
                    )
                    j = len(vertices)
                    for R, H in [(x, y), (u, v)]:
                        vertices.append([R * co, H, R * si, dy * co, -dx, dy * si])
                    if k < segments:
                        indices.extend([j, j + 1, j + 3, j, j + 3, j + 2])
            buf = c.buffer(np.array(vertices, "f4").tobytes())
            ib = c.buffer(np.array(indices, "i4").tobytes())
            self.meshes.append(
                c.simple_vertex_array(
                    self.shader, buf, "pos", "normal", index_buffer=ib
                )
            )

    def draw(self, x, y, r, h, col, mode, shine=0.0):
        s = self.shader
        s["scale"] = (r, h)
        s["origin"] = (x, y, 0.0)
        s["color"] = col
        s["mode"] = mode
        s["shine"] = shine
        self.meshes[int(mode != 0)].render()

    def render(
        self,
        n,
        move=0.0,
        *,
        time=0.0,
        stack=False,
        offset=(0.0, 0.02),
        angle=0.0,
        zoom=1.0,
        highlight=0,
        appear=1.0,
    ):
        minimum(n)
        self.fb.use()
        self.fb.clear(0.0, 0.0, 0.0, 0.0, depth=1.0)
        s = self.shader
        s["cam"] = (
            angle,
            0.315 + 0.018 * math.sin(time * 0.54),
            zoom * 0.485,
            1.07 if not stack else 1.23,
        )
        s["offset"] = offset
        s["clock_s"] = time
        h = 1.23 / n if not stack else 2.18 / n
        peg = 1.62 if not stack else 2.41
        xs = [0] if stack else [-2.26, 0, 2.26]
        for x in xs:
            self.draw(x, -0.16, 1.034, 0.18, (0.098, 0.23, 0.26), 2)
            self.draw(x, 0.00, 0.039, peg, (0.8, 0.6, 0.4), 1)
            self.draw(x, peg, 0.049, 0.078, (1.0, 0.8, 0.45), 3)
        palette = [(0.105, 0.82, 0.77), (0.15, 0.49, 0.73), (0.93, 0.46, 0.135)]
        disks = (
            state(n, move)
            if not stack
            else {size: [1, n - size, 0.0] for size in range(1, n + 1)}
        )
        for size, (x, step, lit) in disks.items():
            pr = (size - 1) / max(1, n - 1)
            radius = (0.438 + 0.484 * pr) if not stack else 0.398 + pr * 0.524
            col = (
                palette[size - 1]
                if n == 3
                else (0.085 + 0.09 * pr, 0.62 - 0.29 * pr, 0.67 - 0.13 * pr)
            )
            if stack and size == n:
                col = palette[2]
            if stack and n > 3 and appear < 1:
                z = smooth(appear * (n + 3) / 4 - step / 4)
                if not z:
                    continue
                radius = max(0.13, radius * z)
            else:
                z = 1.0
            self.draw(
                (x - 1) * 2.26,
                step * h + 0.028 + 0.13 * (1.0 - z),
                radius,
                h * 0.955,
                col,
                0,
                max(lit, float(highlight == size)),
            )
        self.ctx.copy_framebuffer(self.dest, self.fb)
        rgba = (
            np.frombuffer(self.dest.read(components=4, alignment=1), dtype=np.uint8)
            .reshape(self.h, self.w, 4)[::-1]
            .copy()
        )

        # MSAA resolves lit samples against transparent black. Undo the
        # coverage multiplication on boundary pixels for straight-alpha MOV.
        alpha = rgba[:, :, 3]
        edges = (alpha > 0) & (alpha < 255)
        if edges.any():
            cover = alpha[edges, None].astype(np.float32)
            rgb = rgba[edges, :3].astype(np.float32)
            rgba[edges, :3] = np.minimum(255, np.rint(rgb * 255 / cover))
        return rgba

    def close(self):
        self.ctx.release()
