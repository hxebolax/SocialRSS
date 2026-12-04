# -*- coding: utf-8 -*-
"""Estado real de los chats de Telegram: silenciados, archivados, foros, lectura en vivo, carpetas
con filtros, temas y envío dentro de un tema (sin conectar con Telegram)."""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from app.core.database import db
from app.core.migrations import ejecutar_migraciones
from app.services.telegram import telegram_estado as te

ACC = 9861
ANA, GRUPO, FORO, CANAL = 5001, -1000000000501, -1000000000502, -1000000000503


# ---------------------------------------------------------------- funciones puras
def test_evaluar_peer_notify():
    ahora = 1_000_000
    assert te.evaluar_peer_notify(None, ahora) is None
    assert te.evaluar_peer_notify(NS(mute_until=ahora + 60, silent=None), ahora) is True
    assert te.evaluar_peer_notify(NS(mute_until=ahora - 60, silent=None), ahora) is False
    assert te.evaluar_peer_notify(NS(mute_until=None, silent=True), ahora) is True
    assert te.evaluar_peer_notify(NS(mute_until=None, silent=None), ahora) is None


def test_silenciado_hereda_el_ajuste_global_del_tipo():
    sin_regla = NS(raw=NS(notify_settings=NS(mute_until=None, silent=None)))
    assert te.silenciado_de_dialogo(sin_regla, "channel", {"broadcasts": True}) is True
    assert te.silenciado_de_dialogo(sin_regla, "private", {"broadcasts": True}) is False
    assert te.silenciado_de_dialogo(sin_regla, "supergroup", {"chats": True}) is True
    # La excepción propia manda sobre el ajuste global.
    propio = NS(raw=NS(notify_settings=NS(mute_until=0, silent=None)))
    assert te.silenciado_de_dialogo(propio, "channel", {"broadcasts": True}, ahora_ts=10) is False


def test_archivado_por_carpeta():
    assert te.archivado_de_dialogo(NS(folder_id=1)) is True
    assert te.archivado_de_dialogo(NS(folder_id=None)) is False
    assert te.archivado_de_dialogo(NS(folder_id=0)) is False


def test_foros_y_mensajes_directos_son_supergrupos():
    from pyrogram import enums
    assert te.tipo_de_chat(NS(type=enums.ChatType.FORUM), enums.ChatType) == "supergroup"
    assert te.tipo_de_chat(NS(type=enums.ChatType.DIRECT), enums.ChatType) == "supergroup"
    assert te.tipo_de_chat(NS(type=enums.ChatType.CHANNEL), enums.ChatType) == "channel"
    assert te.tipo_de_chat(NS(type=enums.ChatType.BOT), enums.ChatType) == "bot"
    assert te.es_foro(NS(type=enums.ChatType.FORUM), enums.ChatType)
    assert not te.es_foro(NS(type=enums.ChatType.SUPERGROUP, is_forum=False), enums.ChatType)


def test_limite_de_historial_cubre_los_no_leidos():
    assert te.limite_historial(0) == 50
    assert te.limite_historial(10) == 50
    assert te.limite_historial(123) == 153
    assert te.limite_historial(50000) == te.HISTORIAL_MAXIMO
    assert te.limite_historial(None) == 50


def test_enlace_de_chat():
    assert te.enlace_de_chat("@canal") == "https://t.me/canal"
    assert te.enlace_de_chat("", "https://t.me/+abc") == "https://t.me/+abc"
    assert te.enlace_de_chat("", "") == ""


def test_etiqueta_y_primer_tema_no_leido():
    temas = [{"title": "General"}, {"title": "Avisos", "unread_count": 3, "pinned": True},
             {"title": "Viejo", "closed": True}]
    assert te.etiqueta_tema(temas[1]) == "Avisos, 3 sin leer, fijado"
    assert te.etiqueta_tema(temas[2]) == "Viejo, cerrado"
    assert te.primer_tema_no_leido(temas) == 1
    assert te.primer_tema_no_leido([{"title": "x"}]) == 0


