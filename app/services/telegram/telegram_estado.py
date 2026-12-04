# -*- coding: utf-8 -*-
"""Estado de los chats de Telegram que el servidor NO entrega masticado.

Funciones PURAS (sin red, sin wx y sin base de datos) para que se puedan probar solas:

- Silenciado: Kurigram no trae `Dialog.is_muted`; el estado real está en
  `dialog.raw.notify_settings` (mute_until / silent) y, si el chat no tiene excepción propia,
  en los ajustes GLOBALES por tipo (privados, grupos, canales). Sin esto, cada sincronización
  dejaba todos los chats como "no silenciados".
- Archivado: el diálogo lleva `folder_id == 1` cuando está en la carpeta de archivo.
- Tipo de chat: Kurigram distingue los supergrupos con temas (ChatType.FORUM) y los mensajes
  directos de canal (ChatType.DIRECT); ambos son supergrupos a efectos de la lista.
- Límite de historial al abrir un chat: alcanza para cubrir todos los no leídos.
- Etiqueta y orden de los temas de un foro.
"""
import time
from typing import Optional

# Tipos de chat que comparten un mismo ajuste GLOBAL de notificaciones en Telegram.
CLAVES_NOTIF_GLOBAL = {
    "private": "users", "bot": "users",
    "group": "chats", "supergroup": "chats",
    "channel": "broadcasts",
}

# Carpeta de archivo de Telegram (folder_id del diálogo).
CARPETA_ARCHIVO = 1

# Límites del historial que se descarga al abrir un chat.
HISTORIAL_MINIMO = 50
HISTORIAL_MARGEN = 30
HISTORIAL_MAXIMO = 1000


def evaluar_peer_notify(notify_settings, ahora_ts: Optional[int] = None) -> Optional[bool]:
    """Interpreta un PeerNotifySettings. True = silenciado, False = con avisos y None = sin regla
    propia (hereda el ajuste global de su tipo)."""
    if notify_settings is None:
        return None
    if ahora_ts is None:
        ahora_ts = int(time.time())
    mute_until = getattr(notify_settings, "mute_until", None)
    if mute_until is not None:
        try:
            return int(mute_until) > int(ahora_ts)
        except (TypeError, ValueError):
            pass
    silent = getattr(notify_settings, "silent", None)
    if silent is not None:
        return bool(silent)
    return None


def silenciado_de_dialogo(dialog, tipo: str, defaults: Optional[dict] = None,
                          ahora_ts: Optional[int] = None) -> bool:
    """Decide si un diálogo está silenciado: primero su excepción propia; si no la tiene, el ajuste
    global de su tipo (`defaults` = {"users"|"chats"|"broadcasts": bool})."""
    ns = getattr(getattr(dialog, "raw", None), "notify_settings", None)
    estado = evaluar_peer_notify(ns, ahora_ts)
    if estado is not None:
        return estado
    clave = CLAVES_NOTIF_GLOBAL.get(tipo or "")
    if defaults and clave in defaults:
        return bool(defaults[clave])
    # Respaldo por si alguna versión de la biblioteca sí trae el atributo.
    return bool(getattr(dialog, "is_muted", False))


def archivado_de_dialogo(dialog) -> bool:
    """True si el diálogo está en la carpeta de archivo."""
    try:
        return int(getattr(dialog, "folder_id", 0) or 0) == CARPETA_ARCHIVO
    except (TypeError, ValueError):
        return False


def tipo_de_chat(chat, chat_type_enum) -> str:
    """Tipo de chat normalizado: private, bot, group, supergroup o channel. Los foros (FORUM) y los
    mensajes directos de canal (DIRECT) se tratan como supergrupos; antes caían en "private", así
    que un grupo con temas aparecía entre los privados y "Salir" intentaba borrar su historial."""
    t = getattr(chat, "type", None)
    mapa = {}
    for nombre, valor in (("PRIVATE", "private"), ("BOT", "bot"), ("GROUP", "group"),
                          ("SUPERGROUP", "supergroup"), ("CHANNEL", "channel"),
                          ("FORUM", "supergroup"), ("DIRECT", "supergroup")):
        miembro = getattr(chat_type_enum, nombre, None)
        if miembro is not None:
            mapa[miembro] = valor
    if t in mapa:
        return mapa[t]
    if getattr(chat, "is_forum", False):
        return "supergroup"
    return "private"


