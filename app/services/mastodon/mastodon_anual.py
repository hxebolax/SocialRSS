# -*- coding: utf-8 -*-
"""Mastodon: resumen del año (informe anual, «Wrapstodon») y preferencias de Inicio de Mastodon 5.0.

Mixin de MastodonService (refactorización modular), más funciones PURAS de formato que comparten
la interfaz de Windows (app/ui) y la de Linux (app/gtk).

- Resumen del año (P2): `GET /api/v1/annual_reports/:year/state` (API 8, Mastodon 4.6+) dice si el
  informe está `available`, `generating`, `eligible` o `ineligible`; `POST .../generate` lo pide;
  `GET /api/v1/annual_reports/:year` lo devuelve y `POST .../read` lo marca como leído. Solo se
  ofrece si Mastodon.py tiene los métodos y la instancia anuncia la API 8 o superior.
- Preferencias de Inicio (M2, Mastodon 5.0): `GET /api/v1/preferences` trae
  `displaying:own:boosts` y `displaying:own:posts`. Solo se leen (la API no permite cambiarlas).
  Si el servidor no las envía, no se muestra nada nuevo.
"""
import builtins
import logging
from datetime import datetime
from typing import Callable, Optional

from app.core.html_utils import html_a_texto
from app.core.task_manager import task_manager

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

log = logging.getLogger(__name__)

# Versión mínima de la API de Mastodon con estado y generación del informe anual (4.6).
API_MINIMA_RESUMEN = 8
# Estados con los que se puede hacer algo (verlo, esperar a que acabe o pedir que se genere).
ESTADOS_UTILES = ("available", "generating", "eligible")
# Primer año con resumen anual en Mastodon (Wrapstodon llegó con la 4.3, en diciembre de 2024).
PRIMER_ANIO_RESUMEN = 2024


def _valor(obj, clave, defecto=None):
    """Lee dict/AttribAccessDict/objetos sin acoplarse a Mastodon.py."""
    if obj is None:
        return defecto
    try:
        return obj.get(clave, defecto)
    except (AttributeError, TypeError):
        return getattr(obj, clave, defecto)


def codigo_http(error) -> int:
    """Código HTTP de un error de Mastodon.py (args = mensaje, código, motivo, detalle), o 0."""
    for a in getattr(error, "args", ()) or ():
        if isinstance(a, int) and 100 <= a <= 599:
            return a
    return 0


def es_no_disponible(error) -> bool:
    """True si el error significa «el servidor no tiene esto» (404/403/410, ruta inexistente o
    versión insuficiente), no un fallo de red pasajero."""
    nombre = type(error).__name__
    if nombre in ("MastodonNotFoundError", "MastodonVersionError"):
        return True
    return codigo_http(error) in (403, 404, 410)


def _entero(valor) -> int:
    try:
        return int(valor or 0)
    except (TypeError, ValueError):
        return 0


def _texto_corto(html, limite: int = 280) -> str:
    texto = " ".join(html_a_texto(html or "").split())
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


# ----------------------------------------------------------------------------------------------
# Serialización y formato del resumen del año (funciones puras, sin red ni interfaz)
# ----------------------------------------------------------------------------------------------

