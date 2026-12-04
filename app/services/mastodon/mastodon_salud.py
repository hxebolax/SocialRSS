# -*- coding: utf-8 -*-
"""Mastodon: salud del servidor para administración (M7, Mastodon 5.0).

`GET /api/v2/admin/server_checks` devuelve las comprobaciones que antes mostraba el panel de
administración web: {key, status, ignored, severity, category, checked_at, title, explanation,
setup_url}. Mastodon.py 2.4 no lo envuelve, así que se usa `_admin_peticion_directa`. Si el
servidor responde 401, 403 o 404 (versión anterior o cuenta sin permisos), se lanza
SaludNoDisponibleError con un mensaje claro, nunca un error técnico.
"""
import builtins
import logging
from datetime import datetime
from typing import Callable, Optional

from app.core.errors import MastodonServiceError
from app.core.html_utils import html_a_texto

from .mastodon_anual import _valor, codigo_http, es_no_disponible

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

log = logging.getLogger(__name__)

_ORDEN_GRAVEDAD = {"error": 0, "critical": 0, "danger": 0, "warning": 1, "info": 2, "notice": 2}


class SaludNoDisponibleError(MastodonServiceError):
    """El servidor no ofrece las comprobaciones de salud (o la cuenta no tiene permisos)."""


def mensaje_salud_no_disponible() -> str:
    return _("Tu servidor no ofrece las comprobaciones de salud (requiere Mastodon 5.0 y permisos "
             "de administración).")


def _gravedades():
    return {"error": _("Error"), "critical": _("Crítica"), "danger": _("Crítica"),
            "warning": _("Aviso"), "info": _("Información"), "notice": _("Información")}


def _estados():
    return {"ok": _("correcta"), "passing": _("correcta"), "passed": _("correcta"),
            "success": _("correcta"), "failing": _("con problemas"), "failed": _("con problemas"),
            "failure": _("con problemas"), "error": _("con problemas"), "warning": _("con avisos"),
            "pending": _("pendiente"), "unknown": _("desconocido")}


def _fecha(valor) -> str:
    if not valor:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    return str(valor)[:16].replace("T", " ")


def serializar_comprobacion(obj) -> dict:
    gravedad = str(_valor(obj, "severity") or "")
    estado = str(_valor(obj, "status") or "")
    return {
        "clave": str(_valor(obj, "key") or ""),
        "gravedad": gravedad,
        "gravedad_texto": _gravedades().get(gravedad.lower(), gravedad or _("Sin gravedad")),
        "estado": estado,
        "estado_texto": _estados().get(estado.lower(), estado),
        "ignorada": bool(_valor(obj, "ignored", False)),
        "categoria": str(_valor(obj, "category") or ""),
        "comprobada": _fecha(_valor(obj, "checked_at")),
        "titulo": " ".join(html_a_texto(str(_valor(obj, "title") or "")).split()) or _("(sin título)"),
        "explicacion": html_a_texto(str(_valor(obj, "explanation") or "")).strip(),
        "url": str(_valor(obj, "setup_url") or ""),
    }


def linea_comprobacion(c: dict) -> str:
    """«gravedad, título: explicación (estado; ignorada)» en una sola línea para la lista."""
    texto = "{0}, {1}".format(c["gravedad_texto"], c["titulo"])
    if c["explicacion"]:
        texto += ": " + " ".join(c["explicacion"].split())
    extra = []
    if c["estado_texto"]:
        extra.append(_("estado: {0}").format(c["estado_texto"]))
    if c["ignorada"]:
        extra.append(_("ignorada"))
    if c["url"]:
        extra.append(_("con guía de configuración"))
    return texto + (" (" + "; ".join(extra) + ")" if extra else "")


def detalle_comprobacion(c: dict) -> str:
    """Texto completo de una comprobación para el cuadro de detalle (varias líneas)."""
    lineas = [c["titulo"], _("Gravedad: {0}").format(c["gravedad_texto"])]
    if c["estado_texto"]:
        lineas.append(_("Estado: {0}").format(c["estado_texto"]))
    lineas.append(_("Ignorada: {0}").format(_("sí") if c["ignorada"] else _("no")))
    if c["categoria"]:
        lineas.append(_("Categoría: {0}").format(c["categoria"]))
    if c["comprobada"]:
        lineas.append(_("Comprobada: {0}").format(c["comprobada"]))
    if c["explicacion"]:
        lineas += ["", c["explicacion"]]
    if c["url"]:
        lineas += ["", _("Guía de configuración: {0}").format(c["url"])]
    return "\n".join(lineas)


class _SaludServidorMixin:
    def admin_salud_servidor(self, client) -> list:
        """Síncrono (para el hilo de fondo): lista ordenada por gravedad, las ignoradas al final."""
        try:
            raw = self._admin_peticion_directa(client, "GET", "/api/v2/admin/server_checks")
        except Exception as e:
            if es_no_disponible(e) or codigo_http(e) == 401 or type(e).__name__ == "MastodonUnauthorizedError":
                log.debug(f"Comprobaciones de salud no disponibles: {e}")
                raise SaludNoDisponibleError(mensaje_salud_no_disponible()) from e
            raise
        if not isinstance(raw, (list, tuple)):
            raise SaludNoDisponibleError(mensaje_salud_no_disponible())
        items = [serializar_comprobacion(x) for x in raw]
        items.sort(key=lambda c: (c["ignorada"], _ORDEN_GRAVEDAD.get(c["gravedad"].lower(), 3), c["titulo"]))
        return items

    def admin_salud_servidor_async(self, account_id: int, callback: Optional[Callable] = None):
        """Comprobaciones de salud del servidor (Mastodon 5.0, solo administración)."""
        self._admin_tarea(account_id, self.admin_salud_servidor, callback)
