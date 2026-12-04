"""Qué se oculta en los buffers «de todos» de Mastodon (Inicio, Local y Federada) según Preferencias.

Fuente única para la interfaz de Windows y la de Linux: impulsos, respuestas, citas y mensajes
directos. El filtro se aplica SIEMPRE en el cliente (sirve con cualquier versión del servidor y
cubre el tiempo real y lo ya guardado); además, con Mastodon 5.0 (API 12) Inicio pide al propio
servidor que los quite (ver MastodonTimelines.exclusiones_inicio), y así cada carga llega completa.
"""
from app.core.config_manager import config

# Buffers a los que se aplica (los demás, como Enviados o Directos, se muestran siempre enteros).
TIMELINES = ("home", "local", "public")

# opción de Preferencias -> parámetro exclude_* de GET /api/v1/timelines/home (Mastodon 5.0)
OPCIONES = (
    ("show_boosts", "exclude_reblogs"),
    ("show_replies", "exclude_replies"),
    ("show_quotes", "exclude_quotes"),
    ("show_direct_home", "exclude_direct"),
)


def ocultos() -> dict:
    """{'boosts': bool, 'replies': bool, 'quotes': bool, 'direct': bool}: True = se oculta."""
    return {
        "boosts": not config.get("mastodon", "show_boosts", True),
        "replies": not config.get("mastodon", "show_replies", True),
        "quotes": not config.get("mastodon", "show_quotes", True),
        "direct": not config.get("mastodon", "show_direct_home", True),
    }


def hay_alguno(o: dict) -> bool:
    return any(o.values())


def se_oculta(o: dict, reblog_by_name, in_reply_to_id, quote_json, visibility) -> bool:
    """True si la publicación no debe mostrarse en Inicio, Local o Federada."""
    if o.get("boosts") and reblog_by_name:
        return True
    if o.get("replies") and in_reply_to_id:
        return True
    if o.get("quotes") and quote_json and str(quote_json) not in ("null", "{}"):
        return True
    if o.get("direct") and str(visibility or "") == "direct":
        return True
    return False


def condicion_sql(o: dict, alias: str = "s") -> str:
    """Las mismas reglas como condición SQL (empieza por ' AND ...'), para consultas directas."""
    partes = []
    if o.get("boosts"):
        partes.append(f"COALESCE({alias}.reblog_by_name, '') = ''")
    if o.get("replies"):
        partes.append(f"COALESCE({alias}.in_reply_to_id, '') = ''")
    if o.get("quotes"):
        partes.append(f"COALESCE({alias}.quote_json, '') IN ('', 'null', '{{}}')")
    if o.get("direct"):
        partes.append(f"COALESCE({alias}.visibility, '') <> 'direct'")
    return "".join(" AND " + p for p in partes)


def exclusiones_servidor() -> dict:
    """Parámetros exclude_* que corresponden a lo que el usuario oculta (sin mirar la versión)."""
    return {param: "true" for opcion, param in OPCIONES if not config.get("mastodon", opcion, True)}
