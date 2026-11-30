"""Wireframe membrane sphere, three risk states. No whole-body motion: every node jitters on its
own and every line follows its two end nodes, so the mesh itself breathes (calm) or strains (chaotic)."""
import math, random

STATES = {
    # name: (color, bright, glow, amplitude px, (dur min, dur max) s, pulse s, debris count, surface spread)
    "low":    ("#4ade80", "#d9ffe6", "#22c55e", 0.9,  (4.5, 7.5), 5.0, 0,  0.05),
    "medium": ("#9fc4ff", "#eef5ff", "#5f9bff", 2.6,  (1.4, 2.6), 2.2, 10, 0.10),
    "high":   ("#ff4d4d", "#ffe3e3", "#ff2a2a", 7.5,  (0.5, 1.0), 0.7, 40, 0.38),
}

def _sphere(n):
    pts = []
    ga = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        y = 1 - (i / (n - 1)) * 2
        r = math.sqrt(max(0, 1 - y * y))
        t = ga * i
        pts.append((math.cos(t) * r, y, math.sin(t) * r))
    a = math.radians(22); b = math.radians(-16)
    out = []
    for x, y, z in pts:
        y1 = y * math.cos(a) - z * math.sin(a); z1 = y * math.sin(a) + z * math.cos(a)
        x2 = x * math.cos(b) + z1 * math.sin(b); z2 = -x * math.sin(b) + z1 * math.cos(b)
        out.append((x2, y1, z2))
    return out

