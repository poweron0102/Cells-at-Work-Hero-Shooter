"""Renderizadores de combate e objetivos registrados no Camera3D do motor."""
import math
import random
import time
import pyray as rl
from EasyCells3D.Components.Camera3D import Renderable3D
from EasyCells3D.Geometry import Vec3
from .catalog import CELLS, BALANCE, HEROES
from . import layout

def color(rgb, alpha=255):
    return rl.Color(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(alpha))


def wound_frame():
    """Eixos da ferida: ``u`` aponta da borda reparada (fim da escolta) para o centro da cratera,
    ``p`` e o perpendicular; devolve (u, p, distancia)."""
    wx, _, wz = layout.WOUND
    rx, _, rz = layout.WOUND_REPAIR
    length = math.hypot(wx-rx, wz-rz)
    if length < .5:
        return (0.0, -1.0), (1.0, 0.0), 13.5
    ux, uz = (wx-rx)/length, (wz-rz)/length
    return (ux, uz), (-uz, ux), length


def shaded_box(center, size, yaw, rgb, ink=(40, 34, 40)):
    """Caixa girada em Y com sombreamento de duas cores (sol x sombra lavanda, a mesma paleta do
    cenario) e contorno de nanquim: portas das valvas e a carreta do comboio."""
    from .lighting import SUN, SUN_COLOR, SHADE_COLOR
    cx, cy, cz = center
    hx, hy, hz = size[0]/2, size[1]/2, size[2]/2
    c, s = math.cos(yaw), math.sin(yaw)

    def P(x, y, z):
        return rl.Vector3(cx+x*c+z*s, cy+y, cz-x*s+z*c)

    def D(x, y, z):
        return (x*c+z*s, y, -x*s+z*c)
    faces = (((-hx, hy, -hz), (-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), D(0, 1, 0)),
             ((-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz), D(0, 0, 1)),
             ((hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz), D(0, 0, -1)),
             ((hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz), D(1, 0, 0)),
             ((-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz), D(-1, 0, 0)))
    for a, b, cc, d, n in faces:
        lit = n[0]*SUN[0]+n[1]*SUN[1]+n[2]*SUN[2] > .05
        k = SUN_COLOR if lit else SHADE_COLOR
        col = color(tuple(min(255, v*kk) for v, kk in zip(rgb, k)))
        pa, pb, pc, pd = P(*a), P(*b), P(*cc), P(*d)
        rl.draw_triangle_3d(pa, pb, pc, col)
        rl.draw_triangle_3d(pa, pc, pd, col)
    line = color(ink)
    corners = [P(x, y, z) for x in (-hx, hx) for y in (-hy, hy) for z in (-hz, hz)]
    for i in range(8):
        for j in range(i+1, 8):
            if bin(i ^ j).count('1') == 1:
                rl.draw_line_3d(corners[i], corners[j], line)


def model(key, skin=None):
    """Modelo compartilhado por (base, skin): as skins de uma base dividem esqueleto e skinning."""
    from .models import CharacterModel
    cache = model.__dict__.setdefault('cache', {})
    entry = cache.get((key, skin))
    if entry is None:
        entry = cache[(key, skin)] = CharacterModel(key, skin)
    return entry


# Visuais dos figurantes: (base, skin). Hemácias variam cabelo e há hemácias homens (corpo da Célula B);
# na Medula as crianças são eritroblastos e mielócitos (referencias/scripts/personagens/cell_variants.py).
RBC_LOOKS = (('red_blood_cell', None), ('red_blood_cell', 'rbc_brown'), ('cell_male', 'rbc_male_a'),
             ('red_blood_cell', None), ('red_blood_cell', 'rbc_black'), ('cell_male', 'rbc_male_b'),
             ('red_blood_cell', 'rbc_chestnut'))
KID_LOOKS = (('cell_kid', 'erythroblast_a'), ('cell_kid', 'erythroblast_b'), ('cell_kid', 'erythroblast_c'),
             ('cell_kid', 'myelocyte'))
