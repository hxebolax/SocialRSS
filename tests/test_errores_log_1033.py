# -*- coding: utf-8 -*-
"""Errores del registro de la 1.0.33: cortes de red de Bluesky, ruido de asyncio en Windows,
cuenta de X bloqueada y resumen del año que el servidor no prepara."""
import logging

import app.services.mastodon.mastodon_anual as ma
from app.core import task_manager as tm
from app.core.logger import _FiltroProactorWindows


class NetworkError(Exception):
    pass


class ConnectError(Exception):
    pass


def _envuelto():
    try:
        try:
            raise ConnectError("[Errno 11001] getaddrinfo failed")
        except ConnectError as c:
            raise NetworkError() from c
    except NetworkError as e:
        return e


def test_corte_de_red_envuelto_es_pasajero_y_tiene_texto():
    e = _envuelto()
    assert tm._es_error_transitorio(e)
    assert "getaddrinfo" in tm._resumen_error(e)


def test_error_real_durante_corte_no_se_oculta():
    try:
        try:
            raise ConnectError("getaddrinfo failed")
        except ConnectError:
            raise KeyError("campo")
    except KeyError as e:
        assert not tm._es_error_transitorio(e)


def _registro(exc, msg="Exception in callback _ProactorBasePipeTransport._call_connection_lost()"):
    rec = logging.LogRecord("asyncio", logging.ERROR, "x", 1, msg, (), (type(exc), exc, None))
    return rec


def test_filtro_proactor_descarta_solo_el_falso_error():
    f = _FiltroProactorWindows()
    falso = OSError(22, "argumento no válido")
    falso.winerror = 10022
    assert not f.filter(_registro(falso))
    assert f.filter(_registro(falso, "Otra cosa"))
    assert f.filter(_registro(ValueError("x")))


def test_x_cuenta_bloqueada_no_se_confunde_con_transaccion():
    from app.services.x.x_sesion import _SesionMixin

    class AccountLocked(Exception):
        pass

    e = AccountLocked("x.com redirected to /account/access instead of serving the app, so the "
                      "X-Client-Transaction-Id handshake cannot be performed.")
    assert _SesionMixin._es_bloqueo(e)
    assert "bloqueada" in _SesionMixin._mensaje_error(e)
    assert _SesionMixin._es_diagnosticado(e)


def test_texto_ineligible_distingue_temporada_y_requisitos():
    sin_temporada = ma.texto_estado_resumen("ineligible", 2026, None)
    assert "administrador" in sin_temporada
    requisitos = ma.texto_estado_resumen("ineligible", 2026, 2026)
    assert "hashtag" in requisitos
    assert "hashtag" in ma.texto_estado_resumen("ineligible", 2026, "?")


class _Cliente:
    def __init__(self, estados, campania=2026):
        self.estados = estados
        self.campania = campania

    def annual_report_state(self, anio):
        return {"state": self.estados.get(anio, "ineligible")}

    def instance_v2(self):
        return {"wrapstodon": self.campania}


class _Ctx:
    def is_cancelled(self):
        return False


class _Srv(ma._AnualMixin):
    def __init__(self, c):
        self.c = c

    def obtener_cliente(self, a):
        return self.c

    def _api(self, c, n):
        return getattr(c, n)


def _estado(monkeypatch, cliente):
    monkeypatch.setattr(ma.task_manager, "start_task",
                        lambda f, callback=None, pass_context=True: callback(f(_Ctx()), None))
    monkeypatch.setattr(ma._AnualMixin, "_anio_actual", staticmethod(lambda: 2026))
    salida = {}
    _Srv(cliente).resumen_anual_estado_async(1, callback=lambda r, e: salida.update(r=r, e=e))
    return salida["r"]


def test_ofrece_resumen_antiguo_ya_generado(monkeypatch):
    r = _estado(monkeypatch, _Cliente({2024: "available"}))
    assert r["anio"] == 2024 and r["estado"] == "available"
    assert r["campania"] == 2026
    assert "2024" in ma.pregunta_resumen_anterior(r, r["anio"])


def test_sin_temporada_activa(monkeypatch):
    r = _estado(monkeypatch, _Cliente({}, campania=None))
    assert r["anio"] == 2026 and r["campania"] is None
