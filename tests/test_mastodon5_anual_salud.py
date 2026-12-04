# -*- coding: utf-8 -*-
"""Mastodon: resumen del año (P2), salud del servidor (M7) y preferencias de Inicio de 5.0 (M2).

Clientes falsos, sin red y sin abrir ventanas. Cada función solo se activa si el servidor la
admite; con servidores anteriores hay un mensaje claro, nunca un error técnico."""
import builtins
import json
import threading

import pytest

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

from mastodon.errors import MastodonAPIError, MastodonNotFoundError  # noqa: E402

from app.services.mastodon import mastodon_anual as ma  # noqa: E402
from app.services.mastodon import mastodon_salud as ms  # noqa: E402


# ---------------------------------------------------------------- utilidades
class _Ctx:
    def __init__(self):
        self.cancel_event = threading.Event()

    def is_cancelled(self):
        return self.cancel_event.is_set()


@pytest.fixture
def sincrono(monkeypatch):
    """Ejecuta las tareas de fondo en el acto y guarda (resultado, error) del callback."""
    from app.core.task_manager import task_manager

    def _start(func, *a, callback=None, pass_context=True, **kw):
        try:
            res, err = func(_Ctx()), None
        except Exception as e:  # noqa: BLE001
            res, err = None, e
        if callback:
            callback(res, err)
        return "t"
    monkeypatch.setattr(task_manager, "start_task", _start)


class _Servicio(ma._AnualMixin, ms._SaludServidorMixin):
    _ESPERAS_RESUMEN = (0, 0, 0)

    def __init__(self, cliente, api=8):
        self.cliente, self.api = cliente, api
        self._prefs_cache = {}

    def obtener_cliente(self, account_id):
        return self.cliente

    def version_api(self, account_id):
        return self.api

    @staticmethod
    def _api(client, nombre):
        return getattr(client, nombre)

    @staticmethod
    def _admin_peticion_directa(client, metodo, ruta, parametros=None):
        return client.peticion(metodo, ruta)

    def _admin_tarea(self, account_id, operacion, callback=None, escritura=False):
        from app.core.task_manager import task_manager
        task_manager.start_task(lambda ctx: operacion(self.obtener_cliente(account_id)), callback=callback)


def _no_encontrado():
    return MastodonNotFoundError("Mastodon API returned error", 404, "Not Found", "Record not found")


def _prohibido():
    return MastodonAPIError("Mastodon API returned error", 403, "Forbidden", "This action is not allowed")


_RESUMEN_V1 = {
    "annual_reports": [{
        "year": 2025, "schema_version": 1, "share_url": "https://ej.invalid/wrapstodon/x",
        "data": {
            "archetype": "booster",
            "type_distribution": {"total": 120, "reblogs": 70, "replies": 30, "standalone": 20},
            "top_statuses": {"by_reblogs": "11", "by_favourites": "12", "by_replies": None},
            "most_used_apps": [{"name": "SocialRSS", "count": 90}],
            "commonly_interacted_with_accounts": [{"account_id": "2", "count": 7}],
            "time_series": [{"month": m, "statuses": 5 if m != 4 else 30, "following": 1, "followers": 2}
                            for m in range(1, 13)],
            "top_hashtags": [{"name": "accesibilidad", "count": 9}, {"name": "nvda", "count": 1}],
            "most_reblogged_accounts": [{"account_id": "3", "count": 4}],
            "percentiles": {"statuses": 87.5},
        },
    }],
    "accounts": [{"id": "2", "acct": "ana@ej.invalid"}, {"id": "3", "acct": "luis"}],
    "statuses": [
        {"id": "11", "content": "<p>Hola <b>mundo</b></p>", "reblogs_count": 15, "favourites_count": 3,
         "replies_count": 1, "url": "https://ej.invalid/@yo/11"},
        {"id": "12", "content": "<p>Otra</p>", "reblogs_count": 1, "favourites_count": 40,
         "replies_count": 0, "url": ""},
    ],
}

_RESUMEN_V2 = {
    "annual_reports": [{
        "year": 2026, "schema_version": 2, "share_url": None,
        "data": {"archetype": "oracle", "top_statuses": {"by_reblogs": None},
                 "time_series": [{"month": 12, "statuses": 42, "followers": 8}],
                 "top_hashtags": []},
    }],
    "accounts": [], "statuses": [],
}


