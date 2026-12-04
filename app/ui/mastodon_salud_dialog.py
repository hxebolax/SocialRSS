# -*- coding: utf-8 -*-
"""Mastodon (administración): salud del servidor (M7, Mastodon 5.0).

Lista accesible de las comprobaciones del servidor («gravedad, título: explicación»), detalle de
solo lectura de la elegida y botón para abrir su guía de configuración (setup_url) si la hay.
"""
import builtins
import webbrowser

import wx

from app.core.speech import notificar
from app.services.mastodon import mastodon_service
from app.services.mastodon.mastodon_salud import (SaludNoDisponibleError, detalle_comprobacion,
                                                  linea_comprobacion)
from .accessible_controls import AccessibleListCtrl, AccessibleTextCtrl, habilitar_escape_cierre

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s


def error_salud(err) -> str:
    """Mensaje legible de un error al pedir las comprobaciones."""
    if isinstance(err, SaludNoDisponibleError):
        return str(err)
    return _("No se pudieron obtener las comprobaciones de salud: {0}").format(err)


class MastodonServerChecksDialog(wx.Dialog):
    def __init__(self, parent, account_id, items):
        super().__init__(parent, title=_("Salud del servidor"), size=(760, 520),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.account_id = account_id
        self.items = list(items or [])
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_("&Comprobaciones del servidor:")), 0, wx.LEFT | wx.TOP, 8)
        self.lista = AccessibleListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
                                        name=_("Comprobaciones del servidor"))
        for i, (t, w) in enumerate(((_("Gravedad"), 110), (_("Título"), 260), (_("Estado"), 120),
                                    (_("Ignorada"), 80))):
            self.lista.InsertColumn(i, t, width=w)
        self.lista.Bind(wx.EVT_LIST_ITEM_FOCUSED, self._al_enfocar)
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._abrir)
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 8)
        s.Add(wx.StaticText(self, label=_("&Detalle:")), 0, wx.LEFT, 8)
        self.detalle = AccessibleTextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY,
                                          size=(-1, 130), name=_("Detalle"))
        s.Add(self.detalle, 0, wx.EXPAND | wx.ALL, 8)
        bs = wx.BoxSizer(wx.HORIZONTAL)
        self.b_abrir = wx.Button(self, label=_("&Abrir la guía de configuración"))
        self.b_abrir.Bind(wx.EVT_BUTTON, self._abrir)
        bs.Add(self.b_abrir, 0, wx.ALL, 4)
        b_act = wx.Button(self, label=_("Ac&tualizar"))
        b_act.Bind(wx.EVT_BUTTON, lambda e: self._cargar())
        bs.Add(b_act, 0, wx.ALL, 4)
        bs.AddStretchSpacer()
        bs.Add(wx.Button(self, wx.ID_CANCEL, _("Ce&rrar")), 0, wx.ALL, 4)
        s.Add(bs, 0, wx.EXPAND | wx.ALL, 4)
        self.SetSizer(s)
        habilitar_escape_cierre(self)
        self.CenterOnParent()
        self._poner()

    def _poner(self):
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()
        for i, c in enumerate(self.items):
            self.lista.InsertItem(i, c["gravedad_texto"])
            self.lista.SetItem(i, 1, c["titulo"])
            self.lista.SetItem(i, 2, c["estado_texto"])
            self.lista.SetItem(i, 3, _("sí") if c["ignorada"] else _("no"))
            self.lista.establecer_lectura(i, linea_comprobacion(c))
        if self.items:
            self.lista.Focus(0)
            self.lista.Select(0)
        self._al_enfocar()
        self.lista.SetFocus()

    def _actual(self):
        i = self.lista.GetFocusedItem()
        return self.items[i] if 0 <= i < len(self.items) else None

    def _al_enfocar(self, event=None):
        c = self._actual()
        self.detalle.SetValue(detalle_comprobacion(c) if c else _("El servidor no ha comunicado ninguna comprobación."))
        self.b_abrir.Enable(bool(c and c["url"]))
        if event is not None:
            event.Skip()

    def _abrir(self, event=None):
        c = self._actual()
        if c and c["url"]:
            webbrowser.open(c["url"])
        elif c:
            notificar(_("Esta comprobación no tiene guía de configuración."))

    def _cargar(self):
        def _fin(res, err):
            if err:
                notificar(error_salud(err))
                return
            self.items = list(res or [])
            self._poner()
            notificar(_("Comprobaciones actualizadas: {0}.").format(len(self.items)))
        mastodon_service.admin_salud_servidor_async(self.account_id, callback=_fin)
