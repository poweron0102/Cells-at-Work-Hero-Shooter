"""Touch gestures drive the same local command contract as keyboard/mouse."""
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from EasyCells3D.Geometry import Vec3
from EasyCells3D.PhysicsComponents3D.character import CharacterController3D
from UserComponents.cells.touch import TouchController, canvas_point, buttons_for, pointers
from UserComponents.cells.player import PlayerInput
from UserComponents.cells.catalog import CELLS
from UserComponents.cells.ui_base import Canvas
from UserComponents.cells.screens import MenuScreen
import pyray as rl


class TouchGestureTests(unittest.TestCase):
    def setUp(self):
        self.input = TouchController()

    def update(self, points, **options):
        self.input.update(points, 1280, 720, **options)
        return self.input.controls()

    def test_move_aim_and_fire_together_with_two_thumbs(self):
        self.update({13: (148, 450), 27: (1120, 498)})
        # Touch indices can change order. Stable IDs retain ownership.
        command = self.update({27: (1138, 488), 13: (148, 450)})
        self.assertGreater(command["z"], .8)
        self.assertTrue(command["fire"])
        self.assertEqual(self.input.look, (18, -10))

    def test_stick_deadzone_analog_intensity_and_clamping(self):
        self.assertEqual(self.update({1: (150, 528)})["x"], 0)
        self.assertGreater(self.update({1: (190, 528)})["x"], .3)
        self.assertLess(self.input.move[0], .6)
        command = self.update({1: (400, 700)})
        self.assertAlmostEqual(math.hypot(command["x"], command["z"]), 1)

    def test_jump_is_a_press_and_zoom_and_build_are_held(self):
        self.update({1: (1200, 624), 2: (1200, 386), 3: (526, 624)}, bacteria=True)
        self.assertTrue(self.input.controls()["jump"])
        command = self.update({1: (1200, 624), 2: (1200, 386), 3: (526, 624)}, bacteria=True)
        self.assertFalse(command["jump"])
        self.assertTrue(command["secondary"])
        self.assertTrue(command["build"])
        self.assertFalse(self.update({}, bacteria=True)["build"])

    def test_drag_from_look_into_fire_does_not_shoot(self):
        self.update({5: (800, 380)})
        self.assertFalse(self.update({5: (1120, 498)})["fire"])

    def test_every_action_is_accessible_and_bacterial_actions_are_contextual(self):
        for button in buttons_for(bacteria=True):
            with self.subTest(action=button.action):
                self.update({})
                self.update({9: (button.x, button.y)}, bacteria=True)
                self.assertIn(button.action, self.input.pressed)
        self.assertNotIn("build", {b.action for b in buttons_for(bacteria=False)})

    def test_pause_cancels_actions_and_requires_lifting_existing_fingers(self):
        finger = {3: (1120, 498)}
        self.assertTrue(self.update(finger)["fire"])
        self.assertFalse(self.update(finger, gameplay=False)["fire"])
        self.assertFalse(self.update(finger)["fire"])
        self.update({})
        self.assertTrue(self.update(finger)["fire"])

    def test_resize_cancels_gestures_without_camera_jump(self):
        self.update({3: (800, 380)})
        self.input.update({3: (1200, 570)}, 1920, 1080)
        self.assertEqual(self.input.look, (0, 0))
        self.assertFalse(self.input.roles)

    def test_wide_and_tablet_screens_share_the_hud_coordinate_system(self):
        self.assertEqual(canvas_point((148+160, 528), 1600, 720), (148, 528))
        self.assertEqual(canvas_point((148, 528+120), 1280, 960), (148, 528))
        self.input.update({7: (1120+160, 498)}, 1600, 720)
        self.assertTrue(self.input.controls()["fire"])
        self.input.update({}, 1280, 960)
        self.input.update({7: (1120, 498+120)}, 1280, 960)
        self.assertTrue(self.input.controls()["fire"])

    def test_death_has_only_menu_and_spectator_actions(self):
        self.update({1: (1120, 498), 2: (1090, 650)}, alive=False)
        self.assertFalse(self.input.controls()["fire"])
        self.assertIn("spectate", self.input.pressed)

    @patch("UserComponents.cells.touch.rl")
    def test_physical_touch_ids_are_preserved_without_duplicate_mouse(self, raylib):
        raylib.get_touch_point_count.return_value = 2
        raylib.get_touch_point_id.side_effect = [37, 12]
        raylib.get_touch_position.side_effect = [SimpleNamespace(x=10, y=20), SimpleNamespace(x=30, y=40)]
        self.assertEqual(pointers(True), {37: (10, 20), 12: (30, 40)})
        raylib.get_mouse_position.assert_not_called()


