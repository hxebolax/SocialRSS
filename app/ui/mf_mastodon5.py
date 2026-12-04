# -*- coding: utf-8 -*-
"""MainFrame (mixin): resumen del año de Mastodon (P2), salud del servidor (M7) y preferencias de
Inicio de Mastodon 5.0 (M2) en la información de la instancia.

Cada función se ofrece solo si el servidor la admite; con servidores anteriores se explica con
un mensaje claro, sin errores técnicos. La red va en segundo plano (servicio) y los callbacks
vuelven al hilo de la interfaz.
"""
import builtins

import wx

from app.core.speech import speak, notificar
from app.services.mastodon.mastodon_service import mastodon_service
from app.services.mastodon.mastodon_anual import (formatear_resumen_anual, lineas_preferencias_inicio,
                                                  texto_estado_resumen)

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s


class _Mf_mastodon5:
    # ===================== RESUMEN DEL AÑO =====================
    def _on_resumen_anual(self, event=None):
        if not self._mst_cuenta_ok():
            return
        cuenta = self.active_mastodon_account_id

        def _seguir(*_a):
            if cuenta != self.active_mastodon_account_id:
                return
            if not mastodon_service.admite_resumen_anual(cuenta):
                notificar(_("Tu servidor no ofrece el resumen del año."))
                return
            speak(_("Consultando tu resumen del año..."), interrupt=True)
            mastodon_service.resumen_anual_estado_async(
                cuenta, callback=lambda r, e: self._resumen_anual_estado(cuenta, r, e))

        # Sin capacidades cacheadas no se conoce la versión de la API: se piden antes.
        if not mastodon_service.capacidades(cuenta):
            mastodon_service.actualizar_limite_caracteres_async(cuenta, callback=_seguir)
        else:
            _seguir()

    def _resumen_anual_estado(self, cuenta, res, err):
        from .accessible_controls import confirmar
        if err:
            notificar(_("No se pudo consultar el resumen del año: {0}").format(err))
            return
        anio, estado = res["anio"], res["estado"]
        if anio != res["anio_actual"]:
            if not confirmar(self, _("Aún no hay resumen de {0}. ¿Quieres ver el de {1}?").format(
                    res["anio_actual"], anio), _("Resumen del año")):
                return
        if estado == "available":
            speak(_("Descargando el resumen de {0}...").format(anio), interrupt=True)
            mastodon_service.resumen_anual_obtener_async(
                cuenta, anio, callback=lambda d, e: self._resumen_anual_mostrar(anio, d, e))
        elif estado == "eligible":
            if not confirmar(self, _("Tu resumen de {0} aún no está preparado. ¿Quieres pedir al servidor que "
                                     "lo genere? Puede tardar unos minutos; te avisaré cuando esté listo.").format(anio),
                             _("Resumen del año")):
                return
            notificar(_("Resumen de {0} pedido al servidor. Te avisaré cuando esté listo.").format(anio))
            mastodon_service.resumen_anual_generar_async(
                cuenta, anio, pedir=True, callback=lambda r, e: self._resumen_anual_generado(anio, r, e))
        elif estado == "generating":
            notificar(_("Tu servidor está preparando el resumen de {0}. Te avisaré cuando esté listo.").format(anio))
            mastodon_service.resumen_anual_generar_async(
                cuenta, anio, pedir=False, callback=lambda r, e: self._resumen_anual_generado(anio, r, e))
        else:
            notificar(texto_estado_resumen(res["estado_actual"], res["anio_actual"]))

    def _resumen_anual_generado(self, anio, res, err):
        if err:
            notificar(_("No se pudo generar el resumen del año: {0}").format(err))
            return
        if res.get("estado") != "available":
            notificar(texto_estado_resumen(res.get("estado"), anio))
            return
        # No se abre un diálogo encima de otro: si hay un modal delante, basta con el aviso.
        modal = getattr(self, "_modal_delante", None)
        if modal is not None and modal():
            notificar(_("Tu resumen de {0} ya está listo. Ábrelo desde Mastodon, Resumen del año, "
                        "cuando cierres la ventana actual.").format(anio))
            return
        self._resumen_anual_mostrar(anio, res.get("datos"), None)

    def _resumen_anual_mostrar(self, anio, datos, err):
        if err:
            notificar(_("No se pudo descargar el resumen del año: {0}").format(err))
            return
        if not datos:
            notificar(_("El servidor no devolvió el resumen de {0}.").format(anio))
            return
        wx.CallAfter(self._mostrar_texto_largo, _("Resumen de {0} en Mastodon").format(anio),
                     formatear_resumen_anual(datos))

    # ===================== SALUD DEL SERVIDOR (administración) =====================
    def _on_admin_salud_servidor(self, event=None):
        if not self._mst_cuenta_ok():
            return
        cuenta = self.active_mastodon_account_id
        speak(_("Consultando la salud del servidor..."), interrupt=True)

        def _fin(res, err):
            from .mastodon_salud_dialog import MastodonServerChecksDialog, error_salud
            if err:
                notificar(error_salud(err))
                return
            dlg = MastodonServerChecksDialog(self, cuenta, res)
            dlg.ShowModal()
            dlg.Destroy()
        mastodon_service.admin_salud_servidor_async(cuenta, callback=_fin)

    # ===================== PREFERENCIAS DE INICIO (Mastodon 5.0) =====================
    def _mostrar_info_instancia_con_preferencias(self, cuenta, titulo, texto):
        """Añade al texto de la instancia, si el servidor las envía, tus preferencias de Inicio
        (impulsos y publicaciones propias). Si fallan o no existen, se muestra el texto tal cual."""
        def _fin(prefs, err):
            extra = [] if err else lineas_preferencias_inicio(prefs)
            self._mostrar_texto_largo(titulo, "\n".join([texto] + extra) if extra else texto)
        mastodon_service.preferencias_inicio_async(cuenta, callback=_fin)
