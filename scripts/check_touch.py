"""Exercise touch input, menus and GPU drawing on PC without a physical screen.

This checks the shared client, not an Android runtime or an APK.
"""
import os
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pyray as rl
from EasyCells3D import Game
from EasyCells3D.Components import Component
from EasyCells3D.NewGame import NewGame
from UserComponents.cells.hud import CombatHUD
from UserComponents.cells.player import PlayerInput
from UserComponents.cells.screens import MenuScreen
from UserComponents.cells.session import connect
from UserComponents.cells import model_lighting, scenery
from UserComponents.cells.shaders import shader_sources

CONTACTS = {}


def component(game, kind):
    return next(c for item in game.item_list for c in item._unique_components() if isinstance(c, kind))


class TouchProbe(Component):
    def __init__(self):
        self.frame = 0

    def capture(self, name):
        rl.take_screenshot(f".scratch/mobile/{name}.png")

    def loop(self):
        try:
            self.tick()
        except NewGame:
            raise
        except Exception as error:
            # Item.update logs ordinary component exceptions and continues;
            # a smoke-check failure must stop the process with a failing status.
            raise SystemExit(f"FAIL at frame {self.frame}: {traceback.format_exc()}") from error

    def tick(self):
        self.frame += 1
        f, game = self.frame, self.game
        if f == 4:
            CONTACTS[1] = (100, 450)  # Menu: name field.
        elif f == 6:
            CONTACTS.clear()
            assert component(game, MenuScreen).focus == "name", "Touch did not focus name"
        elif f == 7:
            self.capture("keyboard")
        elif f == 8:
            CONTACTS[1] = (1050, 568)  # Keyboard: done.
        elif f == 10:
            CONTACTS.clear()
            assert not component(game, MenuScreen).focus, "Keyboard did not close"
            connect(game, "127.0.0.1", 0, True, "Touch probe")
            game.session.start(True)
            game.new_game("abrasion")
        elif f == 18:
            self.capture("cells")
            self.ammo = game.session.arena.actors[0].weapon.ammo
            CONTACTS.update({21: (148, 440), 43: (1120, 498)})
        elif f == 26:
            player = component(game, PlayerInput)
            actor = game.session.arena.actors[0]
            assert actor.controls["z"] > .9 and actor.controls["fire"]
            assert actor.weapon.ammo < self.ammo, "Touch did not fire real weapon"
            self.yaw = player.yaw
            CONTACTS[43] = (1150, 488)
        elif f == 28:
            assert component(game, PlayerInput).yaw != self.yaw, "Firing thumb did not aim"
            CONTACTS.clear()
        elif f == 30:
            CONTACTS[66] = (976, 54)  # HUD: menu.
        elif f == 32:
            CONTACTS.clear()
            assert component(game, PlayerInput).paused, "Touch did not pause"
            assert not game.session.arena.actors[0].controls.get("fire")
        elif f == 33:
            self.capture("pause")
        elif f == 34:
            CONTACTS[66] = (490, 408)  # Pause: continue.
        elif f == 36:
            CONTACTS.clear()
            assert not component(game, PlayerInput).paused, "Touch did not resume"
            actor = game.session.arena.actors[0]
            actor.damage(10000, game.session.arena.actors[3])
        elif f == 40:
            self.capture("respawn")
            assert not game.session.arena.actors[0].alive
            assert not game.session.arena.actors[0].controls
            # Join the bacterial team as a local human for the second layout.
            game.session.roster.value[0]["bot"] = True
            game.session.roster.value[3]["bot"] = False
            component(game, CombatHUD).player_input.last_slot = None
        elif f == 44:
            self.capture("bacteria")
            CONTACTS[99] = (526, 624)
        elif f == 46:
            assert game.session.arena.actors[3].controls["build"], "Colony button unreachable"
            CONTACTS.clear()
        elif f == 48:
            assert not game.session.arena.actors[3].controls["build"], "Colony hold stuck on release"
            game.running = False


def main():
    os.chdir(ROOT)
    (ROOT/".scratch/mobile").mkdir(parents=True, exist_ok=True)
    rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
    with patch("UserComponents.cells.player.pointers", side_effect=lambda *_: dict(CONTACTS)), \
         patch("UserComponents.cells.ui_base.pointers", side_effect=lambda *_: dict(CONTACTS)), \
         patch("pyray.is_window_focused", return_value=True):
        game = Game("menu", "Touch smoke check", screen_resolution=(1280, 720), target_fps=60)
        game.touch_enabled = True
        try:
            # Compile ES source on the desktop driver as an additional syntax check.
            # This is not a GLES-device qualification.
            for vertex, fragment in ((model_lighting.VERTEX, model_lighting.FRAGMENT),
                                     (scenery.VERTEX, scenery.FRAGMENT),
                                     (scenery.SKY_VERTEX, scenery.SKY_FRAGMENT)):
                shader = rl.load_shader_from_memory(*shader_sources(vertex, fragment, es=True))
                assert shader.id != rl.rl_get_shader_id_default(), "ES shader failed to compile"
                rl.unload_shader(shader)
            probe = game.CreateItem()
            probe.destroy_on_load = False
            probe.AddComponent(TouchProbe())
            game.run()
        finally:
            game.close()
    print("PASS: touch menu/keyboard, movement + fire + aim, pause/resume, respawn and colony hold/release.")
    print("PASS: three ES shader pairs compile on desktop driver; Android GPU qualification still required.")


if __name__ == "__main__":
    main()
