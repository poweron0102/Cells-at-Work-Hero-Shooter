"""Touch ownership and virtual controls. No gameplay or network rules live here.

Positions use the same letterboxed 1280x720 canvas as the HUD. A finger keeps
its role until release, even when raylib reorders touch indices.
"""
from dataclasses import dataclass
import math
import sys

import pyray as rl


def is_android():
    return hasattr(sys, "getandroidapilevel") or sys.platform == "android"


def touch_enabled(game):
    return getattr(game, "touch_enabled", is_android())


def pointers(emulate_mouse=False):
    points = {}
    for index in range(rl.get_touch_point_count()):
        point = rl.get_touch_position(index)
        points[rl.get_touch_point_id(index)] = (point.x, point.y)
    if not points and emulate_mouse and rl.is_mouse_button_down(rl.MouseButton.MOUSE_BUTTON_LEFT):
        point = rl.get_mouse_position()
        points[-1] = (point.x, point.y)
    return points


def canvas_point(point, width, height):
    scale = min(width/1280, height/720)
    return ((point[0]-(width-1280*scale)/2)/scale,
            (point[1]-(height-720*scale)/2)/scale)


@dataclass(frozen=True)
class TouchButton:
    action: str
    label: str
    x: float
    y: float
    radius: float = 40

    def contains(self, point):
        return math.hypot(point[0]-self.x, point[1]-self.y) <= self.radius


MENU = TouchButton("menu", "MENU", 976, 54, 28)
SPECTATE = TouchButton("spectate", "ALIADO", 1090, 650, 48)
BUTTONS = (
    TouchButton("fire", "TIRO", 1120, 498, 54),
    TouchButton("secondary", "SEC.", 1200, 386),
    TouchButton("jump", "PULO", 1200, 624),
    TouchButton("reload", "REC.", 1040, 636, 36),
    TouchButton("ability", "HAB.", 926, 500),
    TouchButton("ultimate", "ESP.", 830, 624),
    TouchButton("sprint", "CORRER", 312, 600),
    TouchButton("build", "COLONIA", 526, 624),
    TouchButton("interact", "ENTREGAR", 636, 624),
)
STICK = (148, 528, 88)


def buttons_for(alive=True, bacteria=False):
    if not alive:
        return (MENU, SPECTATE)
    return (MENU, *(b for b in BUTTONS if bacteria or b.action not in ("build", "interact")))


class TouchController:
    def __init__(self):
        self.contacts = {}
        self.roles = {}
        self.held = set()
        self.pressed = set()
        self.move = (0.0, 0.0)
        self.look = (0.0, 0.0)
        self.size = None

    def cancel(self, points=None):
        # Existing fingers must lift before they can activate gameplay again.
        self.contacts = dict(points or {})
        self.roles.clear()
        self.held.clear()
        self.pressed.clear()
        self.move = self.look = (0.0, 0.0)

    def update(self, points, width, height, *, gameplay=True, alive=True, bacteria=False):
        self.pressed.clear()
        self.held.clear()
        self.move = self.look = (0.0, 0.0)
        if width <= 0 or height <= 0:
            self.cancel(points)
            return
        if self.size is not None and self.size != (width, height):
            self.cancel(points)
        self.size = (width, height)
        current = {key: canvas_point(p, width, height) for key, p in points.items()}
        self.roles = {key: role for key, role in self.roles.items() if key in current}
        if not gameplay:
            self.cancel(current)
            return
        buttons = buttons_for(alive, bacteria)
        for key, point in current.items():
            if key not in self.contacts:
                role = next((b.action for b in buttons if b.contains(point)), None)
                if role is None and alive:
                    if math.hypot(point[0]-STICK[0], point[1]-STICK[1]) <= STICK[2]*1.5:
                        role = "move"
                    elif 640 <= point[0] <= 1280 and 150 <= point[1] <= 720:
                        role = "look"
                if role and role not in self.roles.values():
                    self.roles[key] = role
                    self.pressed.add(role)
            role = self.roles.get(key)
            if role == "move":
                dx, dy = point[0]-STICK[0], STICK[1]-point[1]
                distance = math.hypot(dx, dy)
                if distance > STICK[2]*.14:
                    amount = min(1, (distance/STICK[2]-.14)/.86)
                    self.move = (dx/distance*amount, dy/distance*amount)
            elif role == "look" and key in self.contacts:
                old = self.contacts[key]
                self.look = (self.look[0]+point[0]-old[0], self.look[1]+point[1]-old[1])
            elif role:
                self.held.add(role)
                # The firing/zoom thumb can also aim, allowing two-thumb play.
                if role in ("fire", "secondary") and key in self.contacts:
                    old = self.contacts[key]
                    self.look = (self.look[0]+point[0]-old[0], self.look[1]+point[1]-old[1])
        self.contacts = current

    def controls(self):
        result = {b.action: b.action in self.held for b in BUTTONS}
        result.update(x=self.move[0], z=self.move[1], jump="jump" in self.pressed)
        return result


def draw_controls(canvas, controller, actor):
    from .ui_base import WHITE, TEAL, INK
    from .catalog import CELLS
    if actor.alive:
        x, y, radius = STICK
        canvas.circle(x, y, radius, WHITE, 38)
        canvas.circle(x, y, radius*.68, INK, 70)
        mx, mz = controller.move
        canvas.circle(x+mx*radius*.65, y-mz*radius*.65, 30, TEAL, 150)
        canvas.text("MOVER", x-29, y+radius+9, 14, WHITE)
        canvas.text("ARRASTE A DIREITA PARA MIRAR", 715, 302, 12, WHITE)
    for button in buttons_for(actor.alive, actor.team != CELLS):
        active = button.action in controller.held
        canvas.circle(button.x, button.y, button.radius, TEAL if active else INK, 180 if active else 120)
        canvas.circle(button.x, button.y, button.radius-3, WHITE, 45 if active else 18)
        label = button.label
        if button.action == "ability" and actor.ability_cd > 0:
            label = f"{actor.ability_cd:.1f}s"
        elif button.action == "secondary" and actor.secondary_cd > 0:
            label = f"{actor.secondary_cd:.1f}s"
        elif button.action == "ultimate":
            label = f"{int(actor.charge)}%" if actor.charge < 100 else "ESP.!"
        canvas.text(label, button.x-len(label)*4.2, button.y-8, 16, WHITE)
