# -*- coding: utf-8 -*-
"""Mastodon 5.0 (API 12): filtros de Inicio en el servidor y aviso de impulsos propios ocultos.
Solo se activan si la instancia lo admite; en servidores anteriores todo sigue igual."""
import builtins
import json

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

_ESTADO = {
    "id": "1", "created_at": "2026-12-03T12:34:31.000Z", "in_reply_to_id": None, "sensitive": False,
    "spoiler_text": "", "visibility": "public", "language": "es", "uri": "x", "url": "x",
    "replies_count": 0, "reblogs_count": 0, "favourites_count": 0, "content": "<p>hola</p>",
    "reblog": None, "account": {"id": "1", "username": "a", "acct": "a", "display_name": "A",
                                "created_at": "2024-01-01T00:00:00.000Z", "note": "", "url": "x",
                                "emojis": [], "fields": []},
    "media_attachments": [], "mentions": [], "tags": [], "emojis": [], "card": None, "poll": None,
}


class _Resp:
    def __init__(self, cuerpo):
        self.status_code = 200
        self.ok = True
        self.headers = {"content-type": "application/json"}
        self._cuerpo = cuerpo
        self.content = json.dumps(cuerpo).encode()
        self.text = self.content.decode()
        self.links = {}
        self.reason = "OK"

    def json(self, **kw):
        return json.loads(self.text, **kw)


def _cliente(peticiones, respuesta):
    from mastodon import Mastodon
    c = Mastodon(access_token="x", api_base_url="https://ejemplo.invalid", version_check_mode="none")

    def falso(metodo, url, **kw):
        peticiones.append((metodo, url, kw.get("params") or kw.get("data")))
        return _Resp(respuesta)
    c.session.request = falso
    return c


def _mixin():
    import app.services.mastodon.mastodon_timelines as mt
    for nombre in dir(mt):
        obj = getattr(mt, nombre)
        if isinstance(obj, type) and hasattr(obj, "exclusiones_inicio"):
            return obj
    raise AssertionError("no se encontró el mixin de cronologías")


def test_exclusiones_solo_con_api_12(monkeypatch):
    from app.core.config_manager import config
    Mixin = _mixin()
    valores = {("mastodon", "show_boosts"): False, ("mastodon", "show_replies"): True}
    monkeypatch.setattr(config, "get", lambda s, k, d=None: valores.get((s, k), d))
    s = Mixin.__new__(Mixin)
    s.version_api = lambda _a: 11
    assert s.exclusiones_inicio(1) == {}
    s.version_api = lambda _a: 12
    assert s.exclusiones_inicio(1) == {"exclude_reblogs": "true"}
    valores[("mastodon", "show_boosts")] = True
    assert s.exclusiones_inicio(1) == {}


def test_inicio_con_exclusiones_devuelve_status():
    Mixin = _mixin()
    s = Mixin.__new__(Mixin)
    peticiones = []
    c = _cliente(peticiones, [_ESTADO])
    res = s._inicio_con_exclusiones(c, {"limit": 40, "max_id": None}, {"exclude_reblogs": "true"})
    assert peticiones and peticiones[0][1].endswith("/api/v1/timelines/home")
    assert peticiones[0][2]["exclude_reblogs"] == "true" and "max_id" not in peticiones[0][2]
    assert res[0].id == "1" and res[0].account.acct == "a"


def test_aviso_impulsos_propios_una_sola_vez(monkeypatch):
    from app.core.config_manager import config
    from app.services.mastodon import mastodon_cuentas
    import app.core.speech as speech
    guardado = {}
    monkeypatch.setattr(config, "get", lambda s, k, d=None: guardado.get((s, k), d))
    monkeypatch.setattr(config, "set", lambda s, k, v: guardado.__setitem__((s, k), v))
    avisos = []
    monkeypatch.setattr(speech, "notificar", lambda t, titulo=None: avisos.append(t))
    Clase = next(getattr(mastodon_cuentas, n) for n in dir(mastodon_cuentas)
                 if isinstance(getattr(mastodon_cuentas, n), type)
                 and hasattr(getattr(mastodon_cuentas, n), "_avisar_impulsos_propios_ocultos"))
    s = Clase.__new__(Clase)

    class _C:
        def __init__(self, valor):
            self.valor = valor

        def preferences(self):
            return {"displaying:own:boosts": self.valor}
    s.version_api = lambda _a: 11
    assert s._avisar_impulsos_propios_ocultos(1, _C(False)) is False   # servidor anterior
    s.version_api = lambda _a: 12
    assert s._avisar_impulsos_propios_ocultos(1, _C(True)) is False    # no los oculta
    assert s._avisar_impulsos_propios_ocultos(1, _C(False)) is True
    assert s._avisar_impulsos_propios_ocultos(1, _C(False)) is False   # ya avisado
    assert len(avisos) == 1


