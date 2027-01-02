# -*- coding: utf-8 -*-
"""Nada se pierde entre refrescos en Mastodon ni en Bluesky, y las novedades de seguidores se guardan.

Sin red: servidores simulados que paginan como los de verdad y SQLite aislado."""
import pytest

from app.core.database import db
from app.core.migrations import ejecutar_migraciones
from app.core.task_manager import task_manager
from app.services.bluesky import bluesky_service
from app.services.mastodon import seguidores_historial
from app.services.mastodon.mastodon_service import mastodon_service

MASTO, BSKY = 9701, 9702


@pytest.fixture(autouse=True)
def _base(monkeypatch):
    ejecutar_migraciones()
    for acc, srv in ((MASTO, "mastodon"), (BSKY, "bluesky")):
        db.execute("DELETE FROM accounts WHERE id = ?", (acc,))
        for tabla in ("mastodon_timeline_statuses", "mastodon_statuses", "mastodon_notifications",
                      "bluesky_timeline_posts", "bluesky_posts", "bluesky_notifications",
                      "mastodon_seguidores_snapshot", "mastodon_seguidores_meta",
                      "mastodon_seguidores_historial"):
            db.execute(f"DELETE FROM {tabla} WHERE account_id = ?", (acc,))
        db.execute("INSERT INTO accounts (id, service_id, name, active, position) VALUES (?, ?, 'p', 1, 97)",
                   (acc, srv))

    def _ya(func, *a, callback=None, pass_context=True, **kw):
        try:
            res, err = func(None), None
        except Exception as e:
            res, err = None, e
        if callback:
            callback(res, err)
    monkeypatch.setattr(task_manager, "start_task", _ya)


# ------------------------------------------------------------------ Mastodon
def _toot(n):
    return {"id": str(n), "uri": f"https://m.test/{n}", "content": f"<p>toot {n}</p>",
            "created_at": f"2026-12-20T10:{n // 60 % 60:02d}:{n % 60:02d}+00:00", "visibility": "public",
            "sensitive": False, "spoiler_text": "", "favourited": False, "reblogged": False,
            "bookmarked": False, "account": {"display_name": "A", "username": "a", "acct": "a@m.test"}}


def _notif(n):
    return {"id": str(n), "type": "follow", "created_at": "2026-12-20T10:00:00+00:00",
            "account": {"display_name": "A", "username": "a", "acct": "a@m.test"}}


class _ServidorMasto:
    """min_id devuelve lo inmediatamente posterior, de más nuevo a más antiguo, como Mastodon."""

    def __init__(self, hacer=_toot):
        self.ids, self.hacer = [], hacer

    def _pagina(self, limit=40, min_id=None, max_id=None, **_kw):
        if min_id is not None:
            sel = [i for i in self.ids if i > int(min_id)][:limit]
        else:
            sel = [i for i in self.ids if max_id is None or i < int(max_id)][-limit:]
        return [self.hacer(i) for i in reversed(sel)]

    def timeline_home(self, **kw):
        return self._pagina(**kw)

    notifications = timeline_home

    def timeline_list(self, _lid, **kw):
        return self._pagina(**kw)

    def fetch_previous(self, pagina):
        return self._pagina(min_id=pagina[0]["id"])

    def fetch_next(self, pagina):
        return self._pagina(max_id=pagina[-1]["id"])


@pytest.fixture
def masto(monkeypatch):
    def _crear(hacer=_toot):
        srv = _ServidorMasto(hacer)
        monkeypatch.setattr(mastodon_service, "obtener_cliente", lambda _a: srv)
        monkeypatch.setattr(mastodon_service, "version_api", lambda _a: 0)
        return srv
    return _crear


def _refrescar(tl="home"):
    errores = []
    mastodon_service.cargar_timeline_async(MASTO, timeline_type=tl, callback=lambda r, e: errores.append(e))
    assert errores == [None]


def _guardados(tl="home"):
    return {int(r[0].split(":")[1]) for r in db.query(
        "SELECT status_db_id FROM mastodon_timeline_statuses WHERE account_id = ? AND timeline = ?", (MASTO, tl))}


