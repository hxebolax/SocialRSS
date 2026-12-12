# -*- coding: utf-8 -*-
"""Linux (GTK): si la ventana principal se activa con un diálogo modal abierto, traer el diálogo al
frente.

Equivalente de _rescatar_modal_al_activar de Windows (app/ui/mf_diferido_modal.py). Reporte
2026-12-12: con el compositor abierto, cambiar de escritorio virtual y volver dejaba activa la
ventana principal, que no atiende el teclado mientras dura el modal: la aplicación parecía colgada y
no se podía cerrar. Algunos gestores de ventanas de Linux tampoco mantienen el diálogo delante."""
import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

log = logging.getLogger(__name__)


def modal_mas_interno(principal):
    """El diálogo modal visible más interno (ningún otro modal visible depende de él), o None."""
    try:
        modales = [w for w in Gtk.Window.list_toplevels()
                   if w is not principal and w.get_modal() and w.get_visible()]
    except Exception:
        return None
    if not modales:
        return None
    padres = {id(w.get_transient_for()) for w in modales if w.get_transient_for() is not None}
    internos = [w for w in modales if id(w) not in padres]
    return (internos or modales)[-1]


def vigilar(principal):
    """Conecta la vigilancia a la ventana principal (una vez, desde su constructor)."""

    def _rescatar():
        if principal.is_active():
            dlg = modal_mas_interno(principal)
            if dlg is not None:
                log.info("La ventana principal se activó con un diálogo modal abierto (%s): se "
                         "trae al frente.", dlg.get_title() or type(dlg).__name__)
                try:
                    dlg.present()
                except Exception as e:
                    log.debug(f"No se pudo traer al frente el diálogo modal: {e}")
        return GLib.SOURCE_REMOVE

    def _al_cambiar_activa(ventana, _pspec):
        # Diferido: si la activación viene de CERRAR el modal, para entonces ya no está visible.
        if ventana.is_active() and modal_mas_interno(principal) is not None:
            GLib.idle_add(_rescatar)

    principal.connect("notify::is-active", _al_cambiar_activa)
