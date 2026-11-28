"""Personagens 3D do Blender com clipes esqueléticos ou animação por partes.

Cada personagem é um GLB e um JSON com os índices das malhas e os pivôs ou clipes do esqueleto.
O Model é carregado na primeira vez que um personagem é desenhado (precisa de contexto
OpenGL) e fica em cache por chave, compartilhado por todas as instâncias.
"""
import json
import math
import struct
import time
from pathlib import Path

import pyray as rl
import raylib as _raw

from . import model_lighting

ASSET_DIR = Path(__file__).resolve().parents[2] / 'Assets' / 'Characters3D'
CHARACTER_KEYS = ('neutrophil', 'macrophage', 'b_cell', 'killer_t', 'pneumococcus', 'staphylococcus',
                  'pseudomonas', 'streptococcus', 'red_blood_cell', 'platelet')
# Figurantes (referencias/scripts/personagens/cell_variants.py): bases com esqueleto e várias skins.
CROWD_KEYS = ('cell_kid', 'cell_kid_bare', 'cell_male')
SKIN_DIR = ASSET_DIR / 'skins'
_ffi = _raw.ffi
_DrawMesh = _raw.DrawMesh
_WHITE = (255, 255, 255, 255)
# Adereços do modelo (caixa da hemácia): só aparecem quando quem desenha pede (motion['props']).
PROP_PARTS = {'box'}


def read_glb(path):
    """Lê um .glb e devolve (json, bin) sem depender de GPU."""
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from('<III', data, 0)
    if magic != 0x46546C67:
        raise ValueError(f'{path} não é GLB')
    off, js, binc = 12, None, b''
    while off < length:
        clen, ctype = struct.unpack_from('<II', data, off)
        off += 8
        if ctype == 0x4E4F534A:
            js = json.loads(data[off:off + clen])
        elif ctype == 0x004E4942:
            binc = data[off:off + clen]
        off += clen
    return js, binc


def raylib_mesh_indices(gltf):
    """Mesma ordem do LoadGLTF do raylib: nós em ordem, só nós com malha, um Mesh por primitivo
    de triângulos.  Devolve ({nome_do_nó: [índices]}, total)."""
    out, idx = {}, 0
    for node in gltf.get('nodes', []):
        if 'mesh' not in node:
            continue
        ids = []
        for prim in gltf['meshes'][node['mesh']]['primitives']:
            if prim.get('mode', 4) == 4:
                ids.append(idx)
                idx += 1
        out[node.get('name', '')] = ids
    return out, idx


def load_meta(key):
    return json.loads((ASSET_DIR / f'{key}.json').read_text(encoding='utf-8'))


def load_skins(key):
    """``skins/<key>/skins.json`` (textura, tipo de célula e peças opcionais de cada skin) ou None."""
    path = SKIN_DIR / key / 'skins.json'
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def skin_names(key, cell=None):
    """Skins da base (só as do tipo ``cell``, se dado), na ordem do arquivo."""
    meta = load_skins(key)
    if meta is None:
        return []
    return [name for name, s in meta['skins'].items() if cell is None or s.get('cell') == cell]


# --------------------------------------------------------------------------------------
# Matemática mínima (Python puro) para montar as matrizes das partes
# --------------------------------------------------------------------------------------

def _rot(ax, ay, az):
    """R = Rz @ Ry @ Rx (vetores-coluna)."""
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    return ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
            (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
            (-sy, cy * sx, cy * cx))


def _about(pivot, r):
    """Matriz 3x4 (rotação r em torno do pivô) como tupla ((r, t))."""
    px, py, pz = pivot
    t = (px - (r[0][0] * px + r[0][1] * py + r[0][2] * pz),
         py - (r[1][0] * px + r[1][1] * py + r[1][2] * pz),
         pz - (r[2][0] * px + r[2][1] * py + r[2][2] * pz))
    return r, t