def test_toot_en_vivo_tras_un_corte_no_salta_el_hueco(masto):
    srv = masto()
    srv.ids = list(range(1001, 1011))
    _refrescar()
    srv.ids = list(range(1001, 1151))      # 140 toots durante un corte...
    assert mastodon_service.procesar_evento_stream(MASTO, "home", "update", _toot(1150))   # ...y uno en vivo
    _refrescar()
    assert _guardados() == set(srv.ids)
    # Todo confirmado: el siguiente refresco ya parte del último.
    assert not db.query("SELECT 1 FROM mastodon_timeline_statuses WHERE account_id = ? AND provisional = 1", (MASTO,))


def test_evento_en_vivo_no_desconfirma_lo_ya_descargado(masto):
    srv = masto()
    srv.ids = [1001, 1002]
    _refrescar()
    mastodon_service.procesar_evento_stream(MASTO, "home", "update", _toot(1002))
    assert not db.query("SELECT 1 FROM mastodon_timeline_statuses WHERE account_id = ? AND provisional = 1", (MASTO,))


def test_notificacion_en_vivo_tras_un_corte_no_salta_el_hueco(masto):
    srv = masto(_notif)
    srv.ids = [1, 2]
    _refrescar("notifications")
    srv.ids = list(range(1, 91))
    assert mastodon_service.procesar_evento_stream(MASTO, "notifications", "notification", _notif(90))
    _refrescar("notifications")
    ids = {int(r[0]) for r in db.query(
        "SELECT notification_id FROM mastodon_notifications WHERE account_id = ?", (MASTO,))}
    assert ids == set(srv.ids)


def test_una_lista_conserva_lo_anterior_y_rellena(masto):
    srv = masto()
    srv.ids = list(range(1001, 1031))
    n = []
    for _ in range(2):
        mastodon_service.cargar_timeline_lista_async(MASTO, "7", "list:7", callback=lambda r, e: n.append((r, e)))
        srv.ids = list(range(1001, 1131))
    assert n == [(30, None), (100, None)]
    assert _guardados("list:7") == set(srv.ids)


def test_reconexion_silenciosa_pide_lo_perdido(monkeypatch):
    import app.services.mastodon.streaming_manager as sm
    oyentes, avisos, eventos = [], [], []

    class _Cliente:
        def stream_healthy(self):
            return True

        def stream_user(self, listener, **_kw):
            oyentes.append(listener)
            return object()
    monkeypatch.setattr(mastodon_service, "obtener_cliente", lambda _a: _Cliente())
    g = sm.MastodonStreamingManager(lambda *a: eventos.append(a), on_reconnect=lambda: avisos.append(1))
    g._account_id, g._claves, g._gen = MASTO, ("home",), 1
    g._arrancar(MASTO, ("home",), 1)
    o = oyentes[0]
    o.handle_heartbeat()
    o.on_update(_toot(1))
    assert not avisos and len(eventos) == 1
    o.on_abort(Exception("corte"))
    assert not avisos                 # aún sin conexión: pedir ahora fallaría
    o.handle_heartbeat()
    o.handle_heartbeat()
    assert len(avisos) == 1


# ------------------------------------------------------------------ Bluesky
def _fecha(n):
    return f"2026-12-20T10:{n // 60:02d}:{n % 60:02d}.000Z"


def _post(n, repost=None):
    fv = {"post": {"uri": f"at://did:plc:x/app.bsky.feed.post/{n}", "cid": f"c{n}",
                   "author": {"did": "did:plc:a", "handle": "a.test", "display_name": "A"},
                   "record": {"text": f"post {n}", "created_at": _fecha(n)}, "indexed_at": _fecha(n)}}
    return fv


class _ServidorBsky:
    def __init__(self):
        self.ids, self.peticiones, self.falla_en = [], 0, None

    def get_timeline(self, cursor=None, limit=40):
        self.peticiones += 1
        if self.falla_en == self.peticiones:
            raise RuntimeError("sin red")
        sel = [i for i in reversed(self.ids) if cursor is None or i < int(cursor)][:limit]
        return {"feed": [_post(i) for i in sel],
                "cursor": str(sel[-1]) if sel and sel[-1] != self.ids[0] else None}