# ---------------------------------------------------------------- resumen del año: formato
def test_serializar_y_formatear_esquema_1():
    d = ma.serializar_resumen_anual(_RESUMEN_V1, 2025)
    assert d["anio"] == 2025 and d["esquema"] == 1
    assert d["publicaciones"] == 85 and d["seguidores_nuevos"] == 24 and d["seguidos_nuevos"] == 12
    assert d["mes_mas_activo"] == (4, 30)
    assert d["cuentas_respuestas"] == [("@ana@ej.invalid", 7)]
    assert d["destacadas"]["impulsos"]["texto"] == "Hola mundo"
    texto = ma.formatear_resumen_anual(d)
    assert "Tu resumen de 2025 en Mastodon." in texto
    assert "Impulsor" in texto
    assert "70 impulsos" in texto and "20 publicaciones propias" in texto
    assert "Ganaste 24 seguidores nuevos." in texto
    assert "Tu mes más activo fue abril, con 30 publicaciones." in texto
    assert "87,5 %" in texto
    assert "#accesibilidad (9 veces), #nvda (1 vez)" in texto
    assert "@ana@ej.invalid (7 veces)" in texto
    assert "Tu publicación más impulsada (15 impulsos): Hola mundo" in texto
    assert "Tu publicación con más favoritos (40 favoritos): Otra" in texto
    assert "https://ej.invalid/wrapstodon/x" in texto


def test_serializar_esquema_2_y_vacio():
    d = ma.serializar_resumen_anual(_RESUMEN_V2, 2026)
    assert d["publicaciones"] == 42 and d["seguidores_nuevos"] == 8
    assert d["seguidos_nuevos"] is None and d["mes_mas_activo"] is None and d["tipos"] is None
    texto = ma.formatear_resumen_anual(d)
    assert "Oráculo" in texto and "Publicaste 42 veces" in texto
    assert "seguir a" not in texto
    assert ma.serializar_resumen_anual({"annual_reports": []}, 2026) is None


def test_textos_de_estado():
    assert "no ofrece el resumen" in ma.texto_estado_resumen("no_disponible", 2026)
    assert "2026" in ma.texto_estado_resumen("ineligible", 2026)
    assert "unos minutos" in ma.texto_estado_resumen("generating", 2026)


# ---------------------------------------------------------------- resumen del año: flujo
class _ClienteAnual:
    def __init__(self, estados, informe=None):
        self.estados = dict(estados)     # año -> estado o lista de estados sucesivos (o excepción)
        self.informe, self.generados, self.leidos = informe, [], []

    def annual_report_state(self, anio):
        e = self.estados.get(anio, "ineligible")
        if isinstance(e, list):
            e = e.pop(0) if len(e) > 1 else e[0]
        if isinstance(e, Exception):
            raise e
        return {"state": e}

    def annual_report_generate(self, anio):
        self.generados.append(anio)
        return {}

    def annual_report(self, anio):
        return self.informe

    def annual_report_read(self, anio):
        self.leidos.append(anio)


def test_admite_resumen_solo_con_api_8():
    assert _Servicio(None, api=8).admite_resumen_anual(1) is True
    assert _Servicio(None, api=7).admite_resumen_anual(1) is False
    assert _Servicio(None, api=0).admite_resumen_anual(1) is False


def test_estado_ofrece_el_anio_anterior(sincrono, monkeypatch):
    srv = _Servicio(_ClienteAnual({2026: "ineligible", 2025: "available"}))
    monkeypatch.setattr(srv, "_anio_actual", lambda: 2026)
    out = []
    srv.resumen_anual_estado_async(1, callback=lambda r, e: out.append((r, e)))
    r, e = out[0]
    assert e is None and r["anio"] == 2025 and r["estado"] == "available" and r["estado_actual"] == "ineligible"


def test_estado_servidor_sin_resumen_no_es_error(sincrono, monkeypatch):
    srv = _Servicio(_ClienteAnual({2026: _no_encontrado()}))
    monkeypatch.setattr(srv, "_anio_actual", lambda: 2026)
    out = []
    srv.resumen_anual_estado_async(1, callback=lambda r, e: out.append((r, e)))
    assert out[0] == ({"anio": 2026, "estado": "no_disponible", "anio_actual": 2026,
                       "estado_actual": "no_disponible"}, None)