def es_foro(chat, chat_type_enum) -> bool:
    """True si el chat es un supergrupo con temas (foro)."""
    forum = getattr(chat_type_enum, "FORUM", None)
    return bool(getattr(chat, "is_forum", False)
                or (forum is not None and getattr(chat, "type", None) == forum))


def limite_historial(no_leidos: int) -> int:
    """Cuántos mensajes descargar al abrir un chat: los 50 de siempre o, si hay más no leídos, todos
    ellos con margen (para que el primero sin leer esté en la lista), con un tope razonable."""
    try:
        n = max(0, int(no_leidos or 0))
    except (TypeError, ValueError):
        n = 0
    return max(HISTORIAL_MINIMO, min(HISTORIAL_MAXIMO, n + HISTORIAL_MARGEN))


def enlace_de_chat(username: str = "", invite_link: str = "") -> str:
    """Enlace para compartir un chat: el público (t.me/usuario) si tiene nombre de usuario; si no,
    el de invitación (si la cuenta puede verlo)."""
    u = (username or "").strip().lstrip("@")
    if u:
        return f"https://t.me/{u}"
    return (invite_link or "").strip()


def etiqueta_tema(tema: dict) -> str:
    """Texto accesible de un tema de foro para la lista de temas."""
    partes = [tema.get("title") or _("(sin título)")]
    n = int(tema.get("unread_count") or 0)
    if n:
        partes.append(_("{0} sin leer").format(n))
    if tema.get("pinned"):
        partes.append(_("fijado"))
    if tema.get("closed"):
        partes.append(_("cerrado"))
    return ", ".join(partes)


def primer_tema_no_leido(temas: list) -> int:
    """Índice del primer tema con mensajes sin leer (o 0 si no hay ninguno)."""
    for i, t in enumerate(temas or []):
        if int(t.get("unread_count") or 0) > 0:
            return i
    return 0


def resolver_carpeta(carpeta: dict, chats: list, contactos: set) -> list:
    """Chats de una carpeta de Telegram, incluidos los de sus FILTROS automáticos (contactos, no
    contactos, grupos, canales, bots, excluir silenciados/leídos/archivados).

    `carpeta`: {"inc": [ids], "pin": [ids], "exc": [ids], "include_contacts": bool, ...}
    `chats`: [(chat_id, tipo, silenciado, no_leidos, archivado)] de la caché.
    Antes solo se usaban los chats añadidos a mano, así que una carpeta "Grupos" o "Canales"
    aparecía vacía."""
    fijos = list(dict.fromkeys(list(carpeta.get("pin") or []) + list(carpeta.get("inc") or [])))
    exc = set(carpeta.get("exc") or [])
    filtros = ("include_contacts", "include_non_contacts", "include_bots",
               "include_groups", "include_channels")
    if not any(carpeta.get(f) for f in filtros):
        return [c for c in fijos if c not in exc]
    resultado = [c for c in fijos if c not in exc]
    ya = set(resultado)
    for cid, tipo, silenciado, no_leidos, archivado in chats:
        if cid in ya or cid in exc:
            continue
        coincide = ((tipo == "bot" and carpeta.get("include_bots"))
                    or (tipo in ("group", "supergroup") and carpeta.get("include_groups"))
                    or (tipo == "channel" and carpeta.get("include_channels"))
                    or (tipo == "private" and (
                        (cid in contactos and carpeta.get("include_contacts"))
                        or (cid not in contactos and carpeta.get("include_non_contacts")))))
        if not coincide:
            continue
        if carpeta.get("exclude_muted") and silenciado:
            continue
        if carpeta.get("exclude_read") and int(no_leidos or 0) <= 0:
            continue
        if carpeta.get("exclude_archived") and archivado:
            continue
        resultado.append(cid)
        ya.add(cid)
    return resultado