# Comboio do Coração: quem puxa/empurra (0-3) e quem carrega caixas (4-5).
CONVOY_CREW = (('red_blood_cell', None), ('cell_male', 'rbc_male_a'), ('red_blood_cell', 'rbc_brown'),
               ('cell_male', 'rbc_male_b'), ('red_blood_cell', 'rbc_black'), ('cell_male', 'rbc_male_a'))
# Multidão de cada mapa: (base, skin, peso). Timo: timócitos; demais: hemácias, células comuns e plaquetas.
CROWDS = {
    'timo': (('cell_kid_bare', 'thymocyte_a', 1), ('cell_kid_bare', 'thymocyte_b', 1),
             ('cell_kid_bare', 'thymocyte_c', 1)),
    None: (('red_blood_cell', None, 3), ('red_blood_cell', 'rbc_brown', 1), ('red_blood_cell', 'rbc_black', 1),
           ('red_blood_cell', 'rbc_chestnut', 1), ('red_blood_cell', 'general_female', 2),
           ('cell_male', 'general_male_a', 2), ('cell_male', 'general_male_b', 2),
           ('cell_male', 'rbc_male_a', 1), ('cell_male', 'rbc_male_b', 1), ('platelet', None, 3)),
}
CROWD_GROUPS = 3  # poses distintas por base na multidão (o skinning é na CPU: um por grupo)


def rbc_look(ident, kid):
    """(base, skin) fixo de cada hemácia (ou criança da Medula) pelo id."""
    looks = KID_LOOKS if kid else RBC_LOOKS
    index = ident * 5 + 2 if isinstance(ident, int) else sum(map(ord, str(ident)))
    return looks[index % len(looks)]


class Block(Renderable3D):
    def __init__(self, size, tint):
        self.size, self.tint = size, tint

    def render(self):
        p = self.global_transform.position.to_raylib()
        rl.draw_cube_v(p, self.size.to_raylib(), color(self.tint))
        rl.draw_cube_wires_v(p, self.size.to_raylib(), color(tuple(int(v * .77) for v in self.tint)))


