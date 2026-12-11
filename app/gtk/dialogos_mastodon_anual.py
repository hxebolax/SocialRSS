# -*- coding: utf-8 -*-
"""Mastodon: resumen del año (informe anual), gemelo GTK de app/ui/mf_mastodon5.py.

Solo se ofrece si el servidor lo admite (API 8 o superior); si no, se explica con un mensaje.
La red va en el servicio (segundo plano) y los callbacks vuelven al hilo de la interfaz."""

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from app.core.speech import notificar, speak
from app.services.mastodon.mastodon_anual import formatear_resumen_anual, texto_estado_resumen, pregunta_resumen_anterior
from app.services.mastodon.mastodon_service import mastodon_service

from .dialogos import confirmar_async
from .dialogos_peertube_instancia import texto_en_dialogo


def _hay_modal() -> bool:
    try:
        return any(w.get_modal() and w.get_visible() for w in Gtk.Window.list_toplevels())
    except Exception:
        return False


def _mostrar(padre, anio: int, datos, err):
    if err:
        notificar(_("No se pudo descargar el resumen del año: {e}").format(e=err))
        return
    if not datos:
        notificar(_("El servidor no devolvió el resumen de {0}.").format(anio))
        return
    texto_en_dialogo(padre, _("Resumen de {0} en Mastodon").format(anio), formatear_resumen_anual(datos))


def _generado(padre, anio: int, res, err):
    if err:
        notificar(_("No se pudo generar el resumen del año: {e}").format(e=err))
        return
    if (res or {}).get("estado") != "available":
        notificar(texto_estado_resumen((res or {}).get("estado"), anio))
        return
    if _hay_modal():
        notificar(_("Tu resumen de {0} ya está listo. Ábrelo desde Mastodon, Resumen del año, "
                    "cuando cierres la ventana actual.").format(anio))
        return
    _mostrar(padre, anio, res.get("datos"), None)


def _seguir_estado(padre, cuenta: int, res, err):
    if err:
        notificar(_("No se pudo consultar el resumen del año: {e}").format(e=err))
        return
    anio, estado = res["anio"], res["estado"]

    def _continuar():
        if estado == "available":
            speak(_("Descargando el resumen de {0}...").format(anio), interrupt=True)
            mastodon_service.resumen_anual_obtener_async(
                cuenta, anio, callback=lambda d, e: _mostrar(padre, anio, d, e))
        elif estado == "eligible":
            def _generar():
                notificar(_("Resumen de {0} pedido al servidor. Te avisaré cuando esté listo.").format(anio))
                mastodon_service.resumen_anual_generar_async(
                    cuenta, anio, pedir=True, callback=lambda r, e: _generado(padre, anio, r, e))
            confirmar_async(padre, _("Tu resumen de {0} aún no está preparado. ¿Quieres pedir al servidor que "
                                     "lo genere? Puede tardar unos minutos; te avisaré cuando esté listo.").format(anio),
                            _generar, _("Resumen del año"))
        elif estado == "generating":
            notificar(_("Tu servidor está preparando el resumen de {0}. Te avisaré cuando esté listo.").format(anio))
            mastodon_service.resumen_anual_generar_async(
                cuenta, anio, pedir=False, callback=lambda r, e: _generado(padre, anio, r, e))
        else:
            notificar(texto_estado_resumen(res["estado_actual"], res["anio_actual"], res.get("campania", "?")))

    if anio != res["anio_actual"]:
        confirmar_async(padre, pregunta_resumen_anterior(res, anio),
                        _continuar, _("Resumen del año"))
    else:
        _continuar()


def resumen_anual(padre, cuenta: int):
    """Entrada de menú «Resumen del año»: consulta el estado y muestra, genera o explica."""
    def _comprobar(*_a):
        if not mastodon_service.admite_resumen_anual(cuenta):
            notificar(_("Tu servidor no ofrece el resumen del año."))
            return
        speak(_("Consultando tu resumen del año..."), interrupt=True)
        mastodon_service.resumen_anual_estado_async(cuenta, callback=lambda r, e: _seguir_estado(padre, cuenta, r, e))

    # Sin capacidades cacheadas no se conoce la versión de la API: se piden antes.
    if not mastodon_service.capacidades(cuenta):
        mastodon_service.actualizar_limite_caracteres_async(cuenta, callback=_comprobar)
    else:
        _comprobar()
