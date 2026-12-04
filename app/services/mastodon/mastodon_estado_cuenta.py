# -*- coding: utf-8 -*-
"""Estado de una cuenta de Mastodon (mudada, suspendida, limitada, en memoria, identificador no
verificable de 4.7...) y campos de su perfil, como texto accesible. Funciones puras: se usan en la
ficha de la cuenta y se prueban sin red.

También el estado de la cuenta PROPIA al iniciar sesión y la creación de cuentas desde la
autorización OAuth (Mastodon 5.0)."""
from app.core.errors import MastodonServiceError


def describir_estado_cuenta(c) -> list:
    """Avisos sobre el ESTADO de una cuenta de Mastodon, en español y listos para leer: se ha
    mudado, suspendida, limitada, en memoria, privada, grupo e identificador no verificable
    (4.7). La ficha de la cuenta no decía nada de esto y, por ejemplo, podías seguir a una
    cuenta abandonada sin saber que su dueño se había mudado a otra."""
    if not c:
        return []
    avisos = []
    movida = c.get("moved")
    if movida:
        destino = movida.get("acct") if isinstance(movida, dict) else str(movida)
        avisos.append(_("Se ha mudado a @{0}: ya no publica aquí.").format(destino))
    if c.get("suspended"):
        avisos.append(_("Cuenta suspendida o no disponible."))
    if c.get("limited"):
        avisos.append(_("Cuenta limitada por la moderación de tu servidor."))
    if c.get("memorial"):
        avisos.append(_("Cuenta en memoria de una persona fallecida."))
    if c.get("locked"):
        avisos.append(_("Cuenta privada: aprueba a mano a quien la sigue."))
    if c.get("group"):
        avisos.append(_("Es un grupo."))
    if c.get("invalid_handle"):
        # 4.7: el servidor no puede verificar el identificador (p. ej. la cuenta remota lo
        # acaba de cambiar); el @usuario que se muestra es provisional y puede no servir fuera.
        avisos.append(_("Su identificador no se puede verificar ahora mismo: el @usuario que "
                        "ves es provisional y puede no funcionar fuera de tu servidor."))
    return avisos


def campos_de_perfil(c) -> list:
    """Campos de metadatos del perfil como texto: [(nombre, valor, verificado)]."""
    from app.core.html_utils import html_a_texto
    campos = []
    for f in (c.get("fields") or []) if c else []:
        campos.append((f.get("name") or "", html_a_texto(f.get("value") or "").strip(),
                       bool(f.get("verified_at"))))
    return campos



# ---------------------------------------------------------------------------------------------
# Mastodon 5.0: estado de la cuenta PROPIA al iniciar sesión (CredentialAccount.state).
# Con una cuenta no funcional (pendiente de confirmar el correo o de aprobación, suspendida...),
# verify_credentials responde 403 con un texto genérico; con allow_nonfunctional=true, 5.0
# devuelve la cuenta con `state` y el motivo. Los servidores anteriores ignoran el parámetro y
# vuelven a responder 403, así que todo sigue como antes.
# ---------------------------------------------------------------------------------------------

def texto_estado_no_funcional(codigo: str) -> str:
    """Texto propio (en español) para cada `state.error_code` de Mastodon 5.0."""
    textos = {
        "pending_confirmation": _("Tu cuenta aún no está confirmada: abre el enlace del correo "
                                  "que te ha enviado el servidor para confirmarla."),
        "pending_approval": _("Tu cuenta está pendiente de que la aprueben los administradores "
                              "del servidor. Normalmente recibirás un correo cuando la aprueben."),
        "account_deleted": _("Esta cuenta se ha eliminado."),
        "account_suspended": _("Esta cuenta está suspendida por el servidor."),
        "memorial": _("Esta cuenta está en memoria de una persona fallecida y no permite "
                      "iniciar sesión."),
        "login_disabled": _("El inicio de sesión está desactivado para esta cuenta. Ponte en "
                            "contacto con los administradores del servidor."),
        "2fa_required": _("Este servidor exige la verificación en dos pasos: actívala en la web "
                          "de tu servidor (Preferencias, Cuenta) y vuelve a intentarlo."),
    }
    return textos.get(codigo or "", _("La cuenta no está disponible ahora mismo en el servidor."))