class CombatantVisual(Renderable3D):
    render_order = 10  # depois do SilhouettePass (5), que precisa so do cenario no buffer de profundidade

    def __init__(self, actor):
        self.actor = actor
        self.last_position = None
        self.phase = 0
        self.args = None  # pose deste quadro (calculada uma vez, usada tambem pela silhueta)
        self.motion = None
        self.air_since = self.land_at = None
        self.pose_at = 0.0
        self.speed = 0.0
        self.animator = None

    def on_destroy(self):
        from .model_lighting import release
        super().on_destroy()
        release()

    def camera_inside(self):
        """Espectador na visao deste ator: a camera fica dentro do modelo, entao nao desenha."""
        cam = self.camera.transform.position if self.camera else None
        return cam is not None and (cam-self.actor.transform.position-Vec3(0, .6, 0)).magnitude() < 1.0

    def prepare(self):
        """Pose do quadro para ``CharacterModel.draw`` (idempotente ate o render deste quadro)."""
        if self.args is not None:
            return self.args
        a = self.actor
        p = a.transform.position
        delta = p-self.last_position if self.last_position else Vec3(0, 0, 0)
        distance = delta.magnitude()
        self.last_position = Vec3(p.x, p.y, p.z)
        horizontal = math.hypot(delta.x, delta.z)
        skeletal = model(a.hero).skeletal
        self.phase += min(horizontal, .5)*2.3 if skeletal else min(distance, .5)*5
        revealed = a.reveal > 0 or a.marked > 0
        tint = None
        if a.hurt > 0:
            tint = rl.Color(255, 170, 170, 255)
        now = time.perf_counter()
        since = now - a.fire_time
        kick = max(0.0, 1 - since / .14) ** 2 if since >= 0 else 0.0
        moving = distance > .002
        if skeletal:
            from .animation import Animator
            from .weapons import smooth
            dt, self.pose_at = now - self.pose_at, now
            if dt > .2 or distance > 1.4:
                self.air_since = self.land_at = None
                self.speed = 0.0
            else:
                speed = horizontal / max(dt, 1e-4)
                self.speed += (speed - self.speed) * min(1.0, dt * 10)
            if a.local:
                airborne = not a.controller.is_grounded
            else:
                airborne = (self.air_since is None and delta.y > .055
                            and delta.y > horizontal * .6
                            or self.air_since is not None and now - self.air_since < .55)
            if airborne and self.air_since is None:
                self.air_since = now
            elif not airborne and self.air_since is not None:
                self.land_at, self.air_since = now, None
            moving = self.speed > .3
            speed = HEROES[a.hero].speed
            reload = now - a.reload_at
            if a.local:
                reload = 1.6 - a.weapon.reload_time
            self.motion = {'time': now, 'walk': smooth(.3, 1.5, self.speed),
                           'run': smooth(speed * 1.05, speed * 1.25, self.speed),
                           'Fire': since, 'Reload': reload, 'Melee': now - a.melee_at}
            if self.air_since is not None:
                self.motion['Jump'] = now - self.air_since
            elif self.land_at is not None:
                self.motion['Land'] = now - self.land_at
            # Transições suaves e ações só no tronco (animation.Animator): uma vez por quadro.
            if self.animator is None:
                self.animator = Animator(seed=a.slot * 1.7)
            rig = model(a.hero).rig
            self.animator.update(
                rig, now, self.speed, walk=self.motion['walk'],
                run=None if rig.anim.measured else self.motion['run'],
                airborne=self.motion.get('Jump'),
                events={k: self.motion[k] for k in ('Fire', 'Reload', 'Melee', 'Land') if k in self.motion},
                layers={'Sit': 1.0} if a.sitting else None)  # B-Cell sentado na Chuva de anticorpos
            self.motion['animator'] = self.animator
        else:
            from .models import leap_pose
            pose = leap_pose(a.fx.get('leap', 0.0), a.fx_len.get('leap', 1.0),
                             a.fx.get('slam', 0.0), a.fx_len.get('slam', .5))
            self.motion = {'pose': pose} if pose else None
        self.args = (p-Vec3(0, .95, 0), a.yaw, self.phase, moving, 1 if revealed else 0,
                     a.shield.value, a.action, tint, kick)
        return self.args

    def render(self):
        a = self.actor
        session = self.game.session
        local = a.slot == session.local_slot
        if not a.alive or (local and a.third_person < .3) or self.camera_inside():
            self.args = None
            return
        args = self.prepare()
        self.args = None
        a.tp_muzzle = model(a.hero).draw(*args, motion=self.motion)
        me = a.arena.actors.get(session.local_slot)
        if me is not None and me.team != a.team:
            from .outline import ENEMY, draw_outline
            draw_outline(model(a.hero), args, ENEMY, motion=self.motion)


