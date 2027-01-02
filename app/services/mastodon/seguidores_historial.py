# -*- coding: utf-8 -*-
"""Historial de «Novedades de seguidores» de Mastodon.

Cada comprobación compara tus seguidores con los de la vez anterior y guarda la lista nueva, así que
al repetirla las altas y bajas ya vistas desaparecían. Aquí se guardan las comprobaciones que
encontraron cambios, y se redacta el texto que muestran por igual Windows y Linux.
"""
import json
import logging
from datetime import datetime, timezone

from app.core.database import db

log = logging.getLogger(__name__)

# Comprobaciones con cambios que se conservan por cuenta.
MAX_CONSULTAS = 50


def guardar(account_id: int, fecha: str, total: int, nuevos: list, perdidos: list, descarga: str):
    """Guarda una comprobación, solo si encontró cambios, y poda las más antiguas."""
    if not nuevos and not perdidos:
        return
    db.execute("INSERT INTO mastodon_seguidores_historial "
               "(account_id, fecha, total, nuevos_json, perdidos_json, descarga) VALUES (?, ?, ?, ?, ?, ?)",
               (account_id, fecha, total, json.dumps(nuevos, ensure_ascii=False),
                json.dumps(perdidos, ensure_ascii=False), descarga))
    db.execute("DELETE FROM mastodon_seguidores_historial WHERE account_id = ? AND id NOT IN "
               "(SELECT id FROM mastodon_seguidores_historial WHERE account_id = ? ORDER BY id DESC LIMIT ?)",
               (account_id, account_id, MAX_CONSULTAS))


def leer(account_id: int) -> list:
    """Comprobaciones guardadas de la cuenta, de la más reciente a la más antigua."""
    salida = []
    for fecha, total, nuevos, perdidos, descarga in db.query(
            "SELECT fecha, total, nuevos_json, perdidos_json, descarga FROM mastodon_seguidores_historial "
            "WHERE account_id = ? ORDER BY id DESC", (account_id,)):
        try:
            salida.append({"fecha": fecha, "total": total, "nuevos": json.loads(nuevos or "[]"),
                           "perdidos": json.loads(perdidos or "[]"), "descarga": descarga})
        except ValueError as e:
            log.debug(f"Comprobación de seguidores ilegible: {e}")
    return salida


def _fecha_local(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone().strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return str(iso or "")


def _lineas(res: dict) -> list:
    def _nombres(cuentas, vacio):
        return ["  {0} (@{1})".format(d["display_name"] or d["acct"], d["acct"]) for d in cuentas] or ["  " + vacio]

    nuevos, perdidos = res.get("nuevos") or [], res.get("perdidos") or []
    lineas = [_("Te han seguido ({0}):").format(len(nuevos))] + _nombres(nuevos, _("(nadie nuevo)")) + [""]
    if res.get("descarga", "completa") == "completa":
        lineas.append(_("Te han dejado de seguir ({0}):").format(len(perdidos)))
        lineas += _nombres(perdidos, _("(nadie)"))
    else:
        # Descarga parcial o limitada: comparar las bajas daría "unfollows" FALSOS (las páginas no
        # descargadas parecerían pérdidas), así que no se muestran.
        lineas.append(_("No se pudo descargar la lista completa de seguidores esta vez "
                        "(conexión o cuenta muy grande), así que no puedo comprobar "
                        "quién te ha dejado de seguir. Vuelve a intentarlo más tarde."))
    return lineas


def texto(res: dict) -> str:
    """Texto completo de la ventana: la comprobación de ahora y, debajo, las anteriores con cambios."""
    if res.get("primera_vez"):
        return _("Es la primera vez que compruebas tus seguidores en esta cuenta.\n"
                 "He guardado tu lista actual: {0} seguidores.\n\n"
                 "La próxima vez que abras esta opción te diré quién te ha seguido y quién te ha "
                 "dejado de seguir desde ahora.").format(res.get("total", 0))
    lineas = [_("Seguidores actuales: {0}.").format(res.get("total", 0)), ""] + _lineas(res)
    anteriores = res.get("anteriores") or []
    if anteriores:
        lineas += ["", _("Comprobaciones anteriores con cambios ({0}):").format(len(anteriores))]
        for c in anteriores:
            lineas += ["", _("Comprobación del {0}. Seguidores: {1}.").format(
                _fecha_local(c["fecha"]), c["total"])] + _lineas(c)
    return "\n".join(lineas)