class TouchIntegrationTests(unittest.TestCase):
    def test_analog_walk_keeps_vertical_velocity_and_keyboard_diagonals_are_capped(self):
        controller = CharacterController3D(move_speed=8)
        controller.body = SimpleNamespace(velocity=Vec3(0, -3, 0))
        controller.move(Vec3(.5, 0, 0))
        self.assertEqual(controller.body.velocity.to_tuple, (4, -3, 0))
        controller.move(Vec3(1, 0, 1))
        velocity = controller.body.velocity
        self.assertAlmostEqual(math.hypot(velocity.x, velocity.z), 8)

    @patch("UserComponents.cells.player.set_cursor_captured")
    @patch("UserComponents.cells.player.rl")
    @patch("UserComponents.cells.player.pointers")
    def test_player_publishes_touch_commands_and_clears_them_on_focus_loss(self, sample, raylib, cursor):
        raylib.is_window_focused.return_value = True
        raylib.get_screen_width.return_value = 1280
        raylib.get_screen_height.return_value = 720
        raylib.is_key_pressed.return_value = False
        actor = SimpleNamespace(alive=True, yaw=0, team=CELLS, zoom=False,
                                transform=SimpleNamespace(position=Vec3(0, 1, 0)))
        net = SimpleNamespace(local_slot=0, error="")
        game = SimpleNamespace(touch_enabled=True, session=net)
        player = PlayerInput(SimpleNamespace(actors={0: actor}), SimpleNamespace(transform=SimpleNamespace()))
        player.item = SimpleNamespace(game=game)
        sample.return_value = {}
        player.loop()
        sample.return_value = {1: (148, 450), 2: (1120, 498)}
        player.loop()
        sample.return_value[2] = (1140, 488)
        player.loop()
        self.assertTrue(actor.controls["fire"])
        self.assertGreater(actor.controls["z"], .8)
        self.assertAlmostEqual(actor.controls["yaw"], .08)
        self.assertAlmostEqual(actor.controls["pitch"], .04)
        cursor.assert_called_with(False)
        raylib.is_window_focused.return_value = False
        player.loop()
        self.assertFalse(actor.controls.get("fire", False))
        self.assertEqual(actor.controls.get("z", 0), 0)
        raylib.is_window_focused.return_value = True
        player.loop()
        self.assertFalse(actor.controls["fire"])
        raylib.get_mouse_delta.assert_not_called()

    @patch("UserComponents.cells.ui_base.pointers")
    @patch("UserComponents.cells.ui_base.rl.is_window_focused", return_value=True)
    def test_menu_touch_runs_once_per_press(self, _focused, sample):
        canvas = Canvas()
        canvas.item = SimpleNamespace(game=SimpleNamespace(touch_enabled=True))
        clicks = []
        canvas.controls = [(rl.Rectangle(0, 0, 100, 100), lambda: clicks.append(True))]
        sample.return_value = {2: (20, 20)}
        canvas.loop()
        canvas.loop()
        self.assertEqual(clicks, [True])
        sample.return_value = {}
        canvas.loop()
        sample.return_value = {2: (20, 20)}
        canvas.loop()
        self.assertEqual(clicks, [True, True])

    def test_onscreen_keyboard_edits_name_and_ip_with_length_limits(self):
        screen = MenuScreen()
        screen.focus = "ip"
        screen.ip = "192.168."
        screen.edit_text("0.4")
        self.assertEqual(screen.ip, "192.168.0.4")
        screen.focus = "name"
        screen.name = ""
        screen.edit_text("A"*30)
        self.assertEqual(len(screen.name), 20)


if __name__ == "__main__":
    unittest.main()
