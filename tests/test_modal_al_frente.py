# -*- coding: utf-8 -*-
"""Pruebas: si la ventana principal se ACTIVA con un diálogo modal abierto, el modal vuelve al frente.

Reporte 2026-12-12: con el compositor abierto, cambiar de escritorio virtual y volver dejaba activa la
ventana principal (deshabilitada por el modal): ni teclas ni Alt+F4, y hubo que matar el proceso.
"""
import types

from app.ui import mf_diferido_modal as mod
from app.ui.mf_diferido_modal import _Mf_diferido_modal


class _Dialogo:
    def __init__(self, modal=True, visible=True, titulo="Nuevo toot", iconizado=False):
        self.modal, self.visible, self.titulo, self.iconizado = modal, visible, titulo, iconizado
        self.traido = 0

    def IsModal(self):
        return self.modal

    def IsShown(self):
        return self.visible

    def GetTitle(self):
        return self.titulo

    def IsIconized(self):
        return self.iconizado

    def Iconize(self, valor):
        self.iconizado = valor

    def Raise(self):
        self.traido += 1


class _Frame(_Mf_diferido_modal):
    activa = True

    def IsActive(self):
        return self.activa


def _wx_falso(monkeypatch, ventanas):
    falso = types.SimpleNamespace(Dialog=_Dialogo, GetTopLevelWindows=lambda: list(ventanas))
    monkeypatch.setattr(mod, "wx", falso)


def test_trae_al_frente_el_modal_mas_interno(monkeypatch):
    compositor = _Dialogo(titulo="Nuevo toot")
    confirmacion = _Dialogo(titulo="Confirmar")
    _wx_falso(monkeypatch, [object(), compositor, confirmacion])
    _Frame()._rescatar_modal_al_activar()
    assert confirmacion.traido == 1
    assert compositor.traido == 0


def test_restaura_el_modal_minimizado(monkeypatch):
    dlg = _Dialogo(iconizado=True)
    _wx_falso(monkeypatch, [dlg])
    _Frame()._rescatar_modal_al_activar()
    assert dlg.iconizado is False and dlg.traido == 1


def test_no_hace_nada_si_el_modal_ya_se_cerro(monkeypatch):
    # La activación que llega al CERRAR el modal: ya no está visible (o ya no es modal).
    oculto = _Dialogo(visible=False)
    no_modal = _Dialogo(modal=False)
    _wx_falso(monkeypatch, [oculto, no_modal])
    _Frame()._rescatar_modal_al_activar()
    assert oculto.traido == 0 and no_modal.traido == 0


def test_no_hace_nada_si_la_principal_ya_no_esta_activa(monkeypatch):
    dlg = _Dialogo()
    _wx_falso(monkeypatch, [dlg])
    f = _Frame()
    f.activa = False
    f._rescatar_modal_al_activar()
    assert dlg.traido == 0
