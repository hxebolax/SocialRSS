# -*- coding: utf-8 -*-
"""Conversaciones (petición de usuarios 2026-12-13):

- Mastodon: Ctrl+Mayús+V puede abrir la conversación como BUFFER con el cursor en la publicación
  de origen (opción "conversacion_como_buffer", como en Bluesky y W Social).
- Visores de conversación: Intro abre los enlaces como en los buffers (uno directo, varios a
  elegir) y las teclas son las del editor de atajos, no las de fábrica escritas a mano.
"""
import wx

from app.core import config_manager as cm
from app.ui import visor_teclas
from app.ui.shortcut_manager import shortcut_manager


def test_opcion_por_defecto_desactivada_en_mastodon():
    assert cm.DEFAULTS["mastodon"]["conversacion_como_buffer"] is False


class _Frame:
    active_mastodon_account_id = 3


def _mixin(monkeypatch, opcion, existe=True):
    from app.ui import mf_publicacion as mod
    monkeypatch.setattr(mod.config, "get", lambda s, k, d=None: opcion
                        if (s, k) == ("mastodon", "conversacion_como_buffer") else d)
    monkeypatch.setattr(mod.db, "query_one", lambda sql, p=(): ("111",) if existe else None)
    llamadas = []
    m = mod._Mf_publicacion.__new__(mod._Mf_publicacion)
    m._anadir_buffer_conversacion = lambda db_id, enfocar=False: llamadas.append(("buffer", db_id, enfocar))
    m._on_ver_detalles_toot = lambda db_id: llamadas.append(("visor", db_id))
    return m, llamadas


def test_mastodon_abre_el_visor_por_defecto(monkeypatch):
    m, llamadas = _mixin(monkeypatch, False)
    m._ver_conversacion_mastodon("3:111")
    assert llamadas == [("visor", "3:111")]


def test_mastodon_como_buffer_con_cursor(monkeypatch):
    m, llamadas = _mixin(monkeypatch, True)
    m._ver_conversacion_mastodon("3:111")
    assert llamadas == [("buffer", "3:111", True)]


def test_mastodon_sin_publicacion_guardada_cae_al_visor(monkeypatch):
    m, llamadas = _mixin(monkeypatch, True, existe=False)
    m._ver_conversacion_mastodon("3_notif9")
    assert llamadas == [("visor", "3_notif9")]


def test_enlaces_de_html_sin_menciones_ni_hashtags():
    html = ('<p><span class="h-card"><a href="https://m.s/@ana" class="u-url mention">@ana</a>'
            '</span> mira <a href="https://ejemplo.org/a" rel="nofollow">ejemplo.org/a</a> '
            '<a href="https://m.s/tags/hola" class="mention hashtag">#hola</a> y '
            '<a href="https://otro.net/b">otro</a> <a href="https://ejemplo.org/a">bis</a></p>')
    assert visor_teclas.urls_de_html(html) == ["https://ejemplo.org/a", "https://otro.net/b"]


def test_enlaces_de_texto_sin_puntuacion_final():
    assert visor_teclas.urls_de_texto("Lee https://a.com/x. Y https://b.org/y, https://a.com/x") == \
        ["https://a.com/x", "https://b.org/y"]


class _Ev:
    def __init__(self, tecla, mods=0):
        self._t, self._m = tecla, mods

    def GetKeyCode(self):
        return self._t

    def GetModifiers(self):
        return self._m


def test_teclas_del_editor_de_atajos(monkeypatch):
    admitidas = ("responder", "favorito", "menu")
    assert visor_teclas.accion_de_tecla(_Ev(ord("R"), wx.MOD_CONTROL), admitidas) == "responder"
    assert visor_teclas.accion_de_tecla(_Ev(ord("B"), wx.MOD_CONTROL), admitidas) == "favorito"
    assert visor_teclas.accion_de_tecla(_Ev(wx.WXK_WINDOWS_MENU), admitidas) == "menu"
    # Una acción que el visor no sabe hacer no se dispara.
    assert visor_teclas.accion_de_tecla(_Ev(ord("T"), wx.MOD_CONTROL), admitidas) is None
    # Si el usuario cambia la tecla de favorito, el visor usa la nueva y no la de fábrica.
    monkeypatch.setitem(shortcut_manager._shortcuts, "pub_boost_like", "Alt+F")
    assert visor_teclas.accion_de_tecla(_Ev(ord("F"), wx.MOD_ALT), admitidas) == "favorito"
    assert visor_teclas.accion_de_tecla(_Ev(ord("B"), wx.MOD_CONTROL), admitidas) is None
    assert visor_teclas.con_tecla("Me gusta", "favorito") == "Me gusta (Alt+F)"


def test_abrir_enlaces_uno_o_ninguno(monkeypatch):
    import app.core.privacy as privacy
    abiertos, avisos = [], []
    monkeypatch.setattr(privacy, "abrir_url", lambda u: abiertos.append(u))
    monkeypatch.setattr(visor_teclas, "speak", lambda t, interrupt=False: avisos.append(t))
    visor_teclas.abrir_enlaces(None, ["https://ejemplo.org/a"])
    assert abiertos == ["https://ejemplo.org/a"]
    visor_teclas.abrir_enlaces(None, [])
    assert abiertos == ["https://ejemplo.org/a"] and "No hay enlaces" in avisos[-1]
