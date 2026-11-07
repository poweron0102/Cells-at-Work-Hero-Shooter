"""Select GLSL for the active renderer, independently of input mode."""
import re
import pyray as rl


def shader_sources(vertex, fragment, *, es=None):
    # raylib: RL_OPENGL_ES_20 == 3, RL_OPENGL_ES_30 == 4.
    if es is None:
        es = rl.rl_get_version() in (3, 4)
    if not es:
        return vertex, fragment
    def convert(source, is_vertex):
        source = source.replace("#version 330", "#version 100\nprecision highp float;")
        source = re.sub(r"^in ", "attribute " if is_vertex else "varying ", source, flags=re.MULTILINE)
        source = re.sub(r"^out ", "varying ", source, flags=re.MULTILINE) if is_vertex else source
        if not is_vertex:
            source = source.replace("out vec4 finalColor;", "").replace("finalColor", "gl_FragColor")
        return source
    return convert(vertex, True), convert(fragment, False)
