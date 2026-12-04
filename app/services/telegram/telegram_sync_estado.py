# -*- coding: utf-8 -*-
"""Sincronización EN VIVO del estado de los chats con otros dispositivos.

Mixin de TelegramService. Cuando lees, silencias o archivas un chat desde el móvil u otro
cliente, Telegram envía actualizaciones "crudas" que antes se ignoraban, así que la lista seguía
mostrando el chat como no leído, sin silenciar o fuera del archivo hasta la siguiente descarga
completa. Aquí se aplican al momento sobre la caché y se avisa a la interfaz con el evento
`telegram_chat_updated(account_id, chat_id)` (chat_id puede ser None = varios chats).

Además, los ajustes GLOBALES de notificaciones (privados, grupos, canales) se leen del servidor
para saber si está silenciado un chat que no tiene excepción propia.
"""
import time

from app.services.telegram.telegram_common import db, event_bus, log
from app.services.telegram.telegram_estado import CARPETA_ARCHIVO, CLAVES_NOTIF_GLOBAL, evaluar_peer_notify

# Los ajustes globales cambian poco: se reutilizan unos minutos entre sincronizaciones.
_TTL_DEFAULTS = 300


class _SyncEstadoMixin:
    def _chat_silenciado_local(self, account_id: int, chat_id) -> bool:
        """True si el chat está silenciado según la caché (para no hacer sonar sus mensajes)."""
        if chat_id is None:
            return False
        try:
            fila = db.query_one("SELECT COALESCE(muted, 0) FROM telegram_chats WHERE id = ?",
                                (f"{account_id}:{chat_id}",))
            return bool(fila and fila[0])
        except Exception:
            return False

    async def _defaults_notificaciones(self, client) -> dict:
        """Ajustes globales de silencio por tipo: {"users"|"chats"|"broadcasts": bool}. Solo
        incluye los que el servidor define; con caché corta por cliente."""
        cache = getattr(self, "_notif_defaults_cache", None)
        if cache is None:
            cache = self._notif_defaults_cache = {}
        clave = id(client)
        guardado = cache.get(clave)
        if guardado and time.time() - guardado[0] < _TTL_DEFAULTS:
            return guardado[1]
        defaults = {}
        try:
            from pyrogram import raw
            ahora = int(time.time())
            for nombre, peer in (("users", raw.types.InputNotifyUsers()),
                                 ("chats", raw.types.InputNotifyChats()),
                                 ("broadcasts", raw.types.InputNotifyBroadcasts())):
                try:
                    ns = await client.invoke(raw.functions.account.GetNotifySettings(peer=peer))
                except Exception as e:
                    log.debug(f"No se pudo leer el ajuste global de avisos ({nombre}): {e}")
                    continue
                estado = evaluar_peer_notify(ns, ahora)
                if estado is not None:
                    defaults[nombre] = estado
        except Exception as e:
            log.debug(f"No se pudieron leer los ajustes globales de notificaciones: {e}")
        cache[clave] = (time.time(), defaults)
        return defaults

    def _olvidar_defaults_notificaciones(self):
        try:
            self._notif_defaults_cache = {}
        except Exception:
            pass

    async def _procesar_update_estado(self, client, account_id: int, update, tipo: str):
        """Aplica una actualización de estado recibida en tiempo real (hilo de Telegram)."""
        from pyrogram import utils as _pyutils
        if tipo == "UpdateNotifySettings":
            peer = getattr(update, "peer", None)
            nombre_peer = peer.__class__.__name__ if peer is not None else ""
            if nombre_peer == "NotifyPeer" and getattr(peer, "peer", None) is not None:
                chat_id = _pyutils.get_peer_id(peer.peer)
                estado = evaluar_peer_notify(getattr(update, "notify_settings", None))
                if estado is None:
                    # Sin regla propia: manda el ajuste global de su tipo.
                    fila = db.query_one("SELECT chat_type FROM telegram_chats WHERE id = ?",
                                        (f"{account_id}:{chat_id}",))
                    defaults = await self._defaults_notificaciones(client)
                    estado = bool(defaults.get(CLAVES_NOTIF_GLOBAL.get(fila[0] if fila else "", ""), False))
                db.execute("UPDATE telegram_chats SET muted = ? WHERE id = ?",
                           (1 if estado else 0, f"{account_id}:{chat_id}"))
                event_bus.emit("telegram_chat_updated", account_id, chat_id)
            elif nombre_peer in ("NotifyUsers", "NotifyChats", "NotifyBroadcasts"):
                # Cambió un ajuste global: se aplicará en la próxima sincronización de la lista.
                self._olvidar_defaults_notificaciones()
            return
        if tipo in ("UpdateReadHistoryInbox", "UpdateReadChannelInbox"):
            # Leído en otro dispositivo. Si trae top_msg_id es la lectura de UN tema de foro,
            # que no cambia el contador del chat entero.
            if getattr(update, "top_msg_id", None):
                return
            if tipo == "UpdateReadChannelInbox":
                chat_id = _pyutils.get_channel_id(getattr(update, "channel_id", 0))
            else:
                p = getattr(update, "peer", None)
                chat_id = _pyutils.get_peer_id(p) if p is not None else None
            if chat_id is None:
                return
            restantes = max(0, int(getattr(update, "still_unread_count", 0) or 0))
            max_id = int(getattr(update, "max_id", 0) or 0)
            db.execute(
                "UPDATE telegram_chats SET unread_count = ?, last_read_message_id = "
                "CASE WHEN ? > COALESCE(last_read_message_id, 0) THEN ? ELSE last_read_message_id END "
                "WHERE id = ?", (restantes, max_id, max_id, f"{account_id}:{chat_id}"))
            event_bus.emit("telegram_chat_updated", account_id, chat_id)
            return
        if tipo == "UpdateFolderPeers":
            # Archivado o desarchivado desde otro dispositivo.
            cambiados = 0
            for fp in (getattr(update, "folder_peers", None) or []):
                p = getattr(fp, "peer", None)
                if p is None:
                    continue
                chat_id = _pyutils.get_peer_id(p)
                archivado = 1 if int(getattr(fp, "folder_id", 0) or 0) == CARPETA_ARCHIVO else 0
                db.execute("UPDATE telegram_chats SET archived = ? WHERE id = ?",
                           (archivado, f"{account_id}:{chat_id}"))
                cambiados += 1
            if cambiados:
                event_bus.emit("telegram_chat_updated", account_id, None)
