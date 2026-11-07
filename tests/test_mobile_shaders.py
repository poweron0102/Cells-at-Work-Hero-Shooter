import unittest
from unittest.mock import patch

from UserComponents.cells import model_lighting, scenery
from UserComponents.cells.shaders import shader_sources


class MobileShaderTests(unittest.TestCase):
    def test_all_game_shaders_have_es_attributes_varyings_and_fragment_output(self):
        for vertex, fragment in ((model_lighting.VERTEX, model_lighting.FRAGMENT),
                                 (scenery.VERTEX, scenery.FRAGMENT),
                                 (scenery.SKY_VERTEX, scenery.SKY_FRAGMENT)):
            with self.subTest(vertex=vertex[:70]):
                vs, fs = shader_sources(vertex, fragment, es=True)
                self.assertTrue(vs.startswith("#version 100"))
                self.assertIn("precision highp float;", fs)
                self.assertIn("attribute vec3 vertexPosition", vs)
                self.assertIn("varying ", fs)
                self.assertIn("gl_FragColor =", fs)
                self.assertNotIn("finalColor", fs)
                self.assertNotRegex(vs+fs, r"(?m)^(in|out) ")

    @patch("UserComponents.cells.shaders.rl.rl_get_version", return_value=3)
    def test_renderer_selects_es_without_changing_pc_shader_source(self, _version):
        self.assertTrue(shader_sources(model_lighting.VERTEX, model_lighting.FRAGMENT)[0].startswith("#version 100"))
        self.assertEqual(shader_sources(model_lighting.VERTEX, model_lighting.FRAGMENT, es=False),
                         (model_lighting.VERTEX, model_lighting.FRAGMENT))
