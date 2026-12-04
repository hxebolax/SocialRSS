# -*- coding: utf-8 -*-
"""Mastodon 5.0 en el alta de cuentas: estado de la cuenta propia (allow_nonfunctional) y crear
una cuenta desde la autorización OAuth (prompt=create, invite_code). Sin red: clientes falsos."""
import pytest
from mastodon import MastodonAPIError, MastodonNotFoundError

import app.services.mastodon.mastodon_cuentas as cuentas_mod
from app.services.mastodon.mastodon_service import MastodonService
from app.services.mastodon.mastodon_estado_cuenta import (
    CuentaNoFuncionalError, analizar_instancia_o_invitacion, es_cuenta_no_funcional,
    motivo_estado_no_funcional, prompts_soportados, texto_estado_no_funcional, url_con_parametros,
    verificar_credenciales)
from app.core.errors import MastodonServiceError


def _err(codigo):
    return MastodonAPIError("Mastodon API returned error", codigo, "Forbidden", "This action is not allowed")


class _ClienteFalso:
    def __init__(self, error=None, perfil=None, info=None):
        self.error = error
        self.perfil = perfil or {"id": "1", "username": "ana"}
        self.info = info
        self.llamadas = 0

    def account_verify_credentials(self):
        self.llamadas += 1
        if self.error:
            raise self.error
        return self.perfil

    def oauth_authorization_server_info(self):
        if isinstance(self.info, Exception):
            raise self.info
        return self.info if self.info is not None else {}


def _peticion(respuesta):
    registro = []

    def _fn(client, metodo, ruta, parametros=None):
        registro.append((metodo, ruta, dict(parametros or {})))
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta
    _fn.registro = registro
    return _fn


# --------------------------------------------------------------------- M3: estado de la cuenta

def test_cuenta_funcional_no_reintenta():
    pet = _peticion({})
    assert verificar_credenciales(_ClienteFalso(), pet)["username"] == "ana"
    assert pet.registro == []


def test_403_reintenta_con_allow_nonfunctional_y_explica():
    pet = _peticion({"id": "1", "state": {"functional": False, "confirmed": False, "approved": True,
                                          "error": None, "error_code": "pending_confirmation"}})
    with pytest.raises(CuentaNoFuncionalError) as exc:
        verificar_credenciales(_ClienteFalso(error=_err(403)), pet)
    assert pet.registro == [("GET", "/api/v1/accounts/verify_credentials", {"allow_nonfunctional": "true"})]
    assert exc.value.codigo == "pending_confirmation"
    assert str(exc.value) == texto_estado_no_funcional("pending_confirmation")
    assert es_cuenta_no_funcional(exc.value)
    assert isinstance(exc.value, MastodonServiceError)


def test_prefiere_el_texto_traducido_del_servidor():
    state = {"functional": False, "error": "Tu cuenta espera aprobación.", "error_code": "pending_approval"}
    assert motivo_estado_no_funcional(state) == "Tu cuenta espera aprobación."


def test_textos_propios_por_codigo_y_desconocido():
    for codigo in ("pending_confirmation", "pending_approval", "account_deleted", "account_suspended",
                   "memorial", "login_disabled", "2fa_required"):
        assert texto_estado_no_funcional(codigo)
    assert texto_estado_no_funcional("otro") == texto_estado_no_funcional("")
    assert motivo_estado_no_funcional({"functional": True}) is None
    assert motivo_estado_no_funcional(None) is None


def test_servidor_antiguo_relanza_el_403_original():
    original = _err(403)
    # Servidor < 5.0: ignora el parámetro y vuelve a responder 403.
    with pytest.raises(MastodonAPIError) as exc:
        verificar_credenciales(_ClienteFalso(error=original), _peticion(_err(403)))
    assert exc.value is original
    # Respuesta sin `state`: también el error original.
    with pytest.raises(MastodonAPIError) as exc:
        verificar_credenciales(_ClienteFalso(error=original), _peticion({"id": "1"}))
    assert exc.value is original


def test_otros_errores_no_reintentan():
    pet = _peticion({})
    with pytest.raises(MastodonNotFoundError):
        verificar_credenciales(_ClienteFalso(error=MastodonNotFoundError("x", 404, "Not Found", "")), pet)
    with pytest.raises(MastodonAPIError):
        verificar_credenciales(_ClienteFalso(error=_err(401)), pet)
    assert pet.registro == []


def test_reintento_funcional_devuelve_el_perfil():
    perfil = {"id": "7", "username": "ana", "state": {"functional": True}}
    assert verificar_credenciales(_ClienteFalso(error=_err(403)), _peticion(perfil)) is perfil


class _MastodonFalso:
    """Sustituye a la clase Mastodon del módulo de cuentas (sin red)."""
    error_verificar = None
    info = {}

    def __init__(self, **kw):
        self.kw = kw

    @staticmethod
    def create_app(**kw):
        return "cid", "csecret"

    def auth_request_url(self, scopes=None, **kw):
        return "https://ejemplo.social/oauth/authorize?client_id=cid&response_type=code"

    def oauth_authorization_server_info(self):
        return _MastodonFalso.info

    def log_in(self, code=None, scopes=None):
        return "token"

    def account_verify_credentials(self):
        if _MastodonFalso.error_verificar:
            raise _MastodonFalso.error_verificar
        return {"id": "1", "username": "ana"}


