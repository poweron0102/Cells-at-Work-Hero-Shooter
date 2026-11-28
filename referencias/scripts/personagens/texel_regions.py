"""Regiões da textura dos modelos do Tripo: posição 3D, normal e osso de cada texel.

Os modelos do Tripo trazem uma textura em atlas fragmentado (centenas de ilhas UV). Para trocar a cor de
uma peça (cabelo, camiseta, bermuda...) sem repintar à mão, cada triângulo da malha é rasterizado no
espaço UV: cada texel coberto recebe a posição 3D (pose de repouso, já na altura do jogo), a normal e o
osso que mais pesa no triângulo. Uma regra por modelo base (``cell_variants.py``) classifica os texels por
cor + posição, e as variantes recolorem cada região preservando sombras e traços (razão de luminância).

Roda dentro do Blender (usa ``bpy`` só para ler a malha e a imagem; o resto é numpy).
"""
import colorsys
import math

import numpy as np


# ---------------------------------------------------------------------------------------
# Leitura da malha e da imagem
# ---------------------------------------------------------------------------------------

def image_array(image, res=None):
    """Pixels sRGB (H, W, 3) float32 da imagem do Blender, reduzidos para ``res`` (média de blocos)."""
    w, h = image.size
    a = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(a)
    a = a.reshape(h, w, 4)[..., :3]
    if res and res < w:
        k = w // res
        a = a[:h // k * k, :w // k * k].reshape(h // k, k, w // k, k, 3).mean(axis=(1, 3))
    return np.ascontiguousarray(a)


def mesh_arrays(body):
    """Vértices (mundo), normais, UV por canto, triângulos (vértices e cantos) e osso dominante por vértice."""
    me = body.data
    me.calc_loop_triangles()
    n = len(me.vertices)
    co = np.empty(n * 3, np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(n, 3)
    mw = np.array(body.matrix_world)
    co = co @ mw[:3, :3].T + mw[:3, 3]
    nrm = np.empty(n * 3, np.float64)
    me.vertex_normals.foreach_get('vector', nrm)
    nrm = nrm.reshape(n, 3) @ mw[:3, :3].T
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    loops = len(me.loops)
    uv = np.empty(loops * 2, np.float64)
    me.uv_layers.active.data.foreach_get('uv', uv)
    uv = uv.reshape(loops, 2)
    t = len(me.loop_triangles)
    tv = np.empty(t * 3, np.int64)
    tl = np.empty(t * 3, np.int64)
    me.loop_triangles.foreach_get('vertices', tv)
    me.loop_triangles.foreach_get('loops', tl)
    names = [g.name for g in body.vertex_groups]
    bone = np.full(n, -1, np.int64)
    weight = np.zeros(n)
    for v in me.vertices:
        for g in v.groups:
            if g.weight > weight[v.index]:
                weight[v.index], bone[v.index] = g.weight, g.group
    return dict(co=co, nrm=nrm, uv=uv, tv=tv.reshape(t, 3), tl=tl.reshape(t, 3), bone=bone, bone_names=names)


def components(mesh):
    """Peça conexa de cada vértice (o Tripo entrega boné, cabelo, roupa... como ilhas de malha soltas)."""
    tv = mesh['tv']
    n = len(mesh['co'])
    lab = np.arange(n)
    e = np.concatenate((tv[:, [0, 1]], tv[:, [1, 2]], tv[:, [2, 0]]))
    while True:
        m = np.minimum(lab[e[:, 0]], lab[e[:, 1]])
        new = lab.copy()
        np.minimum.at(new, e[:, 0], m)
        np.minimum.at(new, e[:, 1], m)
        new = new[new]
        if np.array_equal(new, lab):
            break
        lab = new
    _, comp = np.unique(lab, return_inverse=True)
    return comp


def rasterize(mesh, res):
    """Por texel (res x res): triângulo (-1 = vazio), posição 3D e normal interpoladas, osso dominante."""
    co, nrm, uv, tv, tl, vb = mesh['co'], mesh['nrm'], mesh['uv'], mesh['tv'], mesh['tl'], mesh['bone']
    tri = np.full((res, res), -1, np.int64)
    pos = np.zeros((res, res, 3), np.float32)
    nor = np.zeros((res, res, 3), np.float32)
    bone = np.full((res, res), -1, np.int64)
    pix = uv[tl] * res - .5  # (T, 3, 2): centro do texel = inteiro
    for i in range(len(tv)):
        p = pix[i]
        x0, y0 = np.floor(p.min(axis=0)).astype(int)
        x1, y1 = np.ceil(p.max(axis=0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, res - 1), min(y1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        (ax, ay), (bx, by), (cx, cy) = p
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / d
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / d
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-3) & (w1 >= -1e-3) & (w2 >= -1e-3)
        if not inside.any():
            continue
        yy, xx = ys[inside], xs[inside]
        ww = np.stack((w0[inside], w1[inside], w2[inside]), axis=1)
        vi = tv[i]
        tri[yy, xx] = i
        pos[yy, xx] = ww @ co[vi]
        nn = ww @ nrm[vi]
        nor[yy, xx] = nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
        b = vb[vi]
        bone[yy, xx] = b[np.argmax(ww, axis=1)]
    return dict(tri=tri, pos=pos, nor=nor, bone=bone, covered=tri >= 0)


def hsv(rgb):
    """HSV vetorizado (H em graus)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    d = mx - mn
    h = np.zeros_like(mx)
    m = d > 1e-6
    rm = m & (mx == r)
    gm = m & (mx == g) & ~rm
    bm = m & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0)
    return h * 60, s, mx


def luminance(rgb):
    return rgb[..., 0] * .2126 + rgb[..., 1] * .7152 + rgb[..., 2] * .0722


# ---------------------------------------------------------------------------------------
# Rótulos
# ---------------------------------------------------------------------------------------

def dilate(labels, covered, steps=10):
    """Leva os rótulos às bordas vazias das ilhas (o filtro da textura amostra alguns texels fora)."""
    out = labels.copy()
    known = covered.copy()
    for _ in range(steps):
        grow = np.zeros_like(known)
        val = out.copy()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            src = np.roll(np.roll(known, dy, 0), dx, 1)
            lab = np.roll(np.roll(out, dy, 0), dx, 1)
            new = src & ~known & ~grow
            val[new] = lab[new]
            grow |= new
        out, known = val, known | grow
    return out, known


def clean(labels, covered, names, passes=2):
    """Filtro de moda 3x3 dentro da área coberta: tira pontos soltos na fronteira entre regiões."""
    out = labels.copy()
    k = len(names)
    for _ in range(passes):
        votes = np.zeros(labels.shape + (k,), np.int16)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                lab = np.roll(np.roll(out, dy, 0), dx, 1)
                cov = np.roll(np.roll(covered, dy, 0), dx, 1)
                for i in range(k):
                    votes[..., i] += (lab == i) & cov
        best = np.argmax(votes, axis=-1)
        strong = np.take_along_axis(votes, best[..., None], -1)[..., 0] >= 5
        out = np.where(covered & strong, best, out)
    return out


def vertex_labels(mesh, raster, labels, nverts):
    """Rótulo por vértice: o mais frequente entre os texels dos triângulos que usam o vértice."""
    tri = raster['tri']
    m = tri >= 0
    t = tri[m]
    lab = labels[m]
    k = int(labels.max()) + 1
    tri_votes = np.zeros((len(mesh['tv']), k), np.int64)
    np.add.at(tri_votes, (t, lab), 1)
    vert_votes = np.zeros((nverts, k), np.int64)
    for c in range(3):
        np.add.at(vert_votes, mesh['tv'][:, c], tri_votes)
    return np.argmax(vert_votes, axis=1), vert_votes.sum(axis=1) > 0


# ---------------------------------------------------------------------------------------
# Recolorir
# ---------------------------------------------------------------------------------------

def srgb(h):
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)


def recolor(tex, mask, target, ref=None, contrast=1.0, keep=0.0):
    """Pinta ``mask`` com ``target`` (sRGB) mantendo sombras, dobras e traços do original: o novo texel é
    ``target * (L / L_ref) ** contrast``, onde L é a luminância do original e L_ref a mediana da região.
    ``keep`` (0..1) mistura um pouco da cor original de volta (variações sutis de matiz)."""
    if not mask.any():
        return
    lum = luminance(tex[mask])
    ref = float(np.median(lum)) if ref is None else ref
    ratio = np.clip(lum / max(ref, 1e-4), 0, 3) ** contrast
    # Ombro suave acima de 1 (realces não estouram para branco nas cores claras).
    ratio = np.where(ratio > 1, 1 + (1 - np.exp(-(ratio - 1) * 1.5)) / 1.5, ratio)
    col = target[None, :] * ratio[:, None]
    if keep:
        col = col * (1 - keep) + tex[mask] * keep
    tex[mask] = np.clip(col, 0, 1)


def masked_blur(arr, mask, radius):
    """Média de ``arr`` numa janela (2r+1)² contando só os texels de ``mask`` (imagem integral)."""
    def box(a):
        p = np.pad(a, ((radius + 1, radius), (radius + 1, radius)))
        c = p.cumsum(0).cumsum(1)
        k = 2 * radius + 1
        return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    m = mask.astype(np.float64)
    return (box(arr * m) / np.maximum(box(m), 1e-9)).astype(np.float32)


def recolor_smooth(tex, mask, target, radius=10, contrast=1.0):
    """Como ``recolor``, mas com a luminância borrada dentro da região: some com bordados e letreiros
    finos (o "血小板" do boné da plaqueta) e mantém só o sombreamento largo."""
    if not mask.any():
        return
    lum = masked_blur(luminance(tex), mask, radius)
    ref = float(np.median(lum[mask]))
    ratio = np.clip(lum[mask] / max(ref, 1e-4), 0, 3) ** contrast
    ratio = np.where(ratio > 1, 1 + (1 - np.exp(-(ratio - 1) * 1.5)) / 1.5, ratio)
    tex[mask] = np.clip(target[None, :] * ratio[:, None], 0, 1)


def fill_triangles(pts, tris, w, h, samples=3):
    """Cobertura (0..1) de triângulos 2D (``pts`` já em pixels, y para cima) numa grade h x w."""
    k = samples
    hi = np.zeros((h * k, w * k), np.float32)
    p = pts * k - .5
    for a, b, c in tris:
        (ax, ay), (bx, by), (cx, cy) = p[a], p[b], p[c]
        x0, x1 = int(max(0, np.floor(min(ax, bx, cx)))), int(min(w * k - 1, np.ceil(max(ax, bx, cx))))
        y0, y1 = int(max(0, np.floor(min(ay, by, cy)))), int(min(h * k - 1, np.ceil(max(ay, by, cy))))
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / d
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / d
        inside = (w0 >= 0) & (w1 >= 0) & (1 - w0 - w1 >= 0)
        hi[ys[inside], xs[inside]] = 1
    return hi.reshape(h, k, w, k).mean(axis=(1, 3))


def sample(grid, u, v):
    """Amostragem bilinear de ``grid`` (h, w) em u, v (0..1, v para cima); fora = 0."""
    h, w = grid.shape
    x = u * w - .5
    y = v * h - .5
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    out = np.zeros(u.shape, np.float32)
    for dy, wy in ((0, 1 - fy), (1, fy)):
        for dx, wx in ((0, 1 - fx), (1, fx)):
            xi, yi = x0 + dx, y0 + dy
            ok = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
            val = np.zeros(u.shape, np.float32)
            val[ok] = grid[yi[ok], xi[ok]]
            out += val * wx * wy
    return out


def flat(tex, mask, target, shade=None):
    """Cor chapada (sem detalhes do original), com sombreamento opcional (array por texel 0..1)."""
    if not mask.any():
        return
    col = np.broadcast_to(target, tex[mask].shape).copy()
    if shade is not None:
        col *= shade[mask][:, None]
    tex[mask] = col


def palette(n):
    rng = np.random.default_rng(3)
    base = [(0.9, 0.1, 0.1), (0.1, 0.8, 0.2), (0.15, 0.3, 0.95), (0.95, 0.85, 0.1), (0.9, 0.2, 0.9),
            (0.1, 0.85, 0.9), (1.0, 0.55, 0.1), (0.55, 0.35, 0.15), (1, 1, 1), (0.3, 0.3, 0.3),
            (0.6, 0.9, 0.5), (0.5, 0.5, 1.0), (1.0, 0.7, 0.8), (0.2, 0.5, 0.3)]
    while len(base) < n:
        base.append(tuple(rng.random(3)))
    return np.array(base[:n], np.float32)


def debug_image(labels, covered, names):
    pal = palette(len(names))
    img = np.zeros(labels.shape + (3,), np.float32)
    img[covered] = pal[labels[covered]]
    return img