def test_generar_espera_y_marca_leido(sincrono):
    cli = _ClienteAnual({2026: ["generating", "generating", "available"]}, informe=_RESUMEN_V2)
    srv = _Servicio(cli)
    out = []
    srv.resumen_anual_generar_async(1, 2026, callback=lambda r, e: out.append((r, e)))
    r, e = out[0]
    assert e is None and r["estado"] == "available" and r["datos"]["publicaciones"] == 42
    assert cli.generados == [2026] and cli.leidos == [2026]


def test_generar_agota_la_espera(sincrono):
    cli = _ClienteAnual({2026: ["generating"]})
    out = []
    _Servicio(cli).resumen_anual_generar_async(1, 2026, pedir=False, callback=lambda r, e: out.append((r, e)))
    assert out[0] == ({"estado": "generating", "datos": None}, None)
    assert cli.generados == []


def test_obtener_resumen(sincrono):
    cli = _ClienteAnual({}, informe=_RESUMEN_V1)
    out = []
    _Servicio(cli).resumen_anual_obtener_async(1, 2025, callback=lambda r, e: out.append((r, e)))
    assert out[0][1] is None and out[0][0]["anio"] == 2025 and cli.leidos == [2025]


# ---------------------------------------------------------------- salud del servidor
class _ClienteSalud:
    def __init__(self, respuesta):
        self.respuesta, self.rutas = respuesta, []

    def peticion(self, metodo, ruta):
        self.rutas.append((metodo, ruta))
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


_CHECKS = [
    {"key": "rules", "status": "ok", "ignored": True, "severity": "info", "category": "setup",
     "checked_at": "2026-12-01T10:00:00Z", "title": "Reglas", "explanation": "Hay reglas.", "setup_url": None},
    {"key": "sidekiq", "status": "failing", "ignored": False, "severity": "error", "category": "system",
     "checked_at": "2026-12-01T10:00:00Z", "title": "Sidekiq", "explanation": "<p>La cola <b>default</b> no corre.</p>",
     "setup_url": "https://docs.joinmastodon.org/admin/setup/"},
    {"key": "elastic", "status": "warning", "ignored": False, "severity": "warning", "category": "search",
     "checked_at": None, "title": "Búsqueda", "explanation": "", "setup_url": ""},
]


def test_salud_lista_ordenada_y_legible(sincrono):
    cli = _ClienteSalud(_CHECKS)
    out = []
    _Servicio(cli).admin_salud_servidor_async(1, callback=lambda r, e: out.append((r, e)))
    items, err = out[0]
    assert err is None and cli.rutas == [("GET", "/api/v2/admin/server_checks")]
    assert [c["clave"] for c in items] == ["sidekiq", "elastic", "rules"]
    linea = ms.linea_comprobacion(items[0])
    assert linea.startswith("Error, Sidekiq: La cola default no corre.")
    assert "con problemas" in linea and "guía de configuración" in linea
    assert "ignorada" in ms.linea_comprobacion(items[2])
    det = ms.detalle_comprobacion(items[0])
    assert "Gravedad: Error" in det and "https://docs.joinmastodon.org/admin/setup/" in det


@pytest.mark.parametrize("error", [_no_encontrado(), _prohibido()])
def test_salud_no_disponible_da_mensaje_claro(sincrono, error):
    out = []
    _Servicio(_ClienteSalud(error)).admin_salud_servidor_async(1, callback=lambda r, e: out.append((r, e)))
    res, err = out[0]
    assert res is None and isinstance(err, ms.SaludNoDisponibleError)
    assert str(err) == ("Tu servidor no ofrece las comprobaciones de salud (requiere Mastodon 5.0 y "
                        "permisos de administración).")


def test_salud_otro_error_se_propaga(sincrono):
    out = []
    fallo = MastodonAPIError("Mastodon API returned error", 500, "Internal", "boom")
    _Servicio(_ClienteSalud(fallo)).admin_salud_servidor_async(1, callback=lambda r, e: out.append((r, e)))
    assert out[0][1] is fallo


# ---------------------------------------------------------------- preferencias de Inicio (5.0)
class _ClientePrefs:
    def __init__(self, prefs):
        self.prefs = prefs

    def preferences(self):
        return self.prefs


