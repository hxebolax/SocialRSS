# -*- coding: utf-8 -*-
"""Compatibilidad de twikit (cliente de X) con Python 3.15 y posteriores.

twikit importa Js2Py (paquete ``js2py_``) al cargarse, solo para resolver el reto «ui_metrics» del
inicio de sesión con usuario y contraseña. Js2Py reescribe código de Python a bajo nivel y en
Python 3.15 ya no funciona (usa ``co_lnotab``, que se eliminó): su import lanza AttributeError y,
con él, ``import twikit`` falla y el cliente de X entero desaparece.

Si Js2Py no se puede importar, se deja en su lugar un módulo sustituto: twikit carga, todo lo de X
funciona (la sesión se abre con cookies) y solo el reto «ui_metrics», si X lo pidiera, falla con un
mensaje claro. En Python 3.13 (Windows) Js2Py importa bien y esto no cambia nada.
"""
import logging
import sys
import types

log = logging.getLogger(__name__)

_hecho = False


class _EvalJsNoDisponible:
    def __init__(self, *args, **kwargs):
        raise RuntimeError(
            "Js2Py no funciona con esta versión de Python: el reto de seguridad del inicio de sesión "
            "de X con contraseña no se puede resolver. Inicia sesión con las cookies del navegador.")


def preparar_twikit() -> None:
    """Llamar antes de ``import twikit``. Idempotente y barato tras la primera vez."""
    global _hecho
    if _hecho:
        return
    _hecho = True
    if "js2py_" in sys.modules:
        return
    try:
        import js2py_  # noqa: F401
        return
    except ImportError:
        # Sin Js2Py instalado: twikit fallará por sí mismo y el cliente de X se ocultará, como siempre.
        return
    except Exception as e:
        log.warning("Js2Py no funciona con Python %s.%s (%s): se usa un sustituto para que cargue "
                    "el cliente de X.", sys.version_info[0], sys.version_info[1], e)
    # Restos del import fallido (submódulos a medias) fuera, y el sustituto en su lugar.
    for nombre in [n for n in sys.modules if n == "js2py_" or n.startswith("js2py_.")]:
        sys.modules.pop(nombre, None)
    sustituto = types.ModuleType("js2py_")
    sustituto.EvalJs = _EvalJsNoDisponible
    sustituto.__doc__ = "Sustituto de Js2Py (no funciona con esta versión de Python)."
    sys.modules["js2py_"] = sustituto