def serializar_resumen_anual(raw, anio: int) -> Optional[dict]:
    """Convierte la respuesta de `annual_report(year)` (WrappedAnnualReports) en un dict neutro.
    Admite los esquemas 1 (Mastodon 4.3-4.5) y 2 (4.6+). None si no hay informe de ese año."""
    informes = list(_valor(raw, "annual_reports") or [])
    if not informes:
        return None
    informe = next((x for x in informes if _entero(_valor(x, "year")) == int(anio)), informes[0])
    cuentas = {}
    for c in _valor(raw, "accounts") or []:
        cuentas[str(_valor(c, "id"))] = "@" + str(_valor(c, "acct") or _valor(c, "username") or "?")
    estados = {}
    for s in _valor(raw, "statuses") or []:
        estados[str(_valor(s, "id"))] = {
            "texto": _texto_corto(_valor(s, "content")) or _texto_corto(_valor(s, "spoiler_text")),
            "impulsos": _entero(_valor(s, "reblogs_count")),
            "favoritos": _entero(_valor(s, "favourites_count")),
            "respuestas": _entero(_valor(s, "replies_count")),
            "url": _valor(s, "url") or "",
        }
    data = _valor(informe, "data") or {}

    def _nombres(clave):
        return [(str(_valor(x, "name") or ""), _entero(_valor(x, "count")))
                for x in (_valor(data, clave) or []) if _valor(x, "name")]

    def _cuentas(clave):
        res = []
        for x in _valor(data, clave) or []:
            ident = str(_valor(x, "account_id") or "")
            res.append((cuentas.get(ident, ""), _entero(_valor(x, "count"))))
        return [r for r in res if r[0]]

    serie = list(_valor(data, "time_series") or [])
    mes_activo = None
    if len(serie) > 1:
        mejor = max(serie, key=lambda x: _entero(_valor(x, "statuses")))
        if _entero(_valor(mejor, "statuses")) > 0:
            mes_activo = (_entero(_valor(mejor, "month")), _entero(_valor(mejor, "statuses")))
    tipos = _valor(data, "type_distribution")
    destacadas = {}
    for clave, nombre in (("by_reblogs", "impulsos"), ("by_favourites", "favoritos"),
                          ("by_replies", "respuestas")):
        ident = _valor(_valor(data, "top_statuses") or {}, clave)
        if ident and str(ident) in estados:
            destacadas[nombre] = estados[str(ident)]
    percentil = _valor(_valor(data, "percentiles") or {}, "statuses")
    return {
        "anio": _entero(_valor(informe, "year")) or int(anio),
        "esquema": _entero(_valor(informe, "schema_version")),
        "arquetipo": str(_valor(data, "archetype") or ""),
        "publicaciones": sum(_entero(_valor(x, "statuses")) for x in serie) if serie else None,
        "seguidores_nuevos": sum(_entero(_valor(x, "followers")) for x in serie) if serie else None,
        "seguidos_nuevos": (sum(_entero(_valor(x, "following")) for x in serie)
                            if any(_valor(x, "following") is not None for x in serie) else None),
        "mes_mas_activo": mes_activo,
        "tipos": ({"total": _entero(_valor(tipos, "total")), "impulsos": _entero(_valor(tipos, "reblogs")),
                   "respuestas": _entero(_valor(tipos, "replies")),
                   "propias": _entero(_valor(tipos, "standalone"))} if tipos else None),
        "hashtags": _nombres("top_hashtags"),
        "apps": _nombres("most_used_apps"),
        "cuentas_respuestas": _cuentas("commonly_interacted_with_accounts"),
        "cuentas_impulsadas": _cuentas("most_reblogged_accounts"),
        "percentil": float(percentil) if isinstance(percentil, (int, float)) else None,
        "destacadas": destacadas,
        "compartir": _valor(informe, "share_url") or "",
    }


def _arquetipos():
    return {
        "lurker": (_("Observador"), _("publicaste, respondiste e impulsaste menos que la media del año.")),
        "booster": (_("Impulsor"), _("impulsaste más del doble de lo que publicaste por tu cuenta.")),
        "pollster": (_("Encuestador"), _("al menos una de cada diez de tus publicaciones llevaba encuesta.")),
        "replier": (_("Conversador"), _("respondiste más del doble de lo que publicaste por tu cuenta.")),
        "oracle": (_("Oráculo"), _("publicaste sobre todo contenido propio, más que respuestas e impulsos.")),
    }


def _meses():
    return [_("enero"), _("febrero"), _("marzo"), _("abril"), _("mayo"), _("junio"), _("julio"),
            _("agosto"), _("septiembre"), _("octubre"), _("noviembre"), _("diciembre")]


def _veces(n: int) -> str:
    return _("1 vez") if n == 1 else _("{0} veces").format(n)


def _lista_contada(pares) -> str:
    return ", ".join("{0} ({1})".format(nombre, _veces(n)) for nombre, n in pares[:5])


def _numero(valor: float) -> str:
    texto = "{0:.1f}".format(valor).rstrip("0").rstrip(".")
    return texto.replace(".", ",")