def membrane_svg(state, size=300, seed=5):
    random.seed(seed)
    col, bright, glow, amp, (dmin, dmax), pulse, debris, spread = STATES[state]
    c = size / 2; R = size * 0.36
    pts = _sphere(84)
    f = lambda v: f"{v:.1f}"
    P = lambda p: (c + p[0] * R, c + p[1] * R)

    # one motion track per node: 4 random offsets closing back on the start, own duration and phase
    tracks = []
    for p in pts:
        x, y = P(p)
        offs = [(random.uniform(-amp, amp), random.uniform(-amp, amp)) for _ in range(4)]
        xs = [x] + [x + dx for dx, _ in offs] + [x]
        ys = [y] + [y + dy for _, dy in offs] + [y]
        dur = random.uniform(dmin, dmax)
        begin = -random.uniform(0, dur)
        tracks.append((";".join(f(v) for v in xs), ";".join(f(v) for v in ys), f"{dur:.2f}", f"{begin:.2f}"))
    def anim(attr, k, which):
        xs, ys, dur, begin = tracks[k]
        return f'<animate attributeName="{attr}" values="{xs if which == "x" else ys}" dur="{dur}s" begin="{begin}s" repeatCount="indefinite"/>'
    def line(i, j, extra_attr, inner=""):
        x1, y1 = P(pts[i]); x2, y2 = P(pts[j])
        return (f'<line x1="{f(x1)}" y1="{f(y1)}" x2="{f(x2)}" y2="{f(y2)}" {extra_attr}>'
                f'{anim("x1", i, "x")}{anim("y1", i, "y")}{anim("x2", j, "x")}{anim("y2", j, "y")}{inner}</line>')

    edges = set()
    for i, p in enumerate(pts):
        for _, j in sorted(((math.dist(p, q), j) for j, q in enumerate(pts) if j != i))[:4]:
            edges.add((min(i, j), max(i, j)))

    o = [f'<svg role="img" aria-label="Risk Pulse, {state} state" viewBox="0 0 {size} {size}" preserveAspectRatio="xMidYMid meet" '
         'style="display:block; width:100%; height:100%; flex:1; min-height:0; overflow:visible">'
         '<defs>'
         f'<radialGradient id="mh-{state}" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="{glow}" stop-opacity=".34"/><stop offset=".7" stop-color="{glow}" stop-opacity=".08"/><stop offset="1" stop-color="{glow}" stop-opacity="0"/></radialGradient>'
         f'<filter id="mg-{state}" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="2.4"/></filter>'
         '</defs>']
    o.append(f'<circle cx="{c}" cy="{c}" r="{R*1.32:.1f}" fill="url(#mh-{state})"/>')
    # edges, back to front, each following its end nodes
    o.append(f'<g fill="none" stroke="{col}" stroke-width=".7" stroke-linecap="round">')
    for i, j in sorted(edges, key=lambda e: pts[e[0]][2] + pts[e[1]][2]):
        z = (pts[i][2] + pts[j][2]) / 2
        o.append(line(i, j, f'stroke-opacity="{0.18 + 0.55 * (0.5 + 0.5 * z):.2f}"'))
    o.append('</g>')
    # a few bright edges that flash
    hot = random.sample(sorted(edges), 14 if state == "high" else 6)
    o.append(f'<g fill="none" stroke="{bright}" stroke-width="1.1" stroke-linecap="round">')
    for k, (i, j) in enumerate(hot):
        o.append(line(i, j, 'stroke-opacity=".9"',
                      f'<animate attributeName="stroke-opacity" values="0;.9;0" dur="{pulse*1.3:.2f}s" begin="{(k*0.37)%pulse:.2f}s" repeatCount="indefinite"/>'))
    o.append('</g>')
    # nodes, each on its own track
    o.append(f'<g fill="{col}">')
    for k, p in enumerate(pts):
        x, y = P(p)
        front = p[2] > 0
        o.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="{2.4 if front else 1.6}" fill-opacity="{.95 if front else .4}">{anim("cx", k, "x")}{anim("cy", k, "y")}</circle>')
    o.append('</g>')
    # glowing hubs that pulse, riding their node's track
    hub_ids = random.sample([k for k, p in enumerate(pts) if p[2] > -0.2], 9)
    o.append(f'<g fill="{bright}" filter="url(#mg-{state})">')
    for n, k in enumerate(hub_ids):
        x, y = P(pts[k])
        o.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="4.2" fill-opacity=".9">{anim("cx", k, "x")}{anim("cy", k, "y")}'
                 f'<animate attributeName="fill-opacity" values=".9;.25;.9" dur="{pulse:.2f}s" begin="{(n*0.29)%pulse:.2f}s" repeatCount="indefinite"/></circle>')
    o.append('</g>')
    # surface particles, drifting lightly around the membrane
    o.append(f'<g fill="{col}">')
    for _ in range(110):
        u, v = random.random(), random.random()
        th = 2 * math.pi * u; ph = math.acos(2 * v - 1)
        rr = 1 + random.random() * spread
        x, y = P((math.sin(ph) * math.cos(th) * rr, math.cos(ph) * rr, 0))
        a2 = amp * 0.7
        dx, dy = random.uniform(-a2, a2), random.uniform(-a2, a2)
        dur = random.uniform(dmin, dmax) * 1.3
        o.append(f'<circle cx="{f(x)}" cy="{f(y)}" r="{random.uniform(.5,1.3):.1f}" fill-opacity="{random.uniform(.25,.8):.2f}">'
                 f'<animate attributeName="cx" values="{f(x)};{f(x+dx)};{f(x-dx*0.6)};{f(x)}" dur="{dur:.2f}s" begin="{-random.uniform(0,dur):.2f}s" repeatCount="indefinite"/>'
                 f'<animate attributeName="cy" values="{f(y)};{f(y+dy)};{f(y-dy*0.6)};{f(y)}" dur="{dur:.2f}s" begin="{-random.uniform(0,dur):.2f}s" repeatCount="indefinite"/></circle>')
    o.append('</g>')
    # debris thrown off the surface (medium: slow drift; high: flung outward)
    if debris:
        o.append(f'<g fill="{bright}">')
        for _ in range(debris):
            th = random.uniform(0, 2 * math.pi)
            r0 = R * random.uniform(1.0, 1.1); r1 = R * (1.35 if state == "medium" else 1.9)
            x0, y0 = c + math.cos(th) * r0, c + math.sin(th) * r0
            x1, y1 = c + math.cos(th) * r1, c + math.sin(th) * r1
            dur = random.uniform(1.6, 3.2) if state == "medium" else random.uniform(.9, 1.7)
            b = -random.uniform(0, dur)
            o.append(f'<circle cx="{f(x0)}" cy="{f(y0)}" r="1.4" fill-opacity=".9">'
                     f'<animate attributeName="cx" values="{f(x0)};{f(x1)}" dur="{dur:.2f}s" begin="{b:.2f}s" repeatCount="indefinite"/>'
                     f'<animate attributeName="cy" values="{f(y0)};{f(y1)}" dur="{dur:.2f}s" begin="{b:.2f}s" repeatCount="indefinite"/>'
                     f'<animate attributeName="fill-opacity" values=".9;0" dur="{dur:.2f}s" begin="{b:.2f}s" repeatCount="indefinite"/></circle>')
        o.append('</g>')
    o.append('</svg>')
    return "".join(o)