def _compose(a, b):
    """a ∘ b (aplica b, depois a)."""
    (ra, ta), (rb, tb) = a, b
    r = tuple(tuple(sum(ra[i][k] * rb[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    t = tuple(sum(ra[i][k] * tb[k] for k in range(3)) + ta[i] for i in range(3))
    return r, t


def _to_matrix(m):
    (r, t) = m
    p = _ffi.new('Matrix *', (r[0][0], r[0][1], r[0][2], t[0], r[1][0], r[1][1], r[1][2], t[1],
                              r[2][0], r[2][1], r[2][2], t[2], 0.0, 0.0, 0.0, 1.0))
    return p


def _matrix_rows(m):
    return ((m.m0, m.m4, m.m8), (m.m1, m.m5, m.m9), (m.m2, m.m6, m.m10)), (m.m12, m.m13, m.m14)


_IDENTITY = (((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0))


def _slash(a):
    """Golpe: prepara (braço sobe à frente/acima) e corta para baixo. Ângulo em X (rad)."""
    if a <= 0.0:
        return 0.0, 0.0
    if a < 0.35:
        k = a / 0.35
        return -2.3 * (1 - (1 - k) ** 2), 0.25 * k
    if a < 0.65:
        k = (a - 0.35) / 0.3
        return -2.3 + 2.75 * k * k * (3 - 2 * k), 0.25 - 0.55 * k
    k = (a - 0.65) / 0.35
    return 0.45 * (1 - k), -0.3 * (1 - k)


# --------------------------------------------------------------------------------------
# Rig compartilhado por chave
# --------------------------------------------------------------------------------------

class _Part:
    __slots__ = ('name', 'mesh', 'texture', 'swing', 'pivot', 'parent', 'phase', 'amp', 'action', 'side',
                 'optional')

    def __init__(self, entry, model):
        self.name = entry['name']
        index = entry['mesh']
        self.mesh = model.meshes[index]
        self.texture = model.materials[model.meshMaterial[index]].maps[0].texture
        self.swing = entry.get('swing', 'static')
        self.pivot = tuple(entry.get('pivot', (0.0, 0.0, 0.0)))
        self.parent = entry.get('parent', 'body')
        self.phase = float(entry.get('phase', 0.0))
        self.amp = float(entry.get('amp', 0.5))
        self.action = entry.get('action')
        self.side = 1.0 if self.pivot[0] >= 0 else -1.0
        # Peça de algumas skins só (pompom, óculos): aparece quando a skin a lista.
        self.optional = bool(entry.get('optional'))


class _Rig:
    def __init__(self, key):
        self.key = key
        meta = load_meta(key)
        self.height = meta['height']
        self.model = rl.load_model(str(ASSET_DIR / f'{key}.glb'))
        if self.model.meshCount != meta.get('mesh_count', self.model.meshCount):
            raise RuntimeError(f'{key}: GLB tem {self.model.meshCount} malhas, JSON espera {meta["mesh_count"]}')
        self.material = rl.load_material_default()
        self.animations = None
        self.clips = {}
        self.animation_count = 0
        if meta.get('clips'):
            count = _ffi.new('int *')
            self.animations = rl.load_model_animations(str(ASSET_DIR / f'{key}.glb'), count)
            self.animation_count = count[0]
            for i in range(self.animation_count):
                clip = self.animations[i]
                if rl.is_model_animation_valid(self.model, clip):
                    self.clips[_ffi.string(clip.name).decode()] = clip
            if set(self.clips) != set(meta['clips']):
                self.unload()
                raise ValueError(f'{key}: clipes incompatíveis com o esqueleto')
        self.anim = None
        self.pose_key = None  # pose atualmente aplicada ao Model (evita refazer o skinning)
        if self.clips:
            from .animation import RigAnimation
            self.anim = RigAnimation(self.model, self.clips, meta)
        # Skins: a padrão (meta['skin']) é a textura embutida no GLB; as outras carregam na primeira vez.
        self.default_skin = meta.get('skin')
        self.skins = load_skins(key)
        self.skin_textures = {}
        self._loaded = []
        parts = [_Part(e, self.model) for e in meta['parts']]
        # Pais antes dos filhos (a arma usa a matriz do braço direito).
        order = {p.name: i for i, p in enumerate(parts)}
        parts.sort(key=lambda p: (p.parent != 'body' and p.parent in order, order[p.name]))
        self.parts = parts
        self.has_weapon = any(p.swing == 'weapon' for p in parts)
        self.identity = _to_matrix(_IDENTITY)
        # Arma do herói (Assets/Weapons) presa a uma parte: matriz arma -> personagem.
        mount = meta.get('mount')
        self.mount_part = mount['part'] if mount else None
        self.mount = None
        self.mount_bone = None
        if mount:
            rows = mount['matrix']
            self.mount = tuple(tuple(row[:3]) for row in rows), tuple(row[3] for row in rows)
        if mount and 'bone' in mount:
            self.mount_bone = next((i for i in range(self.model.skeleton.boneCount)
                                    if _ffi.string(self.model.skeleton.bones[i].name).decode() == mount['bone']), None)
            if self.mount_bone is None:
                self.unload()
                raise ValueError(f'{key}: ponto de montagem ausente do esqueleto')

    def skin(self, name):
        """(id da textura do corpo ou None = embutida, peças opcionais visíveis) da skin ``name``."""
        cached = self.skin_textures.get(name)
        if cached is not None:
            return cached
        listing = self.skins['skins'] if self.skins else {}
        entry = listing.get(name or self.default_skin)
        shown = frozenset(entry.get('parts', ())) if entry else frozenset()
        texture_id = None
        if entry and name and name != self.default_skin:
            path = SKIN_DIR / self.key / entry['texture']
            if path.exists():
                texture = rl.load_texture(str(path))
                rl.set_texture_filter(texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
                self._loaded.append(texture)
                texture_id = texture.id
            else:
                print(f'[models] skin ausente: {path}', flush=True)
        result = self.skin_textures[name] = (texture_id, shown)
        return result

    def unload(self):
        for texture in getattr(self, '_loaded', ()):
            rl.unload_texture(texture)
        if self.animations:
            rl.unload_model_animations(self.animations, self.animation_count)
        # O shader do material é o toon compartilhado: não deixa UnloadMaterial descarregá-lo.
        self.material.shader = rl.Shader(rl.rl_get_shader_id_default(), rl.rl_get_shader_locs_default())
        rl.unload_material(self.material)
        rl.unload_model(self.model)


_RIGS = {}


def release_models():
    """Descarrega todos os modelos (chamar antes de fechar a janela, se desejado)."""
    for rig in _RIGS.values():
        if rig is not None:
            rig.unload()
    _RIGS.clear()


def leap_pose(leap, leap_len, slam, slam_len):
    """Pose do Salto de impacto para modelos por partes, pelos tempos restantes dos efeitos de
    status ``leap`` (no ar) e ``slam`` (pouso): agacha no impulso, encolhe as pernas e ergue os
    braços no voo, inclina para a frente na descida e soca o chão no impacto."""
    def ease(a, b, x):
        k = min(1.0, max(0.0, (x - a) / (b - a)))
        return k * k * (3 - 2 * k)
    if leap > 0:
        e = max(0.0, leap_len - leap)
        crouch = 1 - ease(0.0, .12, e)
        tuck = ease(.03, .2, e)
        up = ease(.12, .38, e)
        dive = ease(.3, .55, e)
        return dict(tuck=tuck, up=up * (1 - .35 * dive), dive=dive, drop=.1 * crouch,
                    lean=.3 * crouch - .2 * tuck * (1 - dive) + .45 * dive)
    if slam > 0:
        e = max(0.0, slam_len - slam)
        hit = ease(0.0, .05, e) * (1 - ease(.22, slam_len, e))
        return dict(slam=hit, drop=.16 * hit, lean=.6 * hit)
    return None


def leap_limb(part, pose):
    """(ax, ay, az) de um braço/perna na pose do salto; None = animação normal."""
    lean = pose.get('lean', 0.0)
    if part.swing == 'leg':
        tuck, slam = pose.get('tuck', 0.0), pose.get('slam', 0.0)
        # Pernas compensam a inclinação do tronco (pés para baixo), uma à frente e outra atrás no voo,
        # abertas na base no pouso.
        lead = -1.15 if part.side > 0 else .55
        return -lean + lead * tuck * (1 - .5 * pose.get('dive', 0.0)), 0.0, part.side * (.1 * tuck + .48 * slam)
    if part.swing == 'arm':
        up, slam = pose.get('up', 0.0), pose.get('slam', 0.0)
        crouch = max(0.0, lean) * (1 - up) * (1 - slam)
        # Ergue os dois braços acima da cabeça e desce os punhos no chão à frente.
        return -2.75 * up - 1.0 * slam + .4 * crouch, 0.0, part.side * (.18 * up + .12 * slam)
    return None


class CharacterModel:
    """Desenha um personagem animado proceduralmente.  API usada pelo resto do jogo:
    ``CharacterModel(hero).draw(position, yaw, phase, moving, reveal, shield, action, tint)``.

    ``draw`` não guarda estado entre chamadas: uma mesma instância pode ser compartilhada por
    vários atores/NPCs (o jogo faz isso)."""

    def __init__(self, hero, skin=None):
        self.hero = hero
        self.skin = skin  # skins/<hero>/skins.json; None = textura do GLB
        self.phase = 0.0
        self.moving = False
        self.reveal = self.shield = 0

    @property
    def rig(self):
        rig = _RIGS.get(self.hero, False)
        if rig is False:
            try:
                rig = _Rig(self.hero)
            except (OSError, KeyError, RuntimeError, ValueError) as exc:
                print(f'[models] não foi possível carregar {self.hero}: {exc}', flush=True)
                rig = None
            _RIGS[self.hero] = rig
        return rig

    @property
    def skeletal(self):
        """Tem esqueleto com clipes (usa ``animation.Animator`` para transições suaves)?"""
        rig = self.rig
        return rig is not None and rig.anim is not None

    def draw(self, position, yaw=0, phase=0, moving=False, reveal=0, shield=0, action=0.0, tint=None, kick=0.0,
             weapon=True, cull=None, animation=None, motion=None, scale=1.0):
        """Desenha o personagem; ``kick`` (0..1) é o recuo do último disparo. Se o herói tem arma
        montada (e ``weapon``), desenha a arma na mão e devolve a posição do cano no mundo.
        ``cull`` ('front'/'back') liga o descarte de faces, usado pelos passes de contorno/silhueta.
        ``motion['animator']`` (``animation.Animator``, atualizado por quem desenha) dá a pose com
        transições suaves; sem ele, os clipes tocam direto (multidão, lobby)."""
        self.phase, self.moving, self.reveal, self.shield = phase, moving, reveal, shield
        rig = self.rig
        if rig is None:
            return None
        now = motion['time'] if motion and 'time' in motion else time.perf_counter()
        walk = 1.0 if moving else 0.0
        # Defasagem pela posição: multidões (hemácias/plaquetas) não respiram em sincronia, a não ser
        # que quem desenha agrupe as poses (motion['sync'], para reaproveitar o skinning).
        t = now if motion and motion.get('sync') else now + (position.x * 1.37 + position.z * 0.71) % math.tau
        material = rig.material
        material.shader = model_lighting.shader()
        c = _WHITE if tint is None else ((tint.r, tint.g, tint.b, tint.a) if hasattr(tint, 'r') else tuple(tint))
        color = material.maps[0].color
        color.r, color.g, color.b, color.a = c[0], c[1], c[2], (c[3] if len(c) > 3 else 255)
        if reveal and reveal > 0:
            model_lighting.set_highlight(1.0, 0.36, 0.22, min(1.0, 0.55 + 0.25 * math.sin(now * 9)))
        elif shield and shield > 0:
            model_lighting.set_highlight(0.5, 0.82, 1.0, 0.45)
        else:
            model_lighting.set_highlight(0.0, 0.0, 0.0, 0.0)
        bob = abs(math.sin(phase)) * 0.035 * walk + math.sin(t * 2.1) * 0.006 * (1 - walk)
        weapon_pose = None
        animator = motion.get('animator') if motion else None
        if rig.clips:
            if animator is not None and rig.anim is not None:
                # O skinning do raylib é na CPU e o Model é compartilhado: o contorno (mesma pose,
                # desenhada de novo) não refaz.
                key = (id(animator), animator.now)
                if rig.pose_key != key:
                    animator.apply(rig)
                    rig.pose_key = key
                if rig.mount_bone is not None:
                    weapon_pose = self._weapon_state(rig, motion)
            elif rig.mount_bone is not None:
                rig.pose_key = None
                weapon_pose = self._animate_armed(rig, animation, motion, phase, moving, t)
            else:
                name = animation or ('Walk' if moving else 'Idle')
                clip = rig.clips[name]
                period = max(1, clip.keyframeCount - 1)
                frame = (phase % math.tau) / math.tau * period if name == 'Walk' else (
                    (t if name == 'Idle' else phase) * 60) % period
                work = rig.clips['Repair'] if 'Repair' in rig.clips else rig.clips.get('Wave')
                if action > 0 and animation is None and work is not None:
                    work_frame = (t * 60) % max(1, work.keyframeCount - 1)
                    key = (name, round(frame, 2), round(work_frame, 2), round(min(1, action), 3))
                    if rig.pose_key != key:
                        rl.update_model_animation_ex(rig.model, clip, frame, work, work_frame, min(1, action))
                else:
                    key = (name, round(frame, 2))
                    if rig.pose_key != key:
                        rl.update_model_animation(rig.model, clip, frame)
                rig.pose_key = key
            bob = 0.0
        pose = motion.get('pose') if motion else None
        if pose and not rig.clips:
            walk *= 1 - max(pose.get('tuck', 0.0), pose.get('slam', 0.0))
        rl.rl_push_matrix()
        rl.rl_translatef(position.x, position.y + bob, position.z)
        rl.rl_rotatef(180 - math.degrees(yaw), 0, 1, 0)
        if scale != 1.0:
            rl.rl_scalef(scale, scale, scale)
        if pose and not rig.clips:
            # Pose de corpo inteiro (modelos por partes): abaixa e inclina o tronco em torno do quadril.
            hips = rig.height * .49
            rl.rl_translatef(0, hips - pose.get('drop', 0.0), 0)
            rl.rl_rotatef(math.degrees(pose.get('lean', 0.0)), 1, 0, 0)
            rl.rl_translatef(0, -hips, 0)
        if cull:
            rl.rl_draw_render_batch_active()
            rl.rl_enable_backface_culling()
            rl.rl_set_cull_face(rl.RL_CULL_FACE_FRONT if cull == 'front' else rl.RL_CULL_FACE_BACK)
        else:
            rl.rl_disable_backface_culling()
        mats = {}
        texture = material.maps[0].texture
        default_id = texture.id
        props = bool(motion and motion.get('props'))
        skin_id, shown = rig.skin(self.skin)
        for part in rig.parts:
            if part.name in PROP_PARTS and not props:
                continue
            if part.optional and part.name not in shown:
                continue
            texture.id = skin_id if skin_id is not None and part.name == 'body' else part.texture.id
            if rig.clips:
                _DrawMesh(part.mesh, material, rig.identity[0])
                continue
            m = self._part_transform(part, phase, walk, t, action, kick if part.name == rig.mount_part else 0.0, pose)
            parent = mats.get(part.parent) if part.parent != 'body' else None
            if parent is not None:
                m = parent if m is None else _compose(parent, m)
            mats[part.name] = m
            if m is None:
                _DrawMesh(part.mesh, material, rig.identity[0])
            else:
                p = _to_matrix(m)
                _DrawMesh(part.mesh, material, p[0])
        texture.id = default_id
        muzzle = None
        if weapon and rig.mount is not None:
            muzzle = self._draw_weapon(rig, mats, kick, position, bob, yaw, weapon_pose)
        if cull:
            rl.rl_set_cull_face(rl.RL_CULL_FACE_BACK)
        rl.rl_enable_backface_culling()
        rl.rl_pop_matrix()
        return muzzle

    @staticmethod
    def _weapon_state(rig, motion):
        """Peças móveis da arma em terceira pessoa no tempo do disparo/recarga do ``motion``."""
        from .weapons import third_person_state
        reload = motion.get('Reload')
        span = rig.anim.clips['Reload'].duration if 'Reload' in rig.anim.clips else 1.6
        progress = reload / span if reload is not None and 0 <= reload < span else None
        return third_person_state(rig.key, motion.get('Fire', 9.0), progress)

    @staticmethod
    def _animate_armed(rig, animation, motion, phase, moving, time_now):
        """Sem animador (lobby, prévias): clipes direto do raylib."""
        from .weapons import third_person_state, smooth
        motion = motion or {}
        name = 'Run' if motion.get('run', 0) >= .5 else 'Walk' if moving else 'Idle'
        clip = rig.clips[name]
        period = max(1, clip.keyframeCount - 1)
        cycle = (phase % math.tau) / math.tau
        frame = (time_now * 60) % period if name == 'Idle' else cycle * period
        event, seconds, blend = animation, phase, 1.0
        duration = None
        if event is None:
            for key, span, fade in (('Melee', .42, .07), ('Reload', 1.6, .16),
                                    ('Fire', .5, .11), ('Land', .28, .09)):
                seconds = motion.get(key, span)
                if 0 <= seconds < span:
                    event = key
                    duration = span
                    blend = smooth(0, .035, seconds) * (1 - smooth(span - fade, span, seconds))
                    break
            if event is None and 'Jump' in motion:
                event, seconds = 'Jump', motion['Jump']
                blend = smooth(0, .10, seconds)
        if event:
            overlay = rig.clips[event]
            last = overlay.keyframeCount - 1
            at = max(0.0, min(last, seconds * (last / duration if duration else 60)))
            rl.update_model_animation_ex(rig.model, clip, frame, overlay, at, blend)
        elif moving and motion.get('walk', 1.0) < 1.0:
            idle = rig.clips['Idle']
            at = (time_now * 60) % max(1, idle.keyframeCount - 1)
            rl.update_model_animation_ex(rig.model, idle, at, clip, frame, motion['walk'])
        elif moving and 0.0 < motion.get('run', 0.0) < 1.0:
            walk, run = rig.clips['Walk'], rig.clips['Run']
            rl.update_model_animation_ex(rig.model, walk, cycle * (walk.keyframeCount - 1),
                                         run, cycle * (run.keyframeCount - 1), motion['run'])
        else:
            rl.update_model_animation(rig.model, clip, frame)
        fire = seconds if event == 'Fire' else motion.get('Fire', 9.0)
        reload = seconds / 1.6 if event == 'Reload' else None
        return third_person_state(rig.key, fire, reload)

    def _draw_weapon(self, rig, mats, kick, position, bob, yaw, weapon_pose):
        from .weapons import asset, draw_parts, m_apply, m_translate
        a = asset(self.hero)
        if a is None:
            return None
        if rig.mount_bone is not None:
            parent = _matrix_rows(rig.model.boneMatrices[rig.mount_bone])
        else:
            parent = mats.get(rig.mount_part) if rig.mount_part != 'body' else None
        base = rig.mount if parent is None else _compose(parent, rig.mount)
        if kick > 0 and weapon_pose is None:
            # Recuo: arma desliza para trás e o cano sobe, girando na mão.
            base = _compose(base, _compose(m_translate(0.0, 0.0, -0.05 * kick), _about((0.0, 0.0, 0.0),
                                                                                         _rot(-0.3 * kick, 0, 0))))
        st = weapon_pose if weapon_pose is not None else {'bolt': kick, 'pulse': 1 - .15 * kick}
        draw_parts(a, base, st, first_person=False)
        # Cano no mundo: mesma transformação do rlTranslatef/rlRotatef acima.
        x, y, z = m_apply(base, a.muzzle)
        ang = math.pi - yaw
        c, s = math.cos(ang), math.sin(ang)
        return (position.x + x * c + z * s, position.y + bob + y, position.z - x * s + z * c)

    @staticmethod
    def _part_transform(part, phase, walk, t, action, kick=0.0, pose=None):
        """Matriz local da parte (None = identidade). ``kick`` = recuo do disparo (braço da arma).
        ``pose`` (salto/pouso, ver ``leap_pose``) sobrepõe braços e pernas."""
        swing = part.swing
        if swing == 'static' or swing == 'weapon':
            return None
        if pose and swing in ('arm', 'leg'):
            r = leap_limb(part, pose)
            if r is not None:
                return _about(part.pivot, _rot(*r))
        ax = ay = az = 0.0
        if swing == 'leg':
            ax = math.sin(phase + part.phase) * part.amp * walk
        elif swing == 'arm':
            ax = math.sin(phase + part.phase) * part.amp * walk
            ax += math.sin(t * 2.1 + part.phase) * 0.035 * (1 - walk)
            az = part.side * (0.03 + 0.02 * math.sin(t * 2.1)) * (1 - walk)
            if part.action == 'slash' and action > 0:
                sx, sz = _slash(action)
                ax = ax * (1 - min(1.0, action * 4)) + sx
                az += sz * part.side * -1
            elif part.action == 'wave' and action > 0:
                # NPCs: braço sobe proporcional à "ação" (trabalho/aceno).
                ax -= 1.5 * min(1.0, action)
                az += 0.35 * min(1.0, action) * part.side
            if kick > 0:
                # Braço que segura a arma sobe um pouco a cada disparo.
                ax -= 0.28 * kick
        elif swing == 'tail':
            ay = math.sin(t * 1.7 + part.phase) * part.amp * 0.6 + math.sin(phase * 0.5) * part.amp * 0.4 * walk
            ax = math.sin(t * 1.3 + part.phase) * part.amp * 0.15
            if part.action == 'strike' and action > 0:
                sx, _ = _slash(action)
                ax += sx * 0.55
        elif swing == 'tentacle':
            az = math.sin(t * 1.9 + part.phase) * part.amp * part.side
            ax = math.sin(t * 1.3 + part.phase * 1.7) * part.amp * 0.7 + math.sin(phase) * part.amp * 0.5 * walk
        elif swing == 'head':
            ax = math.sin(t * 1.5) * 0.04 + math.sin(phase * 2) * 0.03 * walk
            if part.action == 'lunge' and action > 0:
                ax += 0.55 * math.sin(action * math.pi)
        if ax == 0.0 and ay == 0.0 and az == 0.0:
            return None
        return _about(part.pivot, _rot(ax, ay, az))