def test_filtro_todos_oculta_citas_y_directos(monkeypatch):
    from app.core.config_manager import config
    from app.services.mastodon import filtro_todos as ft
    valores = {"show_boosts": True, "show_replies": True, "show_quotes": False, "show_direct_home": False}
    monkeypatch.setattr(config, "get", lambda sec, clave, defecto=None: valores.get(clave, defecto)
                        if sec == "mastodon" else defecto)
    o = ft.ocultos()
    assert o == {"boosts": False, "replies": False, "quotes": True, "direct": True}
    assert ft.se_oculta(o, "", "", '{"state": "accepted"}', "public")
    assert ft.se_oculta(o, "", "", None, "direct")
    assert not ft.se_oculta(o, "Ana", "123", None, "public")
    assert ft.exclusiones_servidor() == {"exclude_quotes": "true", "exclude_direct": "true"}
    sql = ft.condicion_sql(o)
    assert "quote_json" in sql and "visibility" in sql and "reblog_by_name" not in sql


def test_condicion_sql_valida_en_sqlite():
    import sqlite3
    from app.services.mastodon import filtro_todos as ft
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE s (reblog_by_name, in_reply_to_id, quote_json, visibility)")
    con.executemany("INSERT INTO s VALUES (?,?,?,?)", [
        (None, None, None, "public"), ("Ana", None, None, "public"), (None, "9", None, "public"),
        (None, None, '{"x": 1}', "public"), (None, None, None, "direct")])
    todo = {"boosts": True, "replies": True, "quotes": True, "direct": True}
    n = con.execute("SELECT COUNT(*) FROM s WHERE 1=1" + ft.condicion_sql(todo, "s")).fetchone()[0]
    assert n == 1


def test_busqueda_necesita_un_termino_positivo():
    from app.services.mastodon.mastodon_social import busqueda_con_terminos, _codigo_http
    assert busqueda_con_terminos("gatos -perros")
    assert not busqueda_con_terminos("")
    assert not busqueda_con_terminos("  -perros -lobos ")
    from mastodon.errors import MastodonAPIError
    assert _codigo_http(MastodonAPIError("Mastodon API returned error", 400, "Bad Request", "x")) == 400
    assert _codigo_http(ValueError("nada")) == 0


def test_limites_de_colecciones_del_servidor():
    from app.services.mastodon import mastodon_colecciones as col
    assert col.limites_de_configuracion({}) == col.limites_por_defecto()
    lim = col.limites_de_configuracion({"collections": {"max_items": 3, "max_name_length": 60,
                                                        "max_description_length": 200}})
    assert lim == {"max_items": 3, "max_nombre": 60, "max_descripcion": 200}
    assert col.validar_datos_coleccion({"name": "x" * 50}, lim) is None
    assert col.validar_datos_coleccion({"name": "x" * 50}) is not None
    assert col.validar_datos_coleccion({"name": "ok"}, lim, n_cuentas=4) is not None
    assert col.validar_datos_coleccion({"name": "ok"}, lim, n_cuentas=3) is None


def test_notificaciones_de_respaldo():
    from app.services.mastodon import notif_respaldo as nr
    assert nr.parametros(9) == {}
    assert "quote" in nr.parametros(10)["supported_types"]
    fb = nr.extraer({"fallback": {"title": "<p>Ana te ha <b>saludado</b></p>",
                                  "summary": "Usa la web para verlo.", "details": None}})
    assert fb == {"title": "Ana te ha saludado", "summary": "Usa la web para verlo."}
    assert nr.texto(fb) == "Ana te ha saludado. Usa la web para verlo"
    assert nr.extraer({"type": "mention"}) == {}


def test_prefijos_cubren_los_tipos_admitidos():
    from app.services.mastodon.notif_respaldo import TIPOS_ADMITIDOS
    from app.ui.ui_helpers import prefijo_notificacion_mastodon
    for t in TIPOS_ADMITIDOS:
        assert prefijo_notificacion_mastodon(t) != "[{0}]".format(t.upper()), t