class ArenaEffects(Renderable3D):
    """Escolta, hemacias, colonias, recursos, zonas, rastros e a ferida."""

    def __init__(self, arena):
        self.arena = arena
        self.time = 0.0
        self.crowd = None
        self.animators = {}   # (tipo, id) -> [Animator, última posição, instante] das hemácias e plaquetas
        self.visible = lambda x, y, z: True
        self.valve_swing = {}  # coracao: abertura animada de cada valva (0 fechada .. 1 aberta)

    def view_cone(self):
        """Teste "aparece na tela?" (cone da câmera com folga): o skinning dos personagens é na CPU, então
        NPC fora da vista não anima nem desenha."""
        cam = self.camera
        if cam is None:
            return lambda x, y, z: True
        t = cam.global_transform
        o, f = t.position, t.forward
        aspect = rl.get_screen_width()/max(1, rl.get_screen_height())
        tan_v = math.tan(math.radians(cam.vfov)/2)
        limit = math.cos(min(math.pi*.49, math.atan(tan_v*math.hypot(1, aspect))+.12))

        def visible(x, y, z, radius=1.3):
            dx, dy, dz = x-o.x, y+.9-o.y, z-o.z
            d = math.sqrt(dx*dx+dy*dy+dz*dz)
            if d < radius*2:
                return True
            return (dx*f.x+dy*f.y+dz*f.z)/d > limit-radius/d
        return visible

    def animate(self, key, ident, kind, pos, now, cycle=0.0, **kw):
        """Atualiza o animador do NPC (velocidade pela posição) e devolve o ``motion`` do draw.
        ``cycle`` = fase inicial dos passos (grupos que andam juntos ficam defasados)."""
        from .animation import Animator
        rig = model(kind).rig
        if rig is None or rig.anim is None:
            return None
        entry = self.animators.get((key, ident))
        if entry is None:
            entry = self.animators[(key, ident)] = [Animator(seed=(hash(ident) % 97) * .37), pos, now]
            entry[0].cycle = cycle
        animator, last, then = entry
        dt = now - then
        speed = math.dist(pos[0::2], last[0::2]) / dt if 1e-4 < dt < .25 else 0.0
        entry[1], entry[2] = pos, now
        animator.update(rig, now, speed, **kw)
        return {'time': now, 'animator': animator, 'props': kw.get('layers', {}).get('Carry', 0) > 0}

    def draw_escort(self):
        if self.arena.mode == 'escort':
            self.draw_platelets()
        elif self.arena.mode == 'convoy':
            self.draw_convoy()
            self.draw_valves()

    def draw_convoy(self):
        """Comboio de hemacias (S01E08): uma carreta com caixas de CO2 puxada e empurrada por
        hemacias; ao chegar ao pulmao, a equipe fica descarregando ao lado da carreta."""
        a, s = self.arena, self.arena.state
        head = a.path.at(s.escort)
        dx, dz = a.path.direction(max(0.0, min(s.escort, s.escort_total-.6)))
        yaw = math.atan2(dx, -dz)
        moving = not s.blocked_by and s.blocked_valve < 0 and not s.wound_closed
        phase = s.escort*math.tau/.65
        right = (-dz, dx)
        now = time.perf_counter()
        cx, cy, cz = head
        cart_yaw = math.atan2(dx, dz)
        # Carreta: plataforma, rodas e a pilha de caixas de papelao com a faixa do CO2.
        if self.visible(cx, cy, cz):
            shaded_box((cx, cy+.55, cz), (1.5, .14, 2.4), cart_yaw, (150, 156, 166))
            for f in (-.8, .8):
                for r in (-.7, .7):
                    rl.draw_cylinder_ex(rl.Vector3(cx+dx*f+right[0]*r, cy+.22, cz+dz*f+right[1]*r),
                                        rl.Vector3(cx+dx*f+right[0]*(r*1.15), cy+.22, cz+dz*f+right[1]*(r*1.15)),
                                        .22, .22, 8, rl.Color(50, 48, 54, 255))
            for k, (f, r, h) in enumerate(((-.55, -.35, 0), (-.55, .35, 0), (.45, -.35, 0), (.45, .35, 0),
                                           (-.05, 0, 1))):
                bx, bz = cx+dx*f+right[0]*r, cz+dz*f+right[1]*r
                by = cy+.62+.32+h*.62
                shaded_box((bx, by, bz), (.66, .62, .62), cart_yaw+k*.08, (206, 168, 116))
                shaded_box((bx, by+.05, bz), (.68, .1, .64), cart_yaw+k*.08, (70, 70, 80))
        crew = ((1.65, -.55), (1.65, .55), (-1.65, -.5), (-1.65, .5), (0, 1.25), (0, -1.25))
        if s.wound_closed:
            moving = False
        # Uma pose por (base, lado, carregando): quem tem o mesmo corpo e a mesma tarefa divide o skinning.
        motions = {}
        for i, (f, r) in enumerate(crew):
            px = cx+dx*f+right[0]*r
            pz = cz+dz*f+right[1]*r
            if not self.visible(px, cy, pz):
                continue
            base, skin = CONVOY_CREW[i]
            group, carry = i % 2, i >= 4
            key = (base, group, carry)
            if key not in motions:
                motions[key] = self.animate('convoy', key, base, (cx, cy, cz), now, cycle=group*.5,
                                            layers={'Carry': 1.0 if carry else 0.0})
            model(base, skin).draw(Vec3(px, cy, pz), yaw, phase+i*1.7, moving, motion=motions[key])
        if not s.wound_closed:
            for k in range(1, 16):
                p = a.path.at(s.escort+k*1.6)
                rl.draw_cube(rl.Vector3(p[0], p[1]+.06, p[2]), .26, .04, .26, color((255, 255, 255), 200))

    def draw_valves(self):
        """Portoes das valvas: duas folhas de madeira laqueada com tachas douradas que giram nas
        dobradicas; a valva emperrada pela colonia fica coberta de vegetacao (endocardite)."""
        a, s = self.arena, self.arena.state
        dt = min(.05, rl.get_frame_time())
        for v in a.valves:
            target = 1.0 if a.valve_open.get(v['id'], True) else 0.0
            k = self.valve_swing.get(v['id'], target)
            k += max(-dt*3.2, min(dt*3.2, target-k))
            self.valve_swing[v['id']] = k
            x, y, z = v['pos']
            if not self.visible(x, y+2, z):
                continue
            w, h = v['width'], v.get('height', 6.0)
            half = w/2
            leaf = half-.05
            # Folhas abrem para o lado do fluxo (para onde o comboio vai).
            flow = v.get('flow', 1)
            for side in (-1, 1):
                ang = side*flow*k*math.radians(86)
                if v['axis'] == 'x':
                    hx, hz = x+side*half, z
                    base = 0.0 if side < 0 else math.pi
                    yaw = base+ang
                    mx, mz = hx+math.cos(yaw)*leaf/2, hz-math.sin(yaw)*leaf/2
                else:
                    hx, hz = x, z+side*half
                    base = -math.pi/2 if side < 0 else math.pi/2
                    yaw = base-ang
                    mx, mz = hx+math.cos(yaw)*leaf/2, hz-math.sin(yaw)*leaf/2
                shaded_box((mx, y+h/2, mz), (leaf, h, .22), yaw, (190, 52, 46))
                for row in (.25, .5, .75):
                    for col_ in (.25, .75):
                        off = (col_-.5)*leaf
                        px, pz = mx+math.cos(yaw)*off, mz-math.sin(yaw)*off
                        nx, nz = math.sin(yaw), math.cos(yaw)
                        for sgn in (-1, 1):
                            rl.draw_sphere(rl.Vector3(px+nx*.13*sgn, y+h*row, pz+nz*.13*sgn), .07,
                                           rl.Color(236, 196, 80, 255))
            if v['id'] in s.jammed:
                rnd = random.Random(v['id'])
                pulse = math.sin(self.time*2.6)*.05
                for _ in range(9):
                    ox = rnd.uniform(-half, half)
                    oy = rnd.uniform(.4, h*.8)
                    px, pz = (x+ox, z) if v['axis'] == 'x' else (x, z+ox)
                    rl.draw_sphere(rl.Vector3(px, y+oy, pz), rnd.uniform(.35, .7)*(1+pulse),
                                   color((120, 160, 90) if rnd.random() < .5 else (150, 90, 160)))

    def draw_platelets(self):
        a, s = self.arena, self.arena.state
        head = a.path.at(s.escort)
        dx, dz = a.path.direction(s.escort)
        yaw = math.atan2(dx, -dz)
        moving = not s.blocked_by and not s.wound_closed
        phase = s.escort * math.tau / .65  # Distância de um ciclo completo das duas botas.
        right = (-dz, dx)
        now = time.perf_counter()
        # Duas poses por equipe (pares e ímpares, meio ciclo defasadas): o skinning é feito uma vez por grupo.
        if s.wound_closed:
            # Repair crew spread along the closed wound.
            (ux, uz), (px, pz), _ = wound_frame()
            rx, ry, rz = layout.WOUND_REPAIR
            facing = math.atan2(ux, -uz)
            for group in (0, 1):
                motion = None
                for i in range(group, 6, 2):
                    k = -8+i*3.2
                    x, z = rx+ux*.7+px*k, rz+uz*.7+pz*k
                    if not self.visible(x, ry, z):
                        continue
                    if motion is None:
                        motion = self.animate('wound', group, 'platelet', (rx, ry, rz), now+group*.45,
                                              layers={'Repair': 1.0})
                    model('platelet').draw(Vec3(x, ry, z), facing, self.time+i*.31, animation='Repair', motion=motion)
            return
        # A big crate of repair materials carried by the crew (references: platelets carrying loads).
        cx, cy, cz = head
        rl.draw_cube(rl.Vector3(cx, cy+.85, cz), 1.6, 1.0, 1.6, color((214, 168, 104)))
        rl.draw_cube_wires(rl.Vector3(cx, cy+.85, cz), 1.62, 1.02, 1.62, color((120, 84, 50)))
        rl.draw_cube(rl.Vector3(cx, cy+1.36, cz), 1.66, .04, .18, color((120, 84, 50)))
        crew = ((1.1, -.6), (1.1, .6), (-1.1, -.6), (-1.1, .6), (0, 1.25), (0, -1.25))
        for group in (0, 1):
            motion = None
            for i in range(group, len(crew), 2):
                f, r = crew[i]
                px = cx+dx*f+right[0]*r
                pz = cz+dz*f+right[1]*r
                if not self.visible(px, cy, pz):
                    continue
                if motion is None:  # velocidade da escolta, medida no centro do caixote
                    motion = self.animate('escort', group, 'platelet', (cx, cy, cz), now, cycle=group*.5)
                model('platelet').draw(Vec3(px, cy, pz), yaw, phase+i*1.7, moving, motion=motion)
        # Dotted route ahead of the escort.
        for k in range(1, 16):
            p = a.path.at(s.escort+k*1.6)
            rl.draw_cube(rl.Vector3(p[0], p[1]+.06, p[2]), .26, .04, .26, color((255, 255, 255), 200))

    def draw_wound(self):
        if layout.MODE == 'training':
            return
        s = self.arena.state
        (ux, uz), (px, pz), length = wound_frame()
        wx, wy, wz = layout.WOUND
        rx, ry, rz = layout.WOUND_REPAIR
        radius = layout.EXTRA.get('wound_radius', 9.0)
        if s.wound_closed:
            # Rede de coagulo da borda (perto da escolta) ate o fundo da cratera.
            lip = (rx+ux*1.5, ry+.1, rz+uz*1.5)
            far = (wx+ux*length*.75, wy+.2, wz+uz*length*.75)
            net = color((236, 172, 196))
            k = -radius
            while k <= radius+1e-6:
                rl.draw_line_3d(rl.Vector3(lip[0]+px*k, lip[1], lip[2]+pz*k),
                                rl.Vector3(far[0]+px*k*.8, far[1], far[2]+pz*k*.8), net)
                k += 2
            for j in range(9):
                t = j/8
                cx, cy, cz = (lip[0]+(far[0]-lip[0])*t, lip[1]+(far[1]-lip[1])*t, lip[2]+(far[2]-lip[2])*t)
                rl.draw_line_3d(rl.Vector3(cx-px*radius, cy, cz-pz*radius), rl.Vector3(cx+px*radius, cy, cz+pz*radius), net)
            rl.draw_plane(rl.Vector3(wx, wy+.2, wz), rl.Vector2(radius*2+1, radius*2+1), color((236, 172, 196), 120))
        else:
            pulse = .5+.5*math.sin(self.time*2.2)
            rl.draw_sphere(rl.Vector3(wx+ux*2, wy-.7, wz+uz*2), 3.5+pulse*.4, color((120, 40, 60), 120))

    def draw_rbcs(self):
        now = time.perf_counter()
        alive = set()
        for ident, cell in self.arena.rbc_view.cells.items():
            if cell['state'] in ('dead', 'inside'):
                continue
            x, y, z = cell['pos']
            alive.add(('rbc', ident))
            if not self.visible(x, y, z):
                continue
            scale = cell.get('scale', 1.0)
            crying = cell['state'] == 'cry'
            # Medula: eritroblastos e mielócitos (base de criança, já modelada na altura delas); fora dela,
            # hemácias com cabelos variados e hemácias homens.
            kid = scale < 1.0
            base, skin = rbc_look(ident, kid)
            # Caixa de oxigênio nas mãos (camada Carry); na fuga, corre abraçada a ela. A criança que
            # largou a caixa de treino volta correndo de mãos vazias.
            motion = self.animate('rbc', ident, base, (x, y, z), now,
                                  run=1.0 if cell['state'] in ('flee', 'cry') else 0.0,
                                  layers={'Carry': 0.0 if crying else 1.0})
            scared = cell['state'] in ('flee', 'hide', 'cry')
            model(base, skin).draw(Vec3(x, y, z), cell['yaw'], cell['phase'], cell['moving'],
                                   0, 0, 0, rl.Color(255, 200, 200, 255) if scared else None,
                                   motion=motion, scale=1.0 if kid else scale)
            top = y+2.3*scale
            if crying:
                # Lagrimas saltando (choro de anime) acima da cabeca.
                for k in (-1, 1):
                    t = (self.time*2.6+(k+1)*.25) % 1.0
                    rl.draw_sphere(rl.Vector3(x+k*(.18+.25*t), top-.2+.5*t-.9*t*t, z), .07, rl.Color(120, 190, 255, 255))
            elif cell['state'] in ('flee', 'hide'):
                rl.draw_sphere(rl.Vector3(x, top+.08*math.sin(self.time*9), z), .12, rl.Color(255, 90, 80, 255))
        for key in [k for k in self.animators if k[0] == 'rbc' and k not in alive]:
            del self.animators[key]

    def draw_colonies(self):
        a, s = self.arena, self.arena.state
        for colony in s.colonies:
            x, y, z = colony['pos']
            growth = 1+colony['dev']/BALANCE['colony_dev_cap']*.6
            hp = colony['hp']/BALANCE['colony_health']
            rnd = random.Random(colony['id'])
            pulse = math.sin(self.time*2.4+colony['id'])*.06
            base = (150, 84, 170) if colony['id'] % 2 else (110, 170, 96)
            for i in range(9):
                ang = rnd.uniform(0, math.tau)
                r = rnd.uniform(0, .9)*growth
                py = y+rnd.uniform(.4, 1.4)*growth
                rad = rnd.uniform(.38, .62)*growth*(1+pulse)
                shade = .75+.25*rnd.random()
                rl.draw_sphere_ex(rl.Vector3(x+math.cos(ang)*r, py, z+math.sin(ang)*r), rad, 7, 9,
                                  color(tuple(c*shade for c in base)))
            rl.draw_sphere_ex(rl.Vector3(x, y+1.1*growth, z), .72*growth, 9, 11, color((236, 214, 120)))
            for k in range(6):
                ang = k*math.tau/6+self.time*.4
                rl.draw_line_3d(rl.Vector3(x, y+.05, z), rl.Vector3(x+math.cos(ang)*2.4*growth, y+.05, z+math.sin(ang)*2.4*growth),
                                color((120, 70, 140)))
            # Health band on a post (visible up close).
            rl.draw_cube(rl.Vector3(x, y+2.9*growth, z), 1.6, .12, .12, color((40, 40, 50)))
            rl.draw_cube(rl.Vector3(x-.8+.8*hp, y+2.9*growth, z), 1.6*hp, .14, .14, color((230, 90, 90)))

    def draw_drops(self):
        for drop in self.arena.drops:
            x, y, z = drop['pos']
            bob = .12*math.sin(self.time*3+drop['id'])
            if drop['kind'] == 'resource':
                rl.draw_sphere(rl.Vector3(x, y+.45+bob, z), .28, rl.Color(236, 90, 76, 255))
                rl.draw_sphere_wires(rl.Vector3(x, y+.45+bob, z), .42, 5, 6, rl.Color(255, 200, 120, 255))
            else:
                rl.draw_cube(rl.Vector3(x, y+.5+bob, z), .3, .3, .3, rl.Color(138, 241, 211, 255))
                rl.draw_cube_wires(rl.Vector3(x, y+.5+bob, z), .44, .44, .44, rl.Color(240, 255, 250, 255))

    def draw_recon(self):
        s = self.arena.state
        x, y, z = layout.RECON
        if s.recon_available():
            rl.draw_cylinder_wires(rl.Vector3(x, y+.05, z), BALANCE['recon_radius'], BALANCE['recon_radius'], .05, 32,
                                   color((111, 197, 244)))
            if s.recon > 0:
                k = s.recon/BALANCE['recon_channel']
                rl.draw_cylinder(rl.Vector3(x, y+.03, z), BALANCE['recon_radius']*k, BALANCE['recon_radius']*k, .03, 32,
                                 color((111, 197, 244), 140))
        # The antenna light spins faster while revealing.
        speed = 6 if s.reveal > 0 else 1.5
        ang = self.time*speed
        rl.draw_sphere(rl.Vector3(x+math.cos(ang)*.9, layout.EXTRA.get('recon_light', 31.2), z+math.sin(ang)*.9), .25,
                       color((255, 90, 80) if s.reveal > 0 else (255, 220, 120)))

    def draw_crowd(self):
        if self.crowd is None:
            rnd = random.Random(5)
            spots = layout.AMBIENT_SPOTS[:]
            rnd.shuffle(spots)
            looks = CROWDS.get(layout.MAP_KEY, CROWDS[None])
            weights = [w for _, _, w in looks]
            crowd = []
            for p in spots[:40]:
                base, skin, _ = rnd.choices(looks, weights)[0]
                crowd.append((p, base, skin, rnd.randrange(CROWD_GROUPS), rnd.uniform(0, math.tau)))
            # Grupos de pose por base: o skinning (CPU, no raylib) é feito uma vez por grupo, e as skins da
            # mesma base só trocam a textura.
            self.crowd = sorted(crowd, key=lambda c: (c[1], c[3], c[2] or ''))
        for (x, y, z, yaw), base, skin, group, phase in self.crowd:
            if not self.visible(x, y, z):
                continue
            offset = group*math.tau/CROWD_GROUPS
            sway = math.sin(self.time*(1+group*.2)+phase)*.25
            model(base, skin).draw(Vec3(x, y, z), yaw+sway, offset+self.time, False, 0, 0,
                                   max(0, math.sin(self.time*.7+offset))*.25,
                                   motion={'time': self.time+offset*1.3, 'sync': True})

    def render(self):
        self.time += rl.get_frame_time()
        self.visible = self.view_cone()
        self.draw_wound()
        self.draw_escort()
        self.draw_rbcs()
        self.draw_colonies()
        self.draw_drops()
        self.draw_recon()
        self.draw_crowd()