@pytest.fixture
def bsky(monkeypatch):
    srv = _ServidorBsky()
    monkeypatch.setattr(bluesky_service, "obtener_cliente", lambda _a: srv)
    monkeypatch.setattr(bluesky_service, "prefs_moderacion", lambda *a, **k: {})
    monkeypatch.setattr(bluesky_service, "abortar_si_sesion_caducada", lambda *a, **k: False)
    monkeypatch.setattr(bluesky_service, "_get_con_reintentos", lambda _a, fn, intentos=3: fn())
    return srv


def _refrescar_bsky():
    err = []
    bluesky_service.cargar_timeline_async(BSKY, "home", callback=lambda r, e: err.append(e))
    return err[0]


def _orden_bsky():
    return [int(r[0].rsplit("/", 1)[1]) for r in db.query(
        "SELECT post_db_id FROM bluesky_timeline_posts WHERE account_id = ? AND timeline = 'home' "
        "ORDER BY sort_key DESC", (BSKY,))]


def test_bluesky_rellena_el_hueco_en_orden(bsky):
    bsky.ids = list(range(1, 101))
    assert _refrescar_bsky() is None
    assert len(_orden_bsky()) == 40 and bsky.peticiones == 1    # primera vez: solo una página
    bsky.ids = list(range(1, 401))
    assert _refrescar_bsky() is None
    assert _orden_bsky()[:340] == list(range(400, 60, -1))
    antes = bsky.peticiones
    assert _refrescar_bsky() is None
    assert bsky.peticiones == antes + 1                         # al día: una sola petición


def test_bluesky_si_falla_a_medias_se_reintenta_entero(bsky):
    bsky.ids = list(range(1, 41))
    _refrescar_bsky()
    bsky.ids = list(range(1, 301))
    bsky.falla_en = bsky.peticiones + 2
    assert _refrescar_bsky() is not None
    assert max(_orden_bsky()) == 40
    assert _refrescar_bsky() is None
    assert _orden_bsky() == list(range(300, 0, -1))


# ------------------------------------------------------------------ Novedades de seguidores
def test_las_consultas_de_seguidores_se_conservan(monkeypatch):
    class _C:
        seguidores = [1, 2]

        def account_followers(self, _me, limit=80):
            return [{"id": i, "acct": f"u{i}", "display_name": f"Usuario {i}"} for i in self.seguidores]

        def fetch_next(self, _p):
            return None
    c = _C()
    monkeypatch.setattr(mastodon_service, "obtener_cliente", lambda _a: c)
    monkeypatch.setattr(mastodon_service, "_obtener_me_id", lambda *_a: "1")
    res = []

    def consultar():
        mastodon_service.novedades_seguidores_async(MASTO, callback=lambda r, e: res.append((r, e)))
        assert res[-1][1] is None
        return res[-1][0]
    assert consultar()["primera_vez"]
    c.seguidores = [2, 3]
    r = consultar()
    assert [d["acct"] for d in r["nuevos"]] == ["u3"] and r["anteriores"] == []
    r = consultar()                                    # se repite: antes se perdía lo anterior
    assert not r["nuevos"] and len(r["anteriores"]) == 1
    t = seguidores_historial.texto(r)
    assert "Usuario 3 (@u3)" in t and "Usuario 1 (@u1)" in t
    consultar()
    assert len(seguidores_historial.leer(MASTO)) == 1  # sin cambios no se guarda nada


def test_historial_de_seguidores_con_tope():
    for i in range(seguidores_historial.MAX_CONSULTAS + 5):
        seguidores_historial.guardar(MASTO, "2026-12-20T10:00:00+00:00", i, [{"acct": "a", "display_name": ""}], [], "completa")
    filas = seguidores_historial.leer(MASTO)
    assert len(filas) == seguidores_historial.MAX_CONSULTAS and filas[0]["total"] == i