@pytest.fixture
def servicio(monkeypatch):
    monkeypatch.setattr(cuentas_mod, "Mastodon", _MastodonFalso)
    _MastodonFalso.error_verificar = None
    _MastodonFalso.info = {}
    svc = MastodonService.__new__(MastodonService)
    svc._me_ids = {}
    return svc


def test_inicio_sesion_no_guarda_cuenta_no_funcional(servicio, monkeypatch):
    _MastodonFalso.error_verificar = _err(403)
    monkeypatch.setattr(MastodonService, "_peticion_directa", staticmethod(_peticion(
        {"id": "1", "state": {"functional": False, "error_code": "pending_approval"}})))
    insertadas = []
    monkeypatch.setattr(cuentas_mod.db, "execute_insert", lambda *a, **k: insertadas.append(a) or 1)
    with pytest.raises(CuentaNoFuncionalError) as exc:
        servicio.completar_inicio_sesion("ejemplo.social", "cid", "csecret", "codigo")
    assert insertadas == []
    assert texto_estado_no_funcional("pending_approval") in str(exc.value)
    assert exc.value.codigo == "pending_approval"


def test_inicio_sesion_servidor_antiguo_mensaje_de_siempre(servicio, monkeypatch):
    _MastodonFalso.error_verificar = _err(403)
    monkeypatch.setattr(MastodonService, "_peticion_directa", staticmethod(_peticion(_err(403))))
    with pytest.raises(MastodonServiceError) as exc:
        servicio.completar_inicio_sesion("ejemplo.social", "cid", "csecret", "codigo")
    assert not es_cuenta_no_funcional(exc.value)
    assert "Código de autenticación inválido o error de servidor" in str(exc.value)


def test_obtener_me_id_explica_cuenta_no_funcional(servicio, monkeypatch):
    monkeypatch.setattr(MastodonService, "_peticion_directa", staticmethod(_peticion(
        {"id": "1", "state": {"functional": False, "error_code": "account_suspended"}})))
    with pytest.raises(CuentaNoFuncionalError):
        servicio._obtener_me_id(5, _ClienteFalso(error=_err(403)))
    assert servicio._obtener_me_id(6, _ClienteFalso()) == "1"


# --------------------------------------------------------------------- M6: crear cuenta

def test_analizar_invitacion():
    assert analizar_instancia_o_invitacion("https://ejemplo.social/invite/AbC123") == ("ejemplo.social", "AbC123")
    assert analizar_instancia_o_invitacion(" ejemplo.social/invite/x_y-z/ ") == ("ejemplo.social", "x_y-z")
    assert analizar_instancia_o_invitacion("mastodon.social") == ("mastodon.social", None)
    assert analizar_instancia_o_invitacion("https://mastodon.social") == ("https://mastodon.social", None)
    assert analizar_instancia_o_invitacion("") == ("", None)


def test_prompts_soportados_tolerante():
    assert prompts_soportados(_ClienteFalso(info={"prompt_values_supported": ["none", "login", "create"]})) == \
        {"none", "login", "create"}
    assert prompts_soportados(_ClienteFalso(info={})) == set()
    assert prompts_soportados(_ClienteFalso(info=RuntimeError("sin red"))) == set()


def test_url_con_parametros():
    base = "https://e.social/oauth/authorize?client_id=c"
    assert url_con_parametros(base, {"prompt": "create", "invite_code": None}) == base + "&prompt=create"
    assert url_con_parametros(base, {"prompt": "create", "invite_code": "A b"}) == \
        base + "&prompt=create&invite_code=A+b"
    assert url_con_parametros(base, {}) == base


def test_alta_sin_soporte_igual_que_antes(servicio, monkeypatch):
    monkeypatch.setattr(cuentas_mod.db, "query", lambda *a, **k: [("@ana@ejemplo.social",)])
    alta = servicio.preparar_alta_cuenta("ejemplo.social")
    assert alta["auth_url_crear"] is None
    assert "prompt=" not in alta["auth_url"]
    assert servicio.registrar_aplicacion("ejemplo.social") == (
        "cid", "csecret", "https://ejemplo.social/oauth/authorize?client_id=cid&response_type=code")


def test_alta_con_create_e_invitacion(servicio, monkeypatch):
    _MastodonFalso.info = {"prompt_values_supported": ["login", "create"]}
    monkeypatch.setattr(cuentas_mod.db, "query", lambda *a, **k: [])
    alta = servicio.preparar_alta_cuenta("ejemplo.social", invite_code="ABC")
    assert alta["auth_url_crear"].endswith("&prompt=create&invite_code=ABC")
    # Sin cuentas previas de esa instancia, no se fuerza prompt=login.
    assert "prompt=" not in alta["auth_url"]


def test_alta_otra_cuenta_misma_instancia_pide_login(servicio, monkeypatch):
    _MastodonFalso.info = {"prompt_values_supported": ["login"]}
    monkeypatch.setattr(cuentas_mod.db, "query", lambda *a, **k: [("@ana@Ejemplo.Social",), ("@x@otra.social",)])
    alta = servicio.preparar_alta_cuenta("https://ejemplo.social/")
    assert alta["auth_url"].endswith("&prompt=login")
    assert alta["auth_url_crear"] is None