def motivo_estado_no_funcional(state):
    """Motivo legible si `state` dice que la cuenta NO es funcional; None si lo es (o si no hay
    `state`, como en servidores anteriores a 5.0). Prefiere `state.error`, que el servidor ya
    manda traducido al idioma de la cuenta; si no viene, usa el texto propio por error_code."""
    if not isinstance(state, dict) or state.get("functional", True) is not False:
        return None
    error = (state.get("error") or "").strip()
    return error or texto_estado_no_funcional(state.get("error_code") or "")


class CuentaNoFuncionalError(MastodonServiceError):
    """La cuenta existe pero el servidor no deja usarla (Mastodon 5.0, `state`). Lo diagnostica
    el servidor: no hace falta volcar la traza en el registro."""

    sin_traza = True

    def __init__(self, motivo: str, codigo: str = ""):
        super().__init__(motivo)
        self.motivo = motivo
        self.codigo = codigo or ""


def es_cuenta_no_funcional(err) -> bool:
    """True si `err` es el error de cuenta no funcional (sirve en los diálogos)."""
    return isinstance(err, CuentaNoFuncionalError)


def _es_403(err) -> bool:
    try:
        return int(err.args[1]) == 403
    except (IndexError, TypeError, ValueError, AttributeError):
        return False


def verificar_credenciales(client, peticion_directa):
    """account_verify_credentials() con el respaldo de Mastodon 5.0: ante un 403 reintenta UNA
    vez con allow_nonfunctional=true. Si la respuesta trae `state` no funcional, lanza
    CuentaNoFuncionalError con el motivo legible; en cualquier otro caso (servidor < 5.0, sin
    `state`, el reintento también falla...) relanza el error ORIGINAL, como hasta ahora.
    `peticion_directa(client, metodo, ruta, parametros)` es MastodonService._peticion_directa."""
    from mastodon import MastodonAPIError
    try:
        return client.account_verify_credentials()
    except MastodonAPIError as original:
        if not _es_403(original):
            raise
        try:
            perfil = peticion_directa(client, "GET", "/api/v1/accounts/verify_credentials",
                                      {"allow_nonfunctional": "true"})
        except Exception:
            raise original
        state = perfil.get("state") if isinstance(perfil, dict) else None
        if not isinstance(state, dict):
            raise original
        motivo = motivo_estado_no_funcional(state)
        if motivo:
            raise CuentaNoFuncionalError(motivo, state.get("error_code") or "")
        return perfil


# ---------------------------------------------------------------------------------------------
# Mastodon 5.0: crear una cuenta desde la autorización OAuth (prompt=create, invite_code).
# ---------------------------------------------------------------------------------------------

_RE_INVITACION = None


def analizar_instancia_o_invitacion(texto: str):
    """Devuelve (instancia, codigo_invitacion). Si `texto` es un enlace de invitación
    (https://servidor/invite/CODIGO), separa el servidor y el código; si no, devuelve el texto
    tal cual (sin espacios) y None."""
    import re
    global _RE_INVITACION
    if _RE_INVITACION is None:
        _RE_INVITACION = re.compile(r"^(?:https?://)?([^/\s?#]+)/invite/([A-Za-z0-9_-]+)/?(?:[?#].*)?$",
                                    re.IGNORECASE)
    limpio = (texto or "").strip()
    m = _RE_INVITACION.match(limpio)
    if m:
        return m.group(1), m.group(2)
    return limpio, None


def prompts_soportados(client) -> set:
    """Valores de `prompt` que admite la autorización OAuth de la instancia (Mastodon 5.0:
    "create", "login"...), leídos de /.well-known/oauth-authorization-server. Conjunto vacío si
    la consulta falla o el servidor no los anuncia (entonces no se ofrece nada nuevo)."""
    try:
        info = client.oauth_authorization_server_info() or {}
        valores = info.get("prompt_values_supported") or []
        return {str(v) for v in valores if isinstance(v, str)}
    except Exception:
        return set()


def url_con_parametros(url: str, parametros: dict) -> str:
    """Añade parámetros a una URL de autorización (que ya lleva '?')."""
    from urllib.parse import urlencode
    extra = urlencode({k: v for k, v in parametros.items() if v})
    if not extra:
        return url
    return url + ("&" if "?" in url else "?") + extra
