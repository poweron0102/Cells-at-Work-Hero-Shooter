"""Células figurantes derivadas dos modelos do Tripo: bases com esqueleto e "skins" (texturas recoloridas).

Uso (a partir da raiz do repositório):

    & 'C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe' --background --factory-startup `
        --python referencias\\scripts\\personagens\\cell_variants.py -- [--only cell_kid,red_blood_cell] [--labels]

Não há modelos novos do Tripo: cada base reaproveita a malha e o esqueleto de um modelo existente
(``tripo_characters.py``), muda a geometria quando preciso (cabelo comprido vira chanel, aba do boné vira
franja, pompom, óculos) e ganha os clipes CC0 do Mesh2Motion. A roupa e o cabelo de cada célula vêm da
textura: ``texel_regions.py`` descobre a posição 3D de cada texel, as regras de cada fonte separam as peças
(cabelo, boné, camiseta, bermuda...) e cada skin recolore as peças preservando sombras e traços do original.

Bases (``Assets/Characters3D/<base>.glb`` + ``.json``):

* ``cell_kid``       — criança da plaqueta, cabelo curto e boina com pompom: eritroblastos (boina vermelha,
  camisa branca com suspensórios, bermuda vermelha, meias brancas) e mielócitos (tudo branco, como os
  neutrófilos);
* ``cell_kid_bare``  — a mesma criança, maior e sem boné (a aba vira franja e a copa vira cabelo):
  timócitos (camiseta cinza, calça escura, botas) com cabelos variados e óculos opcionais;
* ``cell_male``      — o corpo da Célula B: hemácias homens (boné e jaqueta vermelhos) e células comuns
  (camiseta branca com "細胞", calça escura);
* ``red_blood_cell`` — a hemácia de ``tripo_characters.py`` (o GLB não muda; aqui só ganha skins):
  outras cores de cabelo e a célula comum mulher.

Skins: ``Assets/Characters3D/skins/<base>/<skin>.jpg`` e a lista em ``skins/<base>/skins.json`` (textura e
peças opcionais de cada skin). O jogo troca só a textura do corpo (``models.CharacterModel(base, skin)``),
então todas as skins de uma base dividem esqueleto e skinning. A skin padrão vai embutida no GLB.

``--labels`` grava em ``.scratch/characters/`` as regiões encontradas pintadas sobre cada fonte (para ajustar
as regras); a exportação grava também ``skins_<base>.png`` (folha de contato de todas as skins).
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import texel_regions as tr  # noqa: E402
import tripo_characters as tc  # noqa: E402
from tripo_characters import clip  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'Assets' / 'Characters3D'
SKINS = OUT / 'skins'
PREVIEW = ROOT / '.scratch' / 'characters'
# Fonte completa (com kanji) para o letreiro "細胞"; a de Assets/fonts é um subconjunto do jogo.
FONT = ROOT / 'referencias' / 'fontes' / 'MPLUSRounded1c-Bold.ttf'
RES = 2048  # textura das skins (o original do Tripo tem 4096)
QUALITY = 88


# ---------------------------------------------------------------------------------------
# Texels de uma fonte
# ---------------------------------------------------------------------------------------

class Texels:
    """Texels de uma malha: cor sRGB, HSV, posição (z normalizado pela altura), normal, osso e peça."""

    def __init__(self, body, image, height, res=RES):
        self.res = res
        self.tex = tr.image_array(image, res)
        self.mesh = tr.mesh_arrays(body)
        r = tr.rasterize(self.mesh, res)
        self.raster = r
        self.covered = r['covered']
        self.height = height
        self._set_geometry(r['pos'], r['nor'], r['bone'])
        self.h, self.s, self.v = tr.hsv(self.tex)
        self.bone_names = self.mesh['bone_names']
        # Peças soltas da malha (o Tripo entrega boné, mechas e roupa como ilhas): rótulo por peça.
        self.vcomp = tr.components(self.mesh)
        cov = self.covered
        self.comp = np.full(cov.shape, -1, np.int64)
        self.comp[cov] = self.vcomp[self.mesh['tv'][r['tri'][cov], 0]]
        nc = int(self.vcomp.max()) + 1
        zmin = np.full(nc, np.inf)
        np.minimum.at(zmin, self.vcomp, self.mesh['co'][:, 2])
        self.comp_zmin = zmin / height
        c = self.comp[cov]
        count = np.maximum(np.bincount(c, minlength=nc), 1)
        self.comp_v = np.bincount(c, weights=self.v[cov], minlength=nc) / count
        self.comp_s = np.bincount(c, weights=self.s[cov], minlength=nc) / count

    def _set_geometry(self, pos, nor, bone):
        self.pos, self.nor, self.bone_index = pos, nor, bone
        self.x, self.y, self.z = pos[..., 0], pos[..., 1], pos[..., 2] / self.height
        self.bone = {n: (bone == i) for i, n in enumerate(self.mesh['bone_names'])}

    def extend(self, steps):
        """Leva posição, normal e osso aos texels da margem das ilhas (onde os rótulos foram dilatados)."""
        shape = self.covered.shape
        idx = np.where(self.covered, np.arange(self.covered.size).reshape(shape), 0)
        idx, known = tr.dilate(idx, self.covered, steps)
        flat = idx.ravel()
        pos = self.pos.reshape(-1, 3)[flat].reshape(self.pos.shape)
        nor = self.nor.reshape(-1, 3)[flat].reshape(self.nor.shape)
        bone = self.bone_index.ravel()[flat].reshape(shape)
        self._set_geometry(pos, nor, bone)
        return known

    def bones(self, *prefixes):
        out = np.zeros_like(self.covered)
        for name, m in self.bone.items():
            if name.startswith(prefixes):
                out |= m
        return out

    def hue(self, lo, hi):
        h = self.h
        return (h >= lo) & (h <= hi) if lo <= hi else (h >= lo) | (h <= hi)

    def comps(self, keep):
        """Texels das peças em que ``keep`` (por peça) é verdadeiro."""
        out = np.zeros_like(self.covered)
        m = self.comp >= 0
        out[m] = keep[self.comp[m]]
        return out

    def comp_frac(self, mask):
        """Fração dos texels de cada peça que caem em ``mask``."""
        m = self.comp >= 0
        nc = len(self.comp_v)
        total = np.maximum(np.bincount(self.comp[m], minlength=nc), 1)
        return np.bincount(self.comp[m], weights=mask[m].astype(np.float64), minlength=nc) / total


# ---------------------------------------------------------------------------------------
# Regiões de cada fonte (texels classificados por cor + posição)
# ---------------------------------------------------------------------------------------

def kid_regions(t):
    """Plaqueta: cabelo dourado, pele, camiseta azul, bermuda creme, boné branco, botas, meias brancas."""
    names = ['other', 'skin', 'hair', 'shirt', 'shorts', 'cap', 'boots', 'socks', 'eyes']
    lab = np.zeros(t.covered.shape, np.int64)
    cov, s, v, z = t.covered, t.s, t.v, t.z
    head = z > .76
    hair = t.hue(26, 50) & (s > .33) & (v > .35)
    skin = t.hue(5, 40) & (s > .1) & (s <= .35) & (v > .78) & ~hair
    shirt = t.hue(165, 225) & (s > .12)
    light = (s < .2) & (v > .55) & ~skin
    dark = (v < .55) & (s < .25)
    lab[cov & skin] = 1
    lab[cov & hair] = 2
    lab[cov & shirt] = 3
    lab[cov & light & (z > .26) & (z < .6)] = 4
    lab[cov & skin & (z > .47) & (z < .62)] = 4  # cós creme da bermuda (mesma cor da pele)
    lab[cov & skin & t.bones('hips', 'spine') & (z > .42)] = 4  # barriga que aparece entre camisa e bermuda
    lab[cov & light & head & (z > .86)] = 5
    lab[cov & (light | dark) & (z <= .26)] = 6
    lab[cov & light & (z > .2) & (z <= .3)] = 7
    lab[cov & dark & head] = 8
    # Boné por peça inteira: o letreiro "血小板" (traços escuros) também é boné.
    cap = t.comps((t.comp_frac(cov & light & (z > .86)) > .5) & (t.comp_zmin > .84))
    lab[cov & cap] = 5
    return names, lab


def rbc_regions(t):
    """Hemácia: jaqueta, cabelo e boné vermelhos, aba preta, camiseta preta, short jeans, cinto vermelho,
    luvas brancas, meias pretas, tênis vermelhos. Boné, aba e broche saem por peça da malha (o vermelho do
    boné e o do cabelo são o mesmo)."""
    names = ['other', 'skin', 'hair', 'cap', 'visor', 'jacket', 'tee', 'shorts', 'belt', 'gloves', 'socks',
             'shoes', 'eyes', 'button']
    lab = np.zeros(t.covered.shape, np.int64)
    cov, s, v, z = t.covered, t.s, t.v, t.z
    red = t.hue(335, 25) & (s > .42)
    skin = t.hue(5, 40) & (s > .08) & (s <= .4) & (v > .7) & ~red
    dark = (v < .42) & ~red
    denim = t.hue(170, 225) & (s > .12)
    white = (s < .12) & (v > .72)
    head = t.bones('head') | (z > .86)
    hands = t.bones('hand', 'thumb', 'index', 'middle', 'ring', 'pinky')
    cap = t.comps((t.comp_zmin > .895) & (t.comp_v > .7) & (t.comp_s > .4))
    button = t.comps((t.comp_zmin > .94) & (t.comp_v > .7) & (t.comp_s < .2))
    visor = t.comps((t.comp_zmin > .9) & (t.comp_v < .32))
    lab[cov & skin] = 1
    lab[cov & red & head] = 2
    lab[cov & red & ~head] = 5
    lab[cov & red & ~head & (z > .54) & (z < .59) & t.bones('hips', 'spine')] = 8
    lab[cov & dark & ~head & (z > .5)] = 6
    # Camiseta preta: peças escuras do tronco inteiras (os reflexos avermelhados dela escapam da cor).
    lab[cov & t.comps((t.comp_v < .38) & (t.comp_zmin > .5) & (t.comp_zmin < .8)) & ~skin & ~head] = 6
    lab[cov & denim & (z < .57)] = 7
    lab[cov & denim & (z >= .57) & ~head] = 6  # reflexos azulados da camiseta preta
    lab[cov & white & hands] = 9
    lab[cov & dark & (z < .22)] = 10
    lab[cov & red & (z < .12)] = 11
    lab[cov & dark & head & (z <= .9)] = 12
    lab[cov & cap] = 3
    lab[cov & visor] = 4
    lab[cov & button] = 13
    return names, lab


def male_regions(t):
    """Célula B: jaqueta, calça e boné azuis, cabelo castanho, pele, luvas cinza, punhos dobrados
    azul-claro (mangas e barras), distintivo no braço, tênis brancos."""
    names = ['other', 'skin', 'hair', 'cap', 'top', 'pants', 'cuffs', 'pcuffs', 'gloves', 'shoes', 'eyes',
             'badge']
    lab = np.zeros(t.covered.shape, np.int64)
    cov, s, v, z = t.covered, t.s, t.v, t.z
    blue = t.hue(195, 235) & (s > .32)
    pale = t.hue(195, 235) & (s > .1) & (s <= .32)
    skin = t.hue(5, 40) & (s > .08) & (s <= .36) & (v > .6)
    brown = t.hue(0, 40) & (s > .3) & (v < .45)
    grey = (s < .1) & (v > .3) & (v < .65)
    white = (s < .1) & (v >= .65)
    head_bone = t.bones('head')
    head = head_bone | (z > .88)
    hands = t.bones('hand', 'thumb', 'index', 'middle', 'ring', 'pinky')
    cap = (blue | pale) & head_bone & (z > .84)
    waist = .545
    lab[cov & skin] = 1
    lab[cov & brown & head] = 2
    lab[cov & blue & (z >= waist)] = 4
    lab[cov & blue & (z < waist)] = 5
    lab[cov & pale & (z >= waist)] = 6
    lab[cov & pale & (z < waist)] = 7
    lab[cov & cap] = 3
    lab[cov & grey & hands] = 8
    # Distintivo no ombro esquerdo (com a borda clara).
    ax = np.abs(t.x)
    lab[cov & ~skin & ~blue & (s > .1) & (ax > .18) & (ax < .31) & (z > .74)] = 11
    lab[cov & ~skin & (z < .1)] = 9
    lab[cov & (grey | white) & head & (z <= .9) & ~cap] = 10
    return names, lab


SOURCES = {
    'platelet': dict(file='plaqueta.glb', regions=kid_regions, height=1.32),
    'red_blood_cell': dict(file='globulo vermelho.glb', regions=rbc_regions, height=1.78),
    'b_cell': dict(file='linfocito b.glb', regions=male_regions, height=1.88),
}


def load_source(source, height, key=None):
    spec = dict(file=SOURCES[source]['file'], height=height)
    rig, body = tc.import_model(key or source, spec)
    image = next(i for i in bpy.data.images if i.size[0] > 0)
    return rig, body, image


def classify(source, body, image, height):
    t = Texels(body, image, height)
    names, lab = SOURCES[source]['regions'](t)
    lab = tr.clean(lab, t.covered, names)
    lab, known = tr.dilate(lab, t.covered, 12)
    t.extend(12)
    return t, names, lab, known


# ---------------------------------------------------------------------------------------
# Skins
# ---------------------------------------------------------------------------------------

def text_mask(text, px_h=128):
    """Letreiro rasterizado (cobertura 0..1, linha 0 = baixo) com a fonte do jogo; devolve (grade, largura/altura)."""
    font = bpy.data.fonts.load(str(FONT), check_existing=True)
    cu = bpy.data.curves.new('_letreiro', 'FONT')
    cu.body = text
    cu.font = font
    cu.fill_mode = 'BOTH'
    obj = bpy.data.objects.new('_letreiro', cu)
    bpy.context.scene.collection.objects.link(obj)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    me.calc_loop_triangles()
    co = np.array([v.co[:2] for v in me.vertices], np.float64)
    tris = np.array([lt.vertices[:] for lt in me.loop_triangles], np.int64)
    ev.to_mesh_clear()
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.curves.remove(cu)
    lo, hi = co.min(0), co.max(0)
    size = hi - lo
    h = px_h
    w = int(round(h * size[0] / size[1]))
    pts = (co - lo) / size * np.array([w, h])
    return tr.fill_triangles(pts, tris, w, h), size[0] / size[1]


class Painter:
    """Pinta uma skin a partir da textura original e dos rótulos."""

    def __init__(self, t, names, lab, known):
        self.t, self.names, self.lab, self.known = t, names, lab, known
        self.tex = t.tex.copy()
        skin = self.mask('skin') & t.covered
        self.skin_color = np.median(t.tex[skin], axis=0) if skin.any() else tr.srgb('#f2cdb4')

    def mask(self, *regions):
        m = np.zeros_like(self.known)
        for r in regions:
            m |= self.known & (self.lab == self.names.index(r))
        return m

    def paint(self, mask, color, smooth=0, contrast=1.0):
        target = self.skin_color if color == 'skin' else tr.srgb(color)
        if smooth:
            tr.recolor_smooth(self.tex, mask, target, smooth, contrast)
        else:
            tr.recolor(self.tex, mask, target, contrast=contrast)

    def apply(self, recipe):
        """``recipe``: lista de (regiões, cor[, suavização]) ou funções ``f(painter)``."""
        for step in recipe:
            if callable(step):
                step(self)
                continue
            regions, color = step[0], step[1]
            smooth = step[2] if len(step) > 2 else 0
            self.paint(self.mask(*regions.split()), color, smooth)
        return self.tex

    def decal(self, region, text, center, width, color, front=True):
        """Letreiro projetado na frente (ou nas costas) da peça: ``center`` = (x, z normalizado)."""
        grid, aspect = text_mask(text)
        t = self.t
        facing = t.nor[..., 1] < -.3 if front else t.nor[..., 1] > .3
        m = self.mask(region) & facing
        height = width / aspect
        cx, cz = center
        x = t.x[m] if front else -t.x[m]
        u = (x - (cx - width / 2)) / width
        v = (t.z[m] * t.height - (cz * t.height - height / 2)) / height
        a = tr.sample(grid, u, v)[:, None]
        self.tex[m] = self.tex[m] * (1 - a) + tr.srgb(color)[None, :] * a


def kid_scale(t):
    return t.height / 1.32


def suspenders(color):
    """Suspensórios (faixas verticais na frente e nas costas da camisa) dos eritroblastos."""
    def step(p):
        t, k = p.t, kid_scale(p.t)
        band = np.abs(np.abs(t.x) - .056 * k) < .017 * k
        p.paint(p.mask('shirt') & band & (np.abs(t.x) < .1 * k), color)
    return step


def split_boots(shoe, sock):
    """Botas da plaqueta: pé vira sapato, cano vira meia."""
    def step(p):
        boots = p.mask('boots')
        low = p.t.z < .07
        p.paint(boots & low, shoe)
        p.paint((boots & ~low) | p.mask('socks'), sock, 4)
    return step


def legs(color):
    """Pernas de fora viram calça comprida (timócitos)."""
    def step(p):
        m = p.mask('skin') & p.t.bones('thigh', 'shin', 'foot') & (p.t.z < .42)
        p.paint(m | p.mask('socks'), color)
    return step


def decal(region, center, width, color='#2a2a2e'):
    def step(p):
        p.decal(region, '細胞', center, width, color)
    return step


def erythroblast(hair):
    return [('hair', hair), ('cap', '#d3322b', 24), ('shirt', '#f4f2ed'), suspenders('#d0352e'),
            ('shorts', '#d0352e'), split_boots('#c22e29', '#f4f2ed')]


def thymocyte(hair):
    # A copa do boné vira cabelo: borrada e com menos contraste (some com a costura e a fivela).
    return [('hair', hair), lambda p: p.paint(p.mask('cap'), hair, 40, .5), ('shirt', '#6b6e76'), ('shorts', '#2c303c'), legs('#2c303c'),
            ('boots', '#28282d')]


def rbc_male(hair):
    return [('hair', hair), ('cap', '#cc2f29', 6), ('top badge', '#c6352d'), ('cuffs', '#d4473c'),
            ('pants pcuffs', '#2a2c35'), ('shoes', '#2e2e34'), ('gloves', '#ecebe7')]


def general_male(hair, cap, pants, shoes):
    return [('hair', hair), ('cap', cap, 6), ('top badge cuffs', '#f2f1ec', 3), ('pants pcuffs', pants),
            ('shoes', shoes), ('gloves', 'skin'), decal('top', (0.0, .705), .19)]


# Skins de cada base: receita, peças opcionais à mostra e o tipo de célula (para o jogo escolher).
SKIN_SPECS = {
    'cell_kid': {
        'erythroblast_a': dict(cell='erythroblast', parts=['pompom'], recipe=erythroblast('#c98f52')),
        'erythroblast_b': dict(cell='erythroblast', parts=['pompom'], recipe=erythroblast('#7a4a2c')),
        'erythroblast_c': dict(cell='erythroblast', parts=['pompom'], recipe=erythroblast('#e0bd7a')),
        'myelocyte': dict(cell='myelocyte', parts=[], recipe=[
            ('hair', '#efece6'), ('cap', '#f3f2ee', 24), ('shirt shorts', '#f5f4f0'),
            split_boots('#d9d9d5', '#f5f4f0')]),
    },
    'cell_kid_bare': {
        'thymocyte_a': dict(cell='thymocyte', parts=[], recipe=thymocyte('#e6c23c')),
        'thymocyte_b': dict(cell='thymocyte', parts=['glasses'], recipe=thymocyte('#5a3a28')),
        'thymocyte_c': dict(cell='thymocyte', parts=[], recipe=thymocyte('#231e1f')),
    },
    'cell_male': {
        'rbc_male_a': dict(cell='red_blood_cell', parts=[], recipe=rbc_male('#5b3626')),
        'rbc_male_b': dict(cell='red_blood_cell', parts=[], recipe=rbc_male('#231d1d')),
        'general_male_a': dict(cell='general', parts=[], recipe=general_male('#3d2b22', '#4f6b4b', '#25252b',
                                                                              '#e9e9e6')),
        'general_male_b': dict(cell='general', parts=[], recipe=general_male('#1f1b1c', '#7b8190', '#2e3646',
                                                                              '#35353b')),
    },
    'red_blood_cell': {
        'rbc_brown': dict(cell='red_blood_cell', parts=[], recipe=[('hair', '#6a3b27')]),
        'rbc_black': dict(cell='red_blood_cell', parts=[], recipe=[('hair', '#2a2327')]),
        'rbc_chestnut': dict(cell='red_blood_cell', parts=[], recipe=[('hair', '#93492c')]),
        'general_female': dict(cell='general', parts=[], recipe=[
            ('hair', '#4a3226'), ('cap', '#e0d3b8', 6), ('jacket', '#c9b48a'), ('tee', '#f3f2ee', 4),
            ('belt', '#6a4a32'), ('gloves', 'skin'), ('socks', '#f1f0ec'), ('shoes', '#eeeeea'),
            decal('tee', (0.0, .69), .08)]),
    },
}


def paint_skins(base, t, names, lab, known):
    """Gera as texturas (JPEG) e ``skins.json`` da base; devolve {skin: textura}."""
    folder = SKINS / base
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    listing = {}
    for name, spec in SKIN_SPECS[base].items():
        tex = Painter(t, names, lab, known).apply(spec['recipe'])
        write_image(folder / f'{name}.jpg', tex, 'JPEG', QUALITY)
        out[name] = tex
        listing[name] = dict(texture=f'{name}.jpg', cell=spec['cell'], parts=spec['parts'])
        print(f'    skin {name}', flush=True)
    default = BASES[base].get('default')
    meta = dict(base=base, default=default, optional=list(BASES[base].get('accessories', ())), skins=listing,
                source='referencias/scripts/personagens/cell_variants.py')
    (folder / 'skins.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return out


# ---------------------------------------------------------------------------------------
# Geometria das bases
# ---------------------------------------------------------------------------------------

def part_of_vertex(t, names, lab):
    """Rótulo de cada vértice pela maioria da sua peça (ilha da malha)."""
    n = len(t.mesh['co'])
    vlab, has = tr.vertex_labels(t.mesh, t.raster, lab, n)
    comp = t.vcomp
    votes = np.zeros((int(comp.max()) + 1, len(names)), np.int64)
    np.add.at(votes, (comp[has], vlab[has]), 1)
    return votes.argmax(1)[comp]


def kid_edit(spec, t, names, lab, rig, body):
    """Cabelo comprido da plaqueta vira chanel (acima do queixo, preso à cabeça) e o boné vira boina
    (aba recolhida, copa estufada) ou cabelo curto (sem boné)."""
    part = part_of_vertex(t, names, lab)
    hair = part == names.index('hair')
    cap = part == names.index('cap')
    H, k = spec['height'], spec['height'] / 1.32
    co = t.mesh['co'].copy()
    z = co[:, 2] / H
    # Eixo da cabeça (planta) e raio do chanel na altura do queixo.
    axis = np.array([0.0, .012 * k])
    cut, bob = .80, .118 * k
    low = hair & (z < cut)
    fall = np.clip((cut - z[low]) / .1, 0, 1)  # 0 no corte .. 1 dez por cento da altura abaixo
    co[low, 2] = (cut - (cut - z[low]) * .22) * H
    # Mechas que desciam até os ombros voltam para junto da cabeça (sem abrir em abajur).
    rad = co[low, :2] - axis
    r = np.linalg.norm(rad, axis=1)
    tight = bob + np.maximum(r - bob, 0) * (1 - .8 * fall)
    co[low, :2] = axis + rad * (np.minimum(r, tight) / np.maximum(r, 1e-6))[:, None]
    # Nuca: a ponta do chanel afina em direção ao pescoço.
    depth = (cut - z[low]) / max(1e-6, cut - z[low].min())
    co[low, :2] = axis + (co[low, :2] - axis) * (1 - .3 * depth)[:, None]
    front = -.122 * k
    visor = cap & (co[:, 1] < front)
    d = front - co[visor, 1]
    if spec['cap'] == 'beret':
        co[visor, 1] = front - d * .1
        # Boina: copa estufada para os lados e achatada em cima.
        crown = cap & ~visor
        zc = co[crown, 2] / H
        lo_z, hi_z = .9, zc.max()
        rel = np.clip((zc - lo_z) / (hi_z - lo_z), 0, 1)
        puff = 1 + .17 * np.sin(np.pi * np.minimum(rel * 1.25, 1)) ** .8
        rad = co[crown, :2] - axis
        co[crown, :2] = axis + rad * puff[:, None]
        co[crown, 2] -= (rel ** 2) * .018 * k
    else:
        # Sem boné: copa e aba vão para a superfície de uma elipsoide justa na cabeça (corte tigela, com a
        # aba virando franja acima dos olhos).
        center = np.array([0.0, .004 * k, .872 * H])
        radii = np.array([.106 * k, .117 * k, .112 * H])
        rel = co[cap] - center
        f = 1 / np.sqrt(((rel / radii) ** 2).sum(axis=1))
        co[cap] = center + rel * f[:, None]
        # O cabelo que saía de baixo da aba encosta na elipsoide (sem degrau entre a copa e as mechas).
        top = hair & (co[:, 2] > .78 * H)
        rel = co[top] - center
        f = 1 / np.sqrt(((rel / (radii * 1.03)) ** 2).sum(axis=1))
        w = np.clip((co[top, 2] / H - .78) / .085, 0, 1)
        w = w * w * (3 - 2 * w)
        co[top] = center + rel * (1 - w * np.clip(1 - f, 0, None))[:, None]
    inv = np.array(body.matrix_world.inverted())
    local = co @ inv[:3, :3].T + inv[:3, 3]
    body.data.vertices.foreach_set('co', local.astype(np.float32).ravel())
    body.data.update()
    idx = np.nonzero(hair)[0].tolist()
    for group in body.vertex_groups:
        group.remove(idx)
    body.vertex_groups['head'].add(idx, 1.0, 'REPLACE')
    top = co[cap][np.argmax(co[cap, 2])]
    print(f'    cabelo: {int(low.sum())} vértices encurtados; aba: {int(visor.sum())} vértices', flush=True)
    return dict(cap_top=Vector(top))


def accessory(rig, collection, key, name, verts, faces, color, bone='head'):
    """Malha extra presa a um osso, cor no vértice (sem textura, como a caixa da hemácia)."""
    mesh = bpy.data.meshes.new(f'{key}.{name}')
    mesh.from_pydata([tuple(v) for v in verts], [], faces)
    mesh.validate()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = True
    colors = mesh.color_attributes.new('Base', 'BYTE_COLOR', 'CORNER')
    # A cor do atributo é linear e o COLOR_0 chega ao jogo codificado em sRGB: grava o linear da cor pedida.
    c = tr.srgb(color).astype(np.float64)
    rgb = tuple(np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)) + (1.0,)
    for item in colors.data:
        item.color = rgb
    mesh.color_attributes.active_color = colors
    material = bpy.data.materials.new(f'{key}_{name}')
    # Só para as folhas de contato (o jogo usa COLOR_0 direto).
    material.use_nodes = True
    nodes = material.node_tree.nodes
    attr = nodes.new('ShaderNodeVertexColor')
    attr.layer_name = 'Base'
    material.node_tree.links.new(attr.outputs['Color'], nodes['Principled BSDF'].inputs['Base Color'])
    mesh.materials.append(material)
    obj = bpy.data.objects.new(f'{key}.{name}', mesh)
    collection.objects.link(obj)
    obj.parent = rig
    obj.vertex_groups.new(name=bone).add(range(len(verts)), 1.0, 'REPLACE')
    obj.modifiers.new('Armature', 'ARMATURE').object = rig
    return obj


def sphere(center, radius, rings=8, segments=14, squash=1.0):
    verts, faces = [], []
    for i in range(1, rings):
        a = math.pi * i / rings
        for j in range(segments):
            b = math.tau * j / segments
            # Pompom de lã: borda levemente ondulada.
            r = radius * (1 + .06 * math.sin(5 * b + 3 * a))
            verts.append(center + Vector((r * math.sin(a) * math.cos(b), r * math.sin(a) * math.sin(b),
                                          radius * squash * math.cos(a))))
    top, bottom = len(verts), len(verts) + 1
    verts += [center + Vector((0, 0, radius * squash)), center - Vector((0, 0, radius * squash))]
    for i in range(rings - 2):
        for j in range(segments):
            a, b = i * segments + j, i * segments + (j + 1) % segments
            faces.append((a, b, b + segments, a + segments))
    for j in range(segments):
        faces.append((top, (j + 1) % segments, j))
        last = (rings - 2) * segments
        faces.append((bottom, last + j, last + (j + 1) % segments))
    return verts, faces


def torus(center, radius, tube, segments=18, sides=5):
    """Aro no plano XZ (de frente para -Y)."""
    verts, faces = [], []
    for i in range(segments):
        a = math.tau * i / segments
        ring = Vector((math.cos(a), 0, math.sin(a)))
        for j in range(sides):
            b = math.tau * j / sides
            off = ring * (radius + tube * math.cos(b)) + Vector((0, tube * math.sin(b), 0))
            verts.append(center + off)
    for i in range(segments):
        for j in range(sides):
            a = i * sides + j
            b = i * sides + (j + 1) % sides
            c = ((i + 1) % segments) * sides + (j + 1) % sides
            d = ((i + 1) % segments) * sides + j
            faces.append((a, b, c, d))
    return verts, faces


def bar(p0, p1, r):
    """Haste de seção quadrada entre dois pontos."""
    axis = (p1 - p0).normalized()
    side = axis.cross(Vector((0, 0, 1)))
    if side.length < 1e-4:
        side = axis.cross(Vector((1, 0, 0)))
    side.normalize()
    up = side.cross(axis).normalized()
    corners = [side * r + up * r, -side * r + up * r, -side * r - up * r, side * r - up * r]
    verts = [p0 + c for c in corners] + [p1 + c for c in corners]
    faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (3, 2, 1, 0), (4, 5, 6, 7)]
    return verts, faces


def merge(*pieces):
    verts, faces = [], []
    for v, f in pieces:
        base = len(verts)
        verts += v
        faces += [tuple(i + base for i in face) for face in f]
    return verts, faces


def build_pompom(rig, collection, key, info, height):
    r = .045 * height / 1.28
    center = info['cap_top'] + Vector((0, 0, r * .55))
    return accessory(rig, collection, key, 'pompom', *sphere(center, r, squash=.9), '#d63a31')


def build_glasses(rig, collection, key, info, height):
    k = height / 1.32
    radius, tube = .024 * k, .0035 * k
    y = -.113 * k
    z = .888 * height
    pieces = []
    for side in (1, -1):
        c = Vector((side * .047 * k, y, z))
        pieces.append(torus(c, radius, tube))
        outer = c + Vector((side * (radius + tube * .5), 0, .004 * k))
        pieces.append(bar(outer, Vector((side * .085 * k, .02 * k, z + .006 * k)), tube * .8))
    pieces.append(bar(Vector((-.047 * k + radius, y, z + .004 * k)), Vector((.047 * k - radius, y, z + .004 * k)),
                      tube * .8))
    return accessory(rig, collection, key, 'glasses', *merge(*pieces), '#2b2b31')


def place_box(spec, body, rig):
    """Caixa da camada Carry na proporção do corpo: largura/altura escalam com a altura e a caixa encosta
    na barriga (frente do corpo na altura da caixa, em repouso)."""
    k = spec['height'] / 1.78
    size = Vector((.30, .22, .20)) * (k ** .7)
    zc = 1.045 * k
    co = np.array([body.matrix_world @ v.co for v in body.data.vertices])
    band = (np.abs(co[:, 2] - zc) < .05 * k) & (np.abs(co[:, 0]) < .1 * k)
    belly = co[band, 1].min()
    hips = rig.data.bones['hips'].head_local.y
    tc.BOX_SIZE = size
    tc.BOX_CENTER = Vector((-.035 * k, belly - hips - size.y / 2 - .012, zc))


KID_CLIPS = {'Idle': clip('idle-a', loop=True, life=1.2),
             'Walk': clip('walk-happy', loop=True),
             'Run': clip('run-female', loop=True),
             'Carry': clip('idle-a', loop=True, layer='arms', life=1.2),
             'Wave': clip('greeting', 1.0, 3.4, loop=True, layer='upper', close=.25)}
MALE_CLIPS = {'Idle': clip('idle-a', loop=True, life=.8),
              'Walk': clip('walk', loop=True),
              'Run': clip('jog', loop=True),
              'Carry': clip('idle-a', loop=True, layer='arms', life=.8),
              'Wave': clip('greeting', 1.0, 3.4, loop=True, layer='upper', close=.25)}

BASES = {
    'cell_kid': dict(source='platelet', height=1.28, edit=kid_edit, cap='beret', accessories=('pompom',),
                     clips=KID_CLIPS, default='erythroblast_a'),
    'cell_kid_bare': dict(source='platelet', height=1.45, edit=kid_edit, cap='hair', accessories=('glasses',),
                          clips=KID_CLIPS, default='thymocyte_a'),
    'cell_male': dict(source='b_cell', height=1.80, clips=MALE_CLIPS, default='rbc_male_a'),
    # GLB da hemácia é o de tripo_characters.py: aqui só as skins (o Idle serve à folha de contato).
    'red_blood_cell': dict(source='red_blood_cell', height=1.78, export=False, default=None,
                           clips={'Idle': clip('idle-a', loop=True, life=1.0)}),
}
BUILDERS = {'pompom': build_pompom, 'glasses': build_glasses}


def set_body_image(body, path):
    """A skin padrão vira a imagem do material (o exportador embute o JPEG)."""
    img = bpy.data.images.load(str(path))
    for slot in body.material_slots:
        for node in slot.material.node_tree.nodes:
            if node.type == 'TEX_IMAGE':
                node.image = img
    return img


def build_base(base):
    spec = BASES[base]
    source = spec['source']
    print(f'== {base} ({source})', flush=True)
    rig, body, image = load_source(source, spec['height'], key=base)
    t, names, lab, known = classify(source, body, image, spec['height'])
    skins = paint_skins(base, t, names, lab, known)
    info = spec['edit'](spec, t, names, lab, rig, body) if spec.get('edit') else {}
    collection = body.users_collection[0]
    extras = {name: BUILDERS[name](rig, collection, base, info, spec['height'])
              for name in spec.get('accessories', ())}
    clips = {name: tc.retarget(rig, c) for name, c in spec['clips'].items()}
    strides = {}
    for name in tc.LOCOMOTION:
        if name in clips:
            clips[name], strides[name] = tc.align_cycle(clips[name])
    meshes = [body, *extras.values()]
    if 'Carry' in clips:
        place_box(spec, body, rig)
        meshes.append(tc.build_box(rig, collection, clips, base))
    for name, frames in clips.items():
        tc.bake(rig, name, frames)
    rig.animation_data.action = bpy.data.actions['Idle']
    if spec.get('export', True):
        set_body_image(body, SKINS / base / f'{spec["default"]}.jpg')
        tc.export(base, spec, rig, meshes, strides, None)
        path = OUT / f'{base}.json'
        meta = json.loads(path.read_text(encoding='utf-8'))
        meta['source'] = (f'Tripo ({SOURCES[source]["file"]}) + Mesh2Motion (CC0), '
                          'referencias/scripts/personagens/cell_variants.py')
        meta['skin'] = spec['default']
        for part in meta['parts']:
            if part['name'] in extras:
                part['optional'] = True
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        image = next(i for i in bpy.data.images if i.size[0] > 0 and i.filepath.endswith('.jpg'))
    box = bpy.data.objects.get(f'{base}.box')
    if box is not None:
        box.hide_render = True
    contact_sheet(base, rig, image, skins, extras, spec['height'])


# ---------------------------------------------------------------------------------------
# Folhas de contato
# ---------------------------------------------------------------------------------------

def _camera():
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('fundo')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (.32, .32, .34, 1)
    cam = bpy.data.objects.get('folha.cam')
    if cam is None:
        sun = bpy.data.objects.new('folha.sol', bpy.data.lights.new('folha.sol', 'SUN'))
        scene.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(40), 0, math.radians(25))
        sun.data.energy = 3.0
        cam = bpy.data.objects.new('folha.cam', bpy.data.cameras.new('folha.cam'))
        scene.collection.objects.link(cam)
        cam.data.type = 'ORTHO'
        cam.data.sensor_fit = 'VERTICAL'
        cam.rotation_euler = (math.radians(90), 0, 0)
    scene.camera = cam
    return scene, cam


def render_row(rig, angles, zlo, zhi, px=420, aspect=.62):
    """Uma linha de quadros do personagem (girado em torno de Z) recortando a faixa zlo..zhi."""
    scene, cam = _camera()
    tiles = []
    path = PREVIEW / '_tmp.png'
    for ang in angles:
        rig.rotation_mode = 'XYZ'
        rig.rotation_euler.z = math.radians(ang)
        cam.data.ortho_scale = zhi - zlo
        scene.render.resolution_y = px
        scene.render.resolution_x = int(px * aspect)
        cam.location = (0, -10, (zlo + zhi) / 2)
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(str(path))
        a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
        img.pixels.foreach_get(a)
        tiles.append(a.reshape(img.size[1], img.size[0], 4))
        bpy.data.images.remove(img)
    rig.rotation_euler.z = 0
    path.unlink(missing_ok=True)
    return np.concatenate(tiles, axis=1)


def save_sheet(path, rows):
    w = max(r.shape[1] for r in rows)
    rows = [np.pad(r, ((0, 0), (0, w - r.shape[1]), (0, 0)), constant_values=.3) for r in rows]
    sheet = np.concatenate(rows[::-1], axis=0)
    write_image(path, sheet)


def write_image(path, rgba, fmt='PNG', quality=90):
    """Grava um array (H, W, 3|4) em sRGB (linha 0 = baixo, como no Blender)."""
    h, w = rgba.shape[:2]
    if rgba.shape[2] == 3:
        rgba = np.concatenate((rgba, np.ones((h, w, 1), np.float32)), axis=2)
    img = bpy.data.images.new('_saida', w, h, alpha=False)
    img.pixels.foreach_set(np.ascontiguousarray(rgba, np.float32).ravel())
    img.filepath_raw = str(path)
    img.file_format = fmt
    scene = bpy.context.scene
    if fmt == 'JPEG':
        # save_render aplica a gestão de cor da cena: "Standard" grava os texels sem tone mapping.
        view = scene.view_settings
        saved = view.view_transform, view.look, view.exposure, view.gamma
        view.view_transform, view.look, view.exposure, view.gamma = 'Standard', 'None', 0.0, 1.0
        settings = scene.render.image_settings
        settings.file_format = 'JPEG'
        settings.color_mode = 'RGB'
        settings.quality = quality
        img.save_render(str(path), scene=scene)
        settings.file_format = 'PNG'
        view.view_transform, view.look, view.exposure, view.gamma = saved
    else:
        img.save()
    bpy.data.images.remove(img)


def set_texture(image, rgb):
    """Troca os pixels da imagem do material (mesmo tamanho do array)."""
    h, w = rgb.shape[:2]
    if tuple(image.size) != (w, h):
        image.scale(w, h)
    a = np.concatenate((rgb, np.ones((h, w, 1), np.float32)), axis=2)
    image.pixels.foreach_set(np.ascontiguousarray(a, np.float32).ravel())
    image.update()


def contact_sheet(base, rig, image, skins, extras, height):
    """Todas as skins da base no Idle: frente e costas (corpo inteiro) e o rosto de perto."""
    scene = bpy.context.scene
    scene.frame_set(12)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    full, faces = [], []
    for name, tex in skins.items():
        set_texture(image, tex)
        shown = SKIN_SPECS[base][name]['parts']
        for part, obj in extras.items():
            obj.hide_render = part not in shown
        full.append(render_row(rig, (15, 195), 0, height + .06, px=520, aspect=.42))
        faces.append(render_row(rig, (25,), height * .72, height + .06, px=218, aspect=1.0))
    save_sheet(PREVIEW / f'skins_{base}.png', [np.concatenate(full, axis=1), np.concatenate(faces, axis=1)])


def debug_labels(source, height):
    rig, body, image = load_source(source, height)
    t, names, lab, known = classify(source, body, image, height)
    dbg = tr.debug_image(lab, known, names)
    mix = np.where(known[..., None], dbg * .75 + t.tex * .25, t.tex * .3)
    set_texture(image, mix)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    rows = [render_row(rig, (0, 90, 180, 270), 0, height + .05, px=620),
            render_row(rig, (0, 60, 180, 300), height * .72, height + .03, px=420, aspect=1.0)]
    save_sheet(PREVIEW / f'labels_{source}.png', rows)
    pal = tr.palette(len(names))
    for i, n in enumerate(names):
        print(f'  {n:8s} {np.mean(lab[known] == i):.3f} cor={tuple(np.round(pal[i] * 255).astype(int))}', flush=True)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    if '--labels' in argv:
        only = argv[argv.index('--only') + 1].split(',') if '--only' in argv else list(SOURCES)
        for source in only:
            print(f'== regiões {source}', flush=True)
            debug_labels(source, SOURCES[source]['height'])
        return
    only = argv[argv.index('--only') + 1].split(',') if '--only' in argv else list(BASES)
    for base in only:
        build_base(base)


if __name__ == '__main__':
    main()