def test_resolver_carpeta_con_filtros():
    chats = [(ANA, "private", 0, 2, 0), (GRUPO, "supergroup", 1, 0, 0), (CANAL, "channel", 0, 0, 1),
             (7, "private", 0, 0, 0), (8, "bot", 0, 1, 0)]
    contactos = {ANA}
    # Solo a mano.
    assert te.resolver_carpeta({"inc": [GRUPO], "exc": []}, chats, contactos) == [GRUPO]
    # Contactos + grupos, sin silenciados.
    c = {"inc": [], "pin": [], "exc": [], "include_contacts": True, "include_groups": True,
         "exclude_muted": True}
    assert te.resolver_carpeta(c, chats, contactos) == [ANA]
    # No contactos y bots, solo no leídos.
    c = {"include_non_contacts": True, "include_bots": True, "exclude_read": True}
    assert te.resolver_carpeta(c, chats, contactos) == [8]
    # Canales sin archivados; los fijados van primero y los excluidos nunca.
    c = {"pin": [7], "exc": [ANA], "include_channels": True, "exclude_archived": True}
    assert te.resolver_carpeta(c, chats, contactos) == [7]


def test_parametro_de_tema_al_enviar():
    from app.services.telegram.telegram_mensajes import _MensajesMixin
    assert _MensajesMixin._kw_tema(None) == {}
    assert _MensajesMixin._kw_tema(1) == {}
    assert _MensajesMixin._kw_tema(42) == {"message_thread_id": 42}
    assert _MensajesMixin._kw_tema(42, reply_to=7) == {}


# ---------------------------------------------------------------- con base de datos
@pytest.fixture
def cuenta():
    ejecutar_migraciones()
    db.execute("INSERT OR IGNORE INTO services (id, name, active) VALUES ('telegram', 'Telegram', 1)")
    db.execute("INSERT OR IGNORE INTO accounts (id, name, service_id, active, position) "
               "VALUES (?, '@prueba_estado', 'telegram', 1, 93)", (ACC,))
    db.execute("DELETE FROM telegram_chats WHERE account_id = ?", (ACC,))
    for cid, tipo in ((ANA, "private"), (GRUPO, "supergroup"), (CANAL, "channel")):
        db.execute("INSERT OR REPLACE INTO telegram_chats (id, account_id, chat_id, title, chat_type, "
                   "unread_count, muted) VALUES (?,?,?,?,?,5,0)", (f"{ACC}:{cid}", ACC, cid, str(cid), tipo))
    return ACC


def _fila(cid, cols="muted, archived, unread_count, COALESCE(last_read_message_id, 0), is_forum, chat_type"):
    return db.query_one(f"SELECT {cols} FROM telegram_chats WHERE id = ?", (f"{ACC}:{cid}",))


def test_migracion_crea_las_columnas(cuenta):
    cols = {r[1] for r in db.query("PRAGMA table_info(telegram_chats)")}
    assert {"archived", "is_forum"} <= cols
    assert db.query_one("PRAGMA user_version")[0] >= 27


def test_guardar_chat_con_silencio_archivo_y_foro(cuenta):
    from pyrogram import enums
    from app.services.telegram.telegram_service import telegram_service as svc
    chat = NS(id=FORO, title="Foro", type=enums.ChatType.FORUM, username=None, is_forum=True)
    dialog = NS(chat=chat, top_message=None, unread_messages_count=4, is_pinned=False, folder_id=1,
                raw=NS(notify_settings=NS(mute_until=None, silent=None)))
    svc._guardar_chat(ACC, dialog, notif_defaults={"chats": True}, ahora_ts=int(time.time()))
    muted, archived, unread, _l, foro, tipo = _fila(FORO)
    assert (muted, archived, unread, foro, tipo) == (1, 1, 4, 1, "supergroup")


