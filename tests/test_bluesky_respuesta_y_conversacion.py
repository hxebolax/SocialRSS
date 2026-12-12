# -*- coding: utf-8 -*-
"""Bluesky / W Social (petición de usuario 2026-12-12):

- En la lista no se veía que un mensaje era una respuesta: la opción "Decir a quién responde"
  existía pero venía desactivada. Ahora viene activada (migración única que respeta a quien luego
  la desactive) y también funciona en Linux.
- Ver conversación (Ctrl+Mayús+V) puede abrir la conversación como buffer con el cursor en la
  publicación de origen (opción "conversacion_como_buffer").
"""
import json

from app.core import config_manager as cm
from app.core.config_manager import config
from app.gtk import lectura


def _cargar(tmp_path, contenido):
    ruta = tmp_path / "settings.json"
    ruta.write_text(json.dumps(contenido), encoding="utf-8")
    c = cm.ConfigManager.__new__(cm.ConfigManager)
    cm.ConfigManager.__init__(c)
    c.file_path = ruta
    c.load()
    return c


def test_migracion_activa_decir_a_quien_responde_una_vez(tmp_path):
    c = _cargar(tmp_path, {"bluesky": {"prefijo_respuesta": False},
                           "wsocial": {"prefijo_respuesta": False}})
    for red in ("bluesky", "wsocial"):
        assert c.settings[red]["prefijo_respuesta"] is True
        assert c.settings[red]["prefijo_respuesta_revisado"] is True
        assert c.settings[red]["conversacion_como_buffer"] is False


def test_migracion_respeta_a_quien_la_desactivo_despues(tmp_path):
    c = _cargar(tmp_path, {"bluesky": {"prefijo_respuesta": False, "prefijo_respuesta_revisado": True}})
    assert c.settings["bluesky"]["prefijo_respuesta"] is False


def test_instalacion_nueva_lo_trae_activado():
    assert cm.DEFAULTS["bluesky"]["prefijo_respuesta"] is True
    assert cm.DEFAULTS["wsocial"]["prefijo_respuesta"] is True
    assert cm.DEFAULTS["x"]["prefijo_respuesta"] is False  # X no cambia


def test_gtk_antepone_a_quien_responde(monkeypatch):
    valores = {"bluesky": {"prefijo_respuesta": True}}
    monkeypatch.setattr(config, "get", lambda s, k, d=None: valores.get(s, {}).get(k, d)
                        if s != "accessibility" else "")
    campos = lectura.campos_post_at("Aurora", "aurora", "Hola", "", "", "", 0, 0, 0, 0, False,
                                    clave="bluesky_post", respuesta="En respuesta a @luis",
                                    red="bluesky")
    assert campos["content"] == "En respuesta a @luis: Hola"
    assert campos["reply_to"] == "En respuesta a @luis"


def test_gtk_no_antepone_si_esta_desactivado_o_en_la_plantilla(monkeypatch):
    valores = {"bluesky": {"prefijo_respuesta": False}}
    monkeypatch.setattr(config, "get", lambda s, k, d=None: valores.get(s, {}).get(k, d)
                        if s != "accessibility" else "")
    campos = lectura.campos_post_at("Aurora", "aurora", "Hola", "", "", "", 0, 0, 0, 0, False,
                                    clave="bluesky_post", respuesta="En respuesta a @luis",
                                    red="bluesky")
    assert campos["content"] == "Hola"
    valores["bluesky"]["prefijo_respuesta"] = True
    monkeypatch.setattr(config, "get", lambda s, k, d=None: "{author}: {reply_to}. {content}"
                        if s == "accessibility" else valores.get(s, {}).get(k, d))
    campos = lectura.campos_post_at("Aurora", "aurora", "Hola", "", "", "", 0, 0, 0, 0, False,
                                    clave="bluesky_post", respuesta="En respuesta a @luis",
                                    red="bluesky")
    assert campos["content"] == "Hola"  # ya va en su campo {reply_to}


class _Frame:
    active_bluesky_account_id = 7
    _modo_lista = "bluesky_timeline"


def _ctrl(monkeypatch, opcion, existe=True):
    from app.ui import bluesky_controller_acciones as mod
    monkeypatch.setattr(mod.config, "get", lambda s, k, d=None: opcion
                        if (s, k) == ("bluesky", "conversacion_como_buffer") else d)
    consultas = []

    def _query_one(sql, params=()):
        consultas.append((sql, params))
        if "SELECT uri" in sql:
            return ("at://did:plc:x/app.bsky.feed.post/1",)
        return (params[0],) if existe else None
    monkeypatch.setattr(mod.db, "query_one", _query_one)
    llamadas = []
    c = mod._AccionesMixin.__new__(mod._AccionesMixin)
    c.f = _Frame()
    c.crear_buffer_conversacion = lambda db_id, enfocar=False: llamadas.append(("buffer", db_id, enfocar))
    c.ver_hilo_uri = lambda uri: llamadas.append(("visor", uri))
    return c, llamadas, consultas


def test_ver_conversacion_abre_el_visor_por_defecto(monkeypatch):
    c, llamadas, _ = _ctrl(monkeypatch, False)
    c.ver_hilo("7:at://did:plc:x/app.bsky.feed.post/1")
    assert llamadas == [("visor", "at://did:plc:x/app.bsky.feed.post/1")]


def test_ver_conversacion_como_buffer_con_cursor(monkeypatch):
    c, llamadas, consultas = _ctrl(monkeypatch, True)
    c.ver_hilo("7:at://did:plc:x/app.bsky.feed.post/1")
    assert llamadas == [("buffer", "7:at://did:plc:x/app.bsky.feed.post/1", True)]
    assert consultas[-1][1] == ("7:at://did:plc:x/app.bsky.feed.post/1",)


def test_como_buffer_sin_publicacion_en_cache_cae_al_visor(monkeypatch):
    c, llamadas, _ = _ctrl(monkeypatch, True, existe=False)
    c.ver_hilo("notif-1")
    assert llamadas == [("visor", "at://did:plc:x/app.bsky.feed.post/1")]
