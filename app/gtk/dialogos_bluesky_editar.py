# -*- coding: utf-8 -*-
"""Editar una publicación propia de Bluesky en GTK (paridad con app/ui/bluesky_editar.py).

Bluesky admite UNA edición en los 5 minutos siguientes a publicar: texto y descripciones de
imagen, sin quitar ni añadir enlaces, menciones ni etiquetas (reglas en
app.services.bluesky.bluesky_edicion)."""

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from app.core.database import db
from app.services.bluesky import bluesky_edicion as ed
from app.services.bluesky.bluesky_service import bluesky_service
from .dialogos import DialogoBase, ejecutar


def _area(texto: str, alto: int):
    tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, hexpand=True)
    tv.get_buffer().set_text(texto or "")
    tv.set_size_request(460, alto)
    return tv


def _valor(tv) -> str:
    b = tv.get_buffer()
    return b.get_text(b.get_start_iter(), b.get_end_iter(), False)


class DialogoEditarBsky(DialogoBase):
    def __init__(self, padre, account_id: int, uri: str, cid: str, registro: dict, indexed_at: str):
        super().__init__(padre, _("Editar publicación de Bluesky"), _("_Guardar la edición"))
        self.account_id, self.uri, self.cid, self.indexed_at = account_id, uri, cid, indexed_at
        self.lbl_tiempo = Gtk.Label(xalign=0)
        self.rejilla.attach(self.lbl_tiempo, 0, self._fila, 2, 1)
        self._fila += 1
        aviso = Gtk.Label(xalign=0, wrap=True, max_width_chars=60, label=_(
            "Bluesky solo permite UNA edición. Puedes cambiar el texto y las descripciones de "
            "las imágenes, pero no quitar ni añadir enlaces, menciones o etiquetas."))
        self.rejilla.attach(aviso, 0, self._fila, 2, 1)
        self._fila += 1
        self.texto = self.campo(_("_Texto de la publicación:"), _area(registro.get("text") or "", 120),
                                _("Los enlaces, menciones y etiquetas deben seguir tal cual."))
        self.alts_orig = ed.alts_de_registro(registro)
        self.alts = [self.campo(_("Descripción de la imagen {0}:").format(i), _area(a, 50))
                     for i, a in enumerate(self.alts_orig, 1)]
        self._refrescar()
        self._timer = GLib.timeout_add_seconds(1, self._refrescar)
        self.connect("close-request", self._al_cerrar)
        self.set_focus(self.texto)

    def _al_cerrar(self, *_a):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        return False

    def _refrescar(self):
        resto = ed.segundos_restantes(self.indexed_at)
        self.lbl_tiempo.set_label(
            _("Tiempo restante para editar: {0}").format(ed.formatear_restante(resto)) if resto > 0
            else _("Se acabó el tiempo para editar."))
        return True

    def aceptar(self):
        if ed.segundos_restantes(self.indexed_at, margen=ed.MARGEN_SERVIDOR_S) <= 0:
            self.padre.avisar(_("Ya han pasado los 5 minutos en los que Bluesky permite editar una publicación."))
            return
        texto = _valor(self.texto)
        alts = [_valor(t) for t in self.alts] if self.alts else None
        self.close()
        self.padre.avisar(_("Guardando la edición…"))
        acc, uri, cid, padre = self.account_id, self.uri, self.cid, self.padre

        def _fin(r, err):
            if err:
                padre.avisar(_("No se pudo editar la publicación: {e}").format(e=err))
            elif r.get("sin_cambios"):
                padre.avisar(_("No has cambiado nada."))
            elif r.get("confirmado"):
                padre.avisar(_("Publicación editada."))
            else:
                padre.avisar(_("Bluesky guardó la edición pero aún no la muestra. Puede tardar o haberla "
                               "rechazado: solo se admite una edición, en los 5 primeros minutos y en "
                               "cuentas con al menos 7 días."))
        ejecutar(lambda: bluesky_service.editar_post(acc, uri, cid, texto, alts), _fin)


def editar(padre, account_id: int, uri: str, propio: bool):
    fila = db.query_one("SELECT cid, COALESCE(indexed_at,''), COALESCE(edited_at,'') FROM bluesky_posts "
                        "WHERE account_id = ? AND uri = ?", (account_id, uri))
    cid, indexed_at, edited_at = fila if fila else ("", "", "")
    motivo = ed.motivo_no_editable(propio, indexed_at, edited_at)
    if motivo:
        padre.avisar(motivo)
        return
    padre.avisar(_("Cargando la publicación para editar…"))

    def _leer():
        return bluesky_service.leer_registro_post_crudo(bluesky_service.obtener_cliente(account_id), uri)

    def _fin(res, err):
        if err or not res:
            padre.avisar(_("No se pudo cargar la publicación para editar: {e}").format(e=err or ""))
            return
        registro, cid_actual = res
        DialogoEditarBsky(padre, account_id, uri, cid_actual or cid, registro, indexed_at).present()
    ejecutar(_leer, _fin)