def formatear_resumen_anual(d: dict) -> str:
    """Texto accesible (frases completas, una idea por línea) del resumen del año serializado."""
    if not d:
        return _("El servidor no devolvió datos del resumen.")
    lineas = [_("Tu resumen de {0} en Mastodon.").format(d.get("anio")), ""]
    arq = d.get("arquetipo")
    if arq:
        nombre, desc = _arquetipos().get(arq, (arq, ""))
        lineas.append(_("Tu perfil del año: {0}.").format(nombre) + (" " + _("Este año {0}").format(desc) if desc else ""))
    if d.get("publicaciones") is not None:
        lineas.append(_("Publicaste {0} veces durante el año.").format(d["publicaciones"]))
    tipos = d.get("tipos")
    if tipos:
        lineas.append(_("En total: {0} publicaciones propias, {1} respuestas y {2} impulsos.").format(
            tipos["propias"], tipos["respuestas"], tipos["impulsos"]))
    if d.get("seguidores_nuevos") is not None:
        lineas.append(_("Ganaste {0} seguidores nuevos.").format(d["seguidores_nuevos"]))
    if d.get("seguidos_nuevos") is not None:
        lineas.append(_("Empezaste a seguir a {0} cuentas.").format(d["seguidos_nuevos"]))
    mes = d.get("mes_mas_activo")
    if mes and 1 <= mes[0] <= 12:
        lineas.append(_("Tu mes más activo fue {0}, con {1} publicaciones.").format(_meses()[mes[0] - 1], mes[1]))
    if d.get("percentil") is not None:
        lineas.append(_("Publicaste más que el {0} % de las cuentas de tu servidor.").format(_numero(d["percentil"])))
    if d.get("hashtags"):
        lineas.append(_("Hashtags que más usaste: {0}.").format(
            _lista_contada([("#" + n.lstrip("#"), c) for n, c in d["hashtags"]])))
    if d.get("cuentas_respuestas"):
        lineas.append(_("Cuentas con las que más interactuaste: {0}.").format(_lista_contada(d["cuentas_respuestas"])))
    if d.get("cuentas_impulsadas"):
        lineas.append(_("Cuentas que más impulsaste: {0}.").format(_lista_contada(d["cuentas_impulsadas"])))
    if d.get("apps"):
        lineas.append(_("Aplicaciones con las que más publicaste: {0}.").format(_lista_contada(d["apps"])))
    destacadas = d.get("destacadas") or {}
    for clave, plantilla in (
            ("impulsos", _("Tu publicación más impulsada ({0} impulsos): {1}")),
            ("favoritos", _("Tu publicación con más favoritos ({0} favoritos): {1}")),
            ("respuestas", _("Tu publicación con más respuestas ({0} respuestas): {1}"))):
        st = destacadas.get(clave)
        if st:
            lineas.append("")
            lineas.append(plantilla.format(st[clave], st["texto"] or _("(sin texto)")))
            if st.get("url"):
                lineas.append(st["url"])
    if d.get("compartir"):
        lineas += ["", _("Enlace para compartir tu resumen: {0}").format(d["compartir"])]
    if len(lineas) <= 2:
        lineas.append(_("El resumen no trae cifras que mostrar."))
    return "\n".join(lineas)


