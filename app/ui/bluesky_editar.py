# -*- coding: utf-8 -*-
"""Editar una publicación propia de Bluesky (una vez, en los 5 minutos siguientes a publicarla).

Reglas y transformación del registro en app.services.bluesky.bluesky_edicion; escritura en
bluesky_service.editar_post_async. Aquí solo la interfaz: un diálogo con el texto y, si el post
lleva imágenes, un cuadro por imagen para su descripción (texto alternativo), que Bluesky
también deja corregir al editar.
"""
import builtins
import logging

import wx

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

from app.core.database import db
from app.core.speech import speak, notificar
from app.services.bluesky import bluesky_service
from app.services.bluesky import bluesky_edicion as ed
from app.ui.accessible_controls import AccessibleTextCtrl

log = logging.getLogger(__name__)


class EditarPostBlueskyDialog(wx.Dialog):
    """Texto y descripciones de imagen editables, con el tiempo que queda a la vista."""

    def __init__(self, parent, texto: str, alts: list, indexed_at: str):
        super().__init__(parent, title=_("Editar publicación de Bluesky"),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
                         name=_("Editar publicación de Bluesky"))
        self._indexed_at = indexed_at
        s = wx.BoxSizer(wx.VERTICAL)
        self.lbl_tiempo = wx.StaticText(self, label="")
        s.Add(self.lbl_tiempo, 0, wx.ALL, 6)
        aviso = wx.StaticText(self, label=_(
            "Bluesky solo permite UNA edición. Puedes cambiar el texto y las descripciones de "
            "las imágenes, pero no quitar ni añadir enlaces, menciones o etiquetas."))
        aviso.Wrap(520)
        s.Add(aviso, 0, wx.ALL, 6)

        # Etiqueta SIEMPRE antes del control, para que el lector la asocie.
        s.Add(wx.StaticText(self, label=_("&Texto de la publicación:")), 0, wx.LEFT | wx.TOP, 6)
        self.txt = AccessibleTextCtrl(self, value=texto or "", style=wx.TE_MULTILINE,
                                      name=_("Texto de la publicación"), size=(520, 140))
        self.txt.SetHelpText(_("Corrige el texto. Los enlaces, menciones y etiquetas deben "
                               "seguir tal cual."))
        s.Add(self.txt, 1, wx.EXPAND | wx.ALL, 6)

        self.alts = []
        for i, alt in enumerate(alts or [], 1):
            etiqueta = _("Descripción de la imagen {0}:").format(i)
            s.Add(wx.StaticText(self, label=etiqueta), 0, wx.LEFT | wx.TOP, 6)
            c = AccessibleTextCtrl(self, value=alt or "", style=wx.TE_MULTILINE,
                                   name=etiqueta.rstrip(":"), size=(520, 60))
            c.SetHelpText(_("Texto alternativo de la imagen para quien no la ve."))
            s.Add(c, 0, wx.EXPAND | wx.ALL, 6)
            self.alts.append(c)

        btns = wx.StdDialogButtonSizer()
        b_ok = wx.Button(self, wx.ID_OK, _("&Aceptar"))
        b_ok.SetDefault()
        btns.AddButton(b_ok)
        btns.AddButton(wx.Button(self, wx.ID_CANCEL, _("&Cancelar")))
        btns.Realize()
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.CenterOnParent()
        self.Bind(wx.EVT_BUTTON, self._on_aceptar, id=wx.ID_OK)

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self._refrescar_tiempo(), self._timer)
        self._refrescar_tiempo()
        self._timer.Start(1000)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self.txt.SetFocus()
        self.txt.SetInsertionPointEnd()

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            try:
                self._timer.Stop()
            except Exception:
                pass
        event.Skip()

    def _refrescar_tiempo(self):
        resto = ed.segundos_restantes(self._indexed_at)
        if resto > 0:
            texto = _("Tiempo restante para editar: {0}").format(ed.formatear_restante(resto))
        else:
            texto = _("Se acabó el tiempo para editar.")
        # La etiqueta no tiene el foco: el lector no la repite cada segundo.
        if self.lbl_tiempo.GetLabel() != texto:
            self.lbl_tiempo.SetLabel(texto)

    def _on_aceptar(self, event):
        # El servidor da 30 s de margen: se deja intentar hasta entonces.
        if ed.segundos_restantes(self._indexed_at, margen=ed.MARGEN_SERVIDOR_S) <= 0:
            speak(_("Ya han pasado los 5 minutos en los que Bluesky permite editar una "
                    "publicación."), interrupt=True)
            return
        if not self.txt.GetValue().strip() and not self.alts:
            speak(_("El texto no puede quedar vacío."), interrupt=True)
            self.txt.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def valores(self):
        return self.txt.GetValue(), [c.GetValue() for c in self.alts]


def editar_post(ctrl, db_id):
    """Abre el editor para la publicación propia `db_id` del buffer activo de Bluesky."""
    f = ctrl.f
    acc = f.active_bluesky_account_id
    fila = db.query_one(
        "SELECT uri, cid, author_did, COALESCE(indexed_at,''), COALESCE(edited_at,'') "
        "FROM bluesky_posts WHERE id = ?", (db_id,))
    if not fila or not acc:
        return
    uri, cid, author_did, indexed_at, edited_at = fila
    try:
        es_propio = author_did == bluesky_service._yo(acc).get("did")
    except Exception:
        es_propio = False
    motivo = ed.motivo_no_editable(es_propio, indexed_at, edited_at)
    if motivo:
        notificar(motivo)
        return
    speak(_("Cargando la publicación para editar..."), interrupt=True)

    def _bg(ctx):
        client = bluesky_service.obtener_cliente(acc)
        return bluesky_service.leer_registro_post_crudo(client, uri)

    def _cargado(res, err):
        if err or not res:
            notificar(_("No se pudo cargar la publicación para editar: {0}").format(err or ""))
            return
        registro, cid_actual = res
        if cid and cid_actual and cid != cid_actual:
            notificar(_("La publicación ha cambiado; actualiza el buffer antes de editarla."))
            return
        alts_orig = ed.alts_de_registro(registro)
        dlg = EditarPostBlueskyDialog(f, registro.get("text") or "", alts_orig, indexed_at)
        ok = dlg.ShowModal() == wx.ID_OK
        texto, alts = dlg.valores()
        dlg.Destroy()
        if not ok:
            return
        speak(_("Guardando la edición..."), interrupt=True)

        def _fin(r, e):
            if e:
                notificar(_("No se pudo editar la publicación: {0}").format(e))
                return
            if r.get("sin_cambios"):
                notificar(_("No has cambiado nada."))
                return
            if r.get("confirmado"):
                notificar(_("Publicación editada."))
            else:
                notificar(_(
                    "Bluesky guardó la edición pero aún no la muestra. Puede tardar o haberla "
                    "rechazado: solo se admite una edición, en los 5 primeros minutos y en "
                    "cuentas con al menos 7 días."))
            try:
                ctrl.cargar_listado()
            except Exception:
                pass
        bluesky_service.editar_post_async(acc, uri, cid_actual or cid, texto,
                                          alts if alts_orig else None, callback=_fin)

    from app.core.task_manager import task_manager
    task_manager.start_task(_bg, callback=_cargado, pass_context=True)