def test_preferencias_inicio_mastodon_5(sincrono):
    srv = _Servicio(_ClientePrefs({"posting:default:visibility": "public", "displaying:own:boosts": False,
                                   "displaying:own:posts": True}))
    srv._prefs_cache[1] = {"visibility": "public"}
    out = []
    srv.preferencias_inicio_async(1, callback=lambda r, e: out.append((r, e)))
    prefs = out[0][0]
    assert prefs == {"impulsos": False, "publicaciones": True}
    assert srv._prefs_cache[1]["own_boosts"] is False
    lineas = ma.lineas_preferencias_inicio(prefs)
    assert "Tus impulsos en Inicio: ocultos" in lineas
    assert "Tus publicaciones en Inicio: se muestran" in lineas
    assert any("Preferencias, Apariencia" in x for x in lineas)


def test_preferencias_inicio_servidor_antiguo_no_anade_nada(sincrono):
    out = []
    _Servicio(_ClientePrefs({"posting:default:visibility": "public"})).preferencias_inicio_async(
        1, callback=lambda r, e: out.append((r, e)))
    assert out[0][0] == {"impulsos": None, "publicaciones": None}
    assert ma.lineas_preferencias_inicio(out[0][0]) == []
    assert ma.lineas_preferencias_inicio(None) == []


# ---------------------------------------------------------------- rutas reales de Mastodon.py
class _Resp:
    def __init__(self, cuerpo):
        self.status_code, self.ok, self.reason, self.links = 200, True, "OK", {}
        self.headers = {"content-type": "application/json"}
        self.content = json.dumps(cuerpo).encode()
        self.text = self.content.decode()

    def json(self, **kw):
        return json.loads(self.text, **kw)


def test_rutas_de_mastodon_py():
    from mastodon import Mastodon
    from app.services.mastodon.mastodon_admin import _AdminMixin
    c = Mastodon(access_token="x", api_base_url="https://ejemplo.invalid", version_check_mode="none")
    peticiones = []

    def falso(metodo, url, **kw):
        peticiones.append((metodo, url))
        return _Resp({"state": "eligible"} if "state" in url else [])
    c.session.request = falso
    assert c.annual_report_state(2026)["state"] == "eligible"
    _AdminMixin._admin_peticion_directa(c, "GET", "/api/v2/admin/server_checks")
    assert peticiones[0] == ("GET", "https://ejemplo.invalid/api/v1/annual_reports/2026/state")
    assert peticiones[1] == ("GET", "https://ejemplo.invalid/api/v2/admin/server_checks")


# ---------------------------------------------------------------- integración (sin ventanas)
def test_servicio_y_menus_integrados():
    from app.services.mastodon.mastodon_service import MastodonService
    for nombre in ("admite_resumen_anual", "resumen_anual_estado_async", "resumen_anual_generar_async",
                   "resumen_anual_obtener_async", "preferencias_inicio_async", "admin_salud_servidor_async"):
        assert hasattr(MastodonService, nombre), nombre
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    menu_wx = (raiz / "app/ui/mf_navegacion_arbol.py").read_text(encoding="utf-8")
    assert "_on_resumen_anual" in menu_wx and "_on_admin_salud_servidor" in menu_wx
    gtk_menu = (raiz / "app/gtk/aplicacion.py").read_text(encoding="utf-8")
    assert "win.ms-resumen-anual" in gtk_menu and "win.ms-admin-salud" in gtk_menu
    gtk_acc = (raiz / "app/gtk/ventana_mastodon_extra.py").read_text(encoding="utf-8")
    assert '"ms-resumen-anual"' in gtk_acc and '"ms-admin-salud", "DialogoSaludServidor"' in gtk_acc
    gtk_dlg = (raiz / "app/gtk/dialogos_mastodon_admin_extra.py").read_text(encoding="utf-8")
    assert "class DialogoSaludServidor" in gtk_dlg


def test_mixin_wx_tiene_los_manejadores():
    wx = pytest.importorskip("wx")  # noqa: F841
    from app.ui.mf_mastodon_extra import _Mf_mastodon_extra
    for nombre in ("_on_resumen_anual", "_on_admin_salud_servidor", "_mostrar_info_instancia_con_preferencias"):
        assert hasattr(_Mf_mastodon_extra, nombre), nombre
    from app.ui.mastodon_salud_dialog import error_salud
    assert error_salud(ms.SaludNoDisponibleError("x")) == "x"