def texto_estado_resumen(estado: str, anio: int, campania=None) -> str:
    """Mensaje para los estados en los que no hay nada que mostrar.

    `campania` es el campo `wrapstodon` de /api/v2/instance: el año de la temporada en curso
    (del 10 al 31 de diciembre, si el administrador la tiene activada), None si no hay temporada
    activa y "?" si no se pudo saber. Con él se distingue «el servidor no lo ofrece ahora» de «tu
    cuenta no cumple los requisitos», que antes salían con el mismo mensaje y no ayudaban."""
    if estado == "ineligible":
        if campania is None:
            return _("No hay resumen de {0} para tu cuenta: tu servidor no tiene activa ahora la temporada "
                     "del resumen (va del 10 al 31 de diciembre y la activa el administrador).").format(anio)
        if str(campania) == str(anio):
            # Requisitos de Mastodon (AnnualReport::TopHashtags y TopStatuses): en el año hace falta
            # al menos una publicación con hashtag y al menos una pública o no listada.
            return _("Tu servidor tiene activo el resumen de {0}, pero dice que tu cuenta no cumple los "
                     "requisitos. Mastodon solo lo prepara si este año has escrito al menos una publicación "
                     "con un hashtag y al menos una pública o no listada. Cuando la tengas, vuelve a abrir "
                     "«Resumen del año».").format(anio)
        return _("No hay resumen de {0} para tu cuenta: el servidor solo lo prepara durante la temporada "
                 "del resumen (del 10 al 31 de diciembre) y para cuentas que ese año escribieron al menos "
                 "una publicación con hashtag y una pública o no listada.").format(anio)
    if estado == "generating":
        return _("Tu servidor sigue preparando el resumen de {0}. Vuelve a abrir «Resumen del año» "
                 "dentro de unos minutos.").format(anio)
    if estado == "no_disponible":
        return _("Tu servidor no ofrece el resumen del año.")
    return _("El resumen de {0} no está disponible (estado: {1}).").format(anio, estado or "?")


def pregunta_resumen_anterior(res: dict, anio: int) -> str:
    """Pregunta para ofrecer el resumen de otro año cuando el del año en curso no está: incluye el
    MOTIVO (p. ej. que la cuenta no cumple los requisitos) para que no parezca un fallo."""
    motivo = texto_estado_resumen(res.get("estado_actual"), res.get("anio_actual"), res.get("campania", "?"))
    return motivo + " " + _("¿Quieres ver el de {0}?").format(anio)


def lineas_preferencias_inicio(d: Optional[dict]) -> list:
    """Líneas para «Información de la instancia» con las preferencias de Inicio de Mastodon 5.0.
    Lista vacía si el servidor no envía ninguna de las dos claves."""
    if not d or (d.get("impulsos") is None and d.get("publicaciones") is None):
        return []
    lineas = ["", _("Tu línea de Inicio (preferencias de tu cuenta en el servidor):")]
    if d.get("impulsos") is not None:
        lineas.append(_("Tus impulsos en Inicio: {0}").format(
            _("se muestran") if d["impulsos"] else _("ocultos")))
    if d.get("publicaciones") is not None:
        lineas.append(_("Tus publicaciones en Inicio: {0}").format(
            _("se muestran") if d["publicaciones"] else _("ocultas")))
    lineas.append(_("Esto se cambia en la web de tu servidor: Preferencias, Apariencia."))
    return lineas