def test_actualizaciones_en_vivo(cuenta):
    from pyrogram import raw
    from app.services.telegram.telegram_service import telegram_service as svc
    eventos = []
    from app.core.event_bus import event_bus

    def _oye(acc, cid):
        eventos.append((acc, cid))
    event_bus.subscribe("telegram_chat_updated", _oye)
    try:
        async def _todo():
            # Leído en otro dispositivo (chat privado).
            await svc._procesar_update_estado(None, ACC, raw.types.UpdateReadHistoryInbox(
                peer=raw.types.PeerUser(user_id=ANA), max_id=90, still_unread_count=1, pts=1, pts_count=1),
                "UpdateReadHistoryInbox")
            # Leído un supergrupo en otro dispositivo.
            await svc._procesar_update_estado(None, ACC, raw.types.UpdateReadChannelInbox(
                channel_id=501, max_id=10, still_unread_count=0, pts=1),
                "UpdateReadChannelInbox")
            # Silenciado para siempre desde el móvil.
            await svc._procesar_update_estado(None, ACC, raw.types.UpdateNotifySettings(
                peer=raw.types.NotifyPeer(peer=raw.types.PeerChannel(channel_id=503)),
                notify_settings=raw.types.PeerNotifySettings(mute_until=2 ** 31 - 1)),
                "UpdateNotifySettings")
            # Archivado desde otro dispositivo.
            await svc._procesar_update_estado(None, ACC, raw.types.UpdateFolderPeers(
                folder_peers=[raw.types.FolderPeer(peer=raw.types.PeerUser(user_id=ANA), folder_id=1)],
                pts=1, pts_count=1), "UpdateFolderPeers")
        asyncio.run(_todo())
    finally:
        event_bus.unsubscribe("telegram_chat_updated", _oye)
    muted, archived, unread, leido, _f, _t = _fila(ANA)
    assert (unread, leido, archived) == (1, 90, 1)
    assert _fila(GRUPO)[2] == 0
    assert _fila(CANAL)[0] == 1
    assert (ACC, ANA) in eventos and (ACC, None) in eventos


def test_lectura_de_un_tema_no_cambia_el_chat(cuenta):
    from pyrogram import raw
    from app.services.telegram.telegram_service import telegram_service as svc
    asyncio.run(svc._procesar_update_estado(None, ACC, raw.types.UpdateReadChannelInbox(
        channel_id=501, max_id=10, still_unread_count=0, pts=1), "UpdateReadChannelInbox"))
    upd = raw.types.UpdateReadHistoryInbox(peer=raw.types.PeerChannel(channel_id=501), max_id=20,
                                           still_unread_count=0, pts=1, pts_count=1, top_msg_id=7)
    db.execute("UPDATE telegram_chats SET unread_count = 3 WHERE id = ?", (f"{ACC}:{GRUPO}",))
    asyncio.run(svc._procesar_update_estado(None, ACC, upd, "UpdateReadHistoryInbox"))
    assert _fila(GRUPO)[2] == 3


def test_silencio_local(cuenta):
    from app.services.telegram.telegram_service import telegram_service as svc
    db.execute("UPDATE telegram_chats SET muted = 1 WHERE id = ?", (f"{ACC}:{CANAL}",))
    assert svc._chat_silenciado_local(ACC, CANAL) is True
    assert svc._chat_silenciado_local(ACC, ANA) is False
    assert svc._chat_silenciado_local(ACC, None) is False


def test_carpeta_guardada_resuelve_filtros(cuenta, monkeypatch):
    from app.services.telegram.telegram_service import telegram_service as svc
    def _run(coro, timeout=None):
        coro.close()
        return [{"id": 3, "title": "Canales", "inc": [], "pin": [], "exc": [],
                 "include_channels": True}]
    monkeypatch.setattr(svc, "_run", _run, raising=False)
    svc._guardar_carpetas(ACC)
    fila = db.query_one("SELECT chat_ids_json FROM telegram_folders WHERE account_id = ? AND folder_id = 3", (ACC,))
    assert json.loads(fila[0]) == [CANAL]
