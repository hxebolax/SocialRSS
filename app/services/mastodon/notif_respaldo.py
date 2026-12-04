"""Notificaciones de tipos que SocialRSS aún no conoce (Mastodon 4.6+, API 10).

Al pedir las notificaciones se le dice al servidor qué tipos sabemos leer (supported_types). Para
cualquier tipo nuevo que no esté en la lista, el servidor manda una «representación de respaldo»
(fallback: título, resumen y detalles ya traducidos) que se lee en vez de una fila sin sentido.
Con servidores anteriores no se envía el parámetro y todo sigue igual.
"""
from app.core.html_utils import html_a_texto

API_RESPALDO = 10

# Tipos que SocialRSS sabe presentar (los mismos que ui_helpers.prefijo_notificacion_mastodon).
TIPOS_ADMITIDOS = (
    "mention", "status", "reblog", "follow", "follow_request", "favourite", "poll", "update",
    "admin.sign_up", "admin.report", "severed_relationships", "moderation_warning", "quote",
    "quoted_update", "added_to_collection", "collection_update",
)


def parametros(version_api: int) -> dict:
    """{'supported_types': [...]} si la instancia admite el respaldo; si no, {}."""
    try:
        if int(version_api or 0) >= API_RESPALDO:
            return {"supported_types": list(TIPOS_ADMITIDOS)}
    except (TypeError, ValueError):
        pass
    return {}


def extraer(raw) -> dict:
    """{'title', 'summary', 'details'} en texto plano desde notification.fallback, o {}."""
    fb = None
    try:
        fb = raw.get("fallback")
    except Exception:
        fb = None
    if not fb:
        return {}
    datos = {}
    for clave in ("title", "summary", "details"):
        try:
            valor = fb.get(clave)
        except Exception:
            valor = None
        if valor:
            datos[clave] = " ".join(html_a_texto(str(valor)).split())
    return datos


def texto(fb: dict) -> str:
    """Una sola línea legible: título y resumen."""
    if not fb:
        return ""
    partes = [fb.get("title", ""), fb.get("summary", "")]
    return ". ".join(p.rstrip(".") for p in partes if p)