class _AnualMixin:
    # Esperas (segundos) entre consultas mientras el servidor genera el resumen (~2 minutos).
    _ESPERAS_RESUMEN = (3, 5, 8, 10, 15, 20, 30, 30)

    # ------------------------------------------------------------------ resumen del año
    def admite_resumen_anual(self, account_id: int) -> bool:
        """Sin red: Mastodon.py tiene los métodos y la instancia anuncia la API 8 o superior."""
        from mastodon import Mastodon
        if not all(hasattr(Mastodon, n) for n in ("annual_report_state", "annual_report_generate",
                                                   "annual_report")):
            return False
        return self.version_api(account_id) >= API_MINIMA_RESUMEN

    @staticmethod
    def _anio_actual() -> int:
        return datetime.now().year

    def _estado_resumen(self, client, anio: int) -> str:
        try:
            res = self._api(client, "annual_report_state")(anio)
        except Exception as e:
            if es_no_disponible(e):
                return "no_disponible"
            raise
        return str(_valor(res, "state", "") or "")

    def _campania_resumen(self, client):
        """Año de la temporada del resumen según la instancia (campo `wrapstodon`), None si no hay
        temporada activa, o "?" si el servidor no envía el campo o no se pudo consultar."""
        try:
            inst = self._api(client, "instance_v2")()
        except Exception as e:
            log.debug(f"No se pudo leer la temporada del resumen: {e}")
            return "?"
        try:
            presente = "wrapstodon" in inst
        except TypeError:
            presente = hasattr(inst, "wrapstodon")
        if not presente:
            return "?"
        valor = _valor(inst, "wrapstodon")
        return _entero(valor) or None

    def resumen_anual_estado_async(self, account_id: int, callback: Optional[Callable] = None):
        """Estado del resumen del año actual; si no sirve, prueba el del año anterior. El callback
        recibe {anio, estado, anio_actual, estado_actual}: `anio` es el que conviene ofrecer."""
        def _bg(ctx):
            client = self.obtener_cliente(account_id)
            actual = self._anio_actual()
            estado = self._estado_resumen(client, actual)
            res = {"anio": actual, "estado": estado, "anio_actual": actual, "estado_actual": estado}
            if estado not in ESTADOS_UTILES and estado != "no_disponible":
                previo = self._estado_resumen(client, actual - 1)
                if previo in ESTADOS_UTILES:
                    res.update(anio=actual - 1, estado=previo)
                else:
                    # Un resumen YA GENERADO de años anteriores sigue disponible para siempre
                    # (p. ej. el de 2024 en mastodon.social): se ofrece el más reciente.
                    for anio in range(actual - 2, PRIMER_ANIO_RESUMEN - 1, -1):
                        if self._estado_resumen(client, anio) == "available":
                            res.update(anio=anio, estado="available")
                            break
            if estado == "ineligible":
                res["campania"] = self._campania_resumen(client)
            return res
        task_manager.start_task(_bg, callback=callback, pass_context=True)

    def _leer_resumen(self, client, anio: int) -> Optional[dict]:
        datos = serializar_resumen_anual(self._api(client, "annual_report")(anio), anio)
        if datos is not None:
            try:
                self._api(client, "annual_report_read")(anio)
            except Exception as e:
                log.debug(f"No se pudo marcar como leído el resumen de {anio}: {e}")
        return datos

    def resumen_anual_obtener_async(self, account_id: int, anio: int, callback: Optional[Callable] = None):
        """Descarga el resumen (ya disponible), lo marca como leído y devuelve el dict serializado."""
        def _bg(ctx):
            return self._leer_resumen(self.obtener_cliente(account_id), anio)
        task_manager.start_task(_bg, callback=callback, pass_context=True)

    def resumen_anual_generar_async(self, account_id: int, anio: int, pedir: bool = True,
                                    callback: Optional[Callable] = None):
        """Pide generar el resumen (si `pedir`) y espera, con consultas espaciadas en segundo plano,
        a que esté listo. El callback recibe {estado, datos}: estado 'available' con los datos,
        o el último estado conocido ('generating' si se agotó la espera)."""
        def _bg(ctx):
            client = self.obtener_cliente(account_id)
            if pedir:
                try:
                    self._api(client, "annual_report_generate")(anio)
                except Exception as e:
                    if es_no_disponible(e):
                        return {"estado": "no_disponible", "datos": None}
                    raise
            estado = self._estado_resumen(client, anio)
            for espera in self._ESPERAS_RESUMEN:
                if estado != "generating" or ctx.is_cancelled():
                    break
                if ctx.cancel_event.wait(espera):
                    break
                estado = self._estado_resumen(client, anio)
            if estado == "available":
                return {"estado": estado, "datos": self._leer_resumen(client, anio)}
            return {"estado": estado, "datos": None}
        task_manager.start_task(_bg, callback=callback, pass_context=True)

    # ------------------------------------------------------------------ preferencias de Inicio (5.0)
    def preferencias_inicio_async(self, account_id: int, callback: Optional[Callable] = None):
        """Lee `displaying:own:boosts` y `displaying:own:posts` de las preferencias del servidor.
        El callback recibe {impulsos, publicaciones} (None en cada clave que el servidor no envía)."""
        def _bg(ctx):
            prefs = self.obtener_cliente(account_id).preferences() or {}
            res = {}
            for clave, nombre in (("displaying:own:boosts", "impulsos"), ("displaying:own:posts", "publicaciones")):
                valor = _valor(prefs, clave)
                res[nombre] = None if valor is None else bool(valor)
            cache = getattr(self, "_prefs_cache", {}).get(account_id)
            if isinstance(cache, dict):
                cache.update({"own_boosts": res["impulsos"], "own_posts": res["publicaciones"]})
            return res
        task_manager.start_task(_bg, callback=callback, pass_context=True)
