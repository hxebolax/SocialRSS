# -*- coding: utf-8 -*-
"""Pruebas de regresión de Fase 1 (fix/compose-input-lag):
- Guardas `_modal_delante()` en Mastodon y Bluesky y puesta al día post-modal.
- Omisión de filas ya pintadas en `BlueskyController._filas_posts_actual()`.
- Debounce con `wx.Timer` reutilizable y supresión de `SetLabel`/`SetTitle` redundantes en compositores.
- Caché de `(mods, keycode)` en `ShortcutManager` con invalidación correcta.
- Persistencia diferida del cursor de `BlueskyJetstream`.
- Ausencia de `wx.TE_RICH2`, uso de `SetMaxLength(0)` en los 4 compositores editables y soporte de `Ctrl+Retroceso` en `AccessibleTextCtrl`.
"""
import builtins
import types

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import pytest

wx = pytest.importorskip("wx")


# ---------------------------------------------------------------------------
# Helpers reutilizables
# ---------------------------------------------------------------------------
class _FakeTimer:
    def __init__(self):
        self.running = False
        self.calls = []
        self.stops = 0

    def StartOnce(self, ms):
        self.running = True
        self.calls.append(ms)

    def IsRunning(self):
        return self.running

    def Stop(self):
        self.running = False
        self.stops += 1


class _FakeLabel:
    def __init__(self):
        self.labels = []
        self.colours = []

    def SetLabel(self, text):
        self.labels.append(text)

    def SetForegroundColour(self, colour):
        self.colours.append(colour)


class _FakeText:
    def __init__(self, value=""):
        self.value = value

    def GetValue(self):
        return self.value


class _FakeEvent:
    def __init__(self, obj=None, active=True, mods=0, key=0):
        self._obj = obj
        self._active = active
        self._mods = mods
        self._key = key
        self.skipped = False

    def Skip(self):
        self.skipped = True

    def GetEventObject(self):
        return self._obj

    def GetActive(self):
        return self._active

    def GetModifiers(self):
        return self._mods

    def GetKeyCode(self):
        return self._key


# ---------------------------------------------------------------------------
# 1. Guardas _modal_delante() en Bluesky y Mastodon + _on_activate_app
# ---------------------------------------------------------------------------
def test_bluesky_actualizar_incremental_difiere_con_modal_y_repinta_al_cerrar(monkeypatch):
    from app.ui import bluesky_controller_social as bcs
    from app.ui.bluesky_controller_carga import _CargaMixin
    from app.ui.bluesky_controller_social import _SocialMixin
    from app.ui.mf_diferido_modal import _Mf_diferido_modal

    class _Ctrl(_CargaMixin, _SocialMixin):
        def __init__(self, frame):
            self.f = frame
            self.filas_pedidas = 0

        def _filas_posts_actual(self, tipo):
            self.filas_pedidas += 1
            return [("1:at://did/app.bsky.feed.post/2", ["a"], "l", None, "2026-01-01")]

    class _Frame(_Mf_diferido_modal):
        def __init__(self):
            self.modal = True
            self.active_mastodon_account_id = None
            self.active_bluesky_account_id = 1
            self.active_timeline_type = "home"
            self._cargando_buffers = False
            self._bandeja_activa = False
            self.insertados = 0
            self.bluesky_ctrl = _Ctrl(self)

        def _modal_delante(self):
            return self.modal

        def _insertar_items_incremental(self, filas):
            self.insertados += 1
            return len(filas)

    conteo = {"n": 1}
    monkeypatch.setattr(bcs.db, "query_one", lambda sql, params=(): (conteo["n"],))
    callbacks = []
    monkeypatch.setattr(
        bcs.bluesky_service,
        "cargar_timeline_async",
        lambda acc, timeline_type="home", callback=None, **kw: callbacks.append(callback),
    )
    monkeypatch.setattr(bcs.event_bus, "emit", lambda *a, **kw: None)

    frame = _Frame()
    frame.bluesky_ctrl.actualizar_incremental()
    assert len(callbacks) == 1

    # Llega la respuesta mientras el compositor modal sigue abierto.
    conteo["n"] = 2
    callbacks[0](["nuevo"], None)
    assert frame.insertados == 0
    assert frame.bluesky_ctrl.filas_pedidas == 0
    assert frame._pendiente_tras_modal is True

    # Al cerrar el modal, _ponerse_al_dia_tras_modal repinta Bluesky una sola vez.
    frame.modal = False
    frame._ponerse_al_dia_tras_modal()
    frame._ponerse_al_dia_tras_modal()
    assert frame.insertados == 1
    assert frame.bluesky_ctrl.filas_pedidas == 1


def test_bluesky_tiempo_real_no_toca_ui_con_modal(monkeypatch):
    from app.ui import bluesky_controller_social as bcs
    from app.ui.bluesky_controller_carga import _CargaMixin
    from app.ui.bluesky_controller_social import _SocialMixin
    from app.ui.mf_diferido_modal import _Mf_diferido_modal

    class _Ctrl(_CargaMixin, _SocialMixin):
        def __init__(self, frame):
            self.f = frame
            self.inc_llamado = 0

        def actualizar_incremental(self):
            self.inc_llamado += 1

    class _Frame(_Mf_diferido_modal):
        def __init__(self):
            self.modal = True
            self.active_bluesky_account_id = 1
            self.active_timeline_type = "home"
            self.bluesky_ctrl = _Ctrl(self)

        def _modal_delante(self):
            return self.modal

    descargas = []
    monkeypatch.setattr(
        bcs.bluesky_service,
        "cargar_timeline_async",
        lambda acc, timeline_type="home", callback=None, **kw: descargas.append((acc, timeline_type, callback)),
    )

    frame = _Frame()
    frame.bluesky_ctrl._refrescar_tiempo_real()
    assert frame.bluesky_ctrl.inc_llamado == 0
    assert len(descargas) == 1
    assert descargas[0][0] == 1 and descargas[0][1] == "home"
    descargas[0][2](["post"], None)
    assert frame._pendiente_tras_modal is True


def test_sondear_chat_bluesky_difiere_con_modal(monkeypatch):
    from app.services.bluesky import bluesky_service
    from app.ui.mf_arranque_streaming import _Mf_arranque_streaming
    from app.ui.mf_diferido_modal import _Mf_diferido_modal

    class _Frame(_Mf_arranque_streaming, _Mf_diferido_modal):
        def __init__(self):
            self.modal = True
            self.active_bluesky_account_id = 1
            self._modo_lista = "bluesky_convos"
            self.convos_cargados = 0
            self.bluesky_ctrl = types.SimpleNamespace(
                _cargar_convos=lambda: setattr(self, "convos_cargados", self.convos_cargados + 1)
            )

        def _modal_delante(self):
            return self.modal

    cbs = []
    monkeypatch.setattr(bluesky_service, "chat_disponible", lambda acc: True)
    monkeypatch.setattr(bluesky_service, "sesion_caducada", lambda acc: False)
    monkeypatch.setattr(bluesky_service, "sincronizar_chat_async", lambda acc, callback=None: cbs.append(callback))

    frame = _Frame()
    frame._sondear_chat_bluesky(1)
    assert len(cbs) == 1
    cbs[0]({"convos": ["c1"], "nuevos": False}, None)
    assert frame.convos_cargados == 0
    assert frame._pendiente_tras_modal is True


def test_mastodon_incremental_y_contadores_respetan_modal(monkeypatch):
    from app.ui import mf_acciones_toot as mat
    from app.ui.mf_acciones_toot import _Mf_acciones_toot
    from app.ui.mf_diferido_modal import _Mf_diferido_modal

    class _Frame(_Mf_acciones_toot, _Mf_diferido_modal):
        def __init__(self):
            self.modal = True
            self._updating = False
            self._bandeja_activa = False
            self.active_mastodon_account_id = 1
            self.active_timeline_type = "home"
            self._modo_lista = "toots"
            self._cols_actuales = [("counts", "Contadores")]
            self.lista_items_db_ids = ["1:100"]
            self.lista_items = types.SimpleNamespace(GetTopItem=lambda: 0, GetCountPerPage=lambda: 10)
            self.insertados = 0
            self.contadores = 0

        def _modal_delante(self):
            return self.modal

        def _filas_mastodon_actual(self):
            return ["fila"]

        def _insertar_items_incremental(self, filas):
            self.insertados += 1
            return 1

        def _refrescar_contadores_mastodon(self):
            self.contadores += 1

        @staticmethod
        def _col_de_campo(cols, campo):
            return 0

    monkeypatch.setattr(mat.db, "query_one", lambda sql, params=(): ("100",))
    cbs_tl = []
    cbs_cnt = []
    monkeypatch.setattr(
        mat.mastodon_service,
        "cargar_timeline_async",
        lambda acc, timeline_type="home", min_id=None, callback=None: cbs_tl.append(callback),
    )
    monkeypatch.setattr(
        mat.mastodon_service,
        "refrescar_contadores_async",
        lambda acc, ids, callback=None: cbs_cnt.append(callback),
    )

    frame = _Frame()
    frame._actualizar_mastodon_incremental()
    cbs_tl[0](["toot"], None)
    assert frame.insertados == 0
    assert frame.contadores == 0
    assert frame._pendiente_tras_modal is True

    frame._refrescar_contadores_servidor()
    cbs_cnt[0](1, None)
    assert frame.contadores == 0


def test_on_activate_app_no_hace_catchup_si_hay_modal(monkeypatch):
    from app.ui import mf_acciones_toot as mat
    from app.ui.mf_acciones_toot import _Mf_acciones_toot

    class _Frame(_Mf_acciones_toot):
        def __init__(self):
            self.rescatado = 0
            self.catchup = 0

        def _modal_delante(self):
            return True

        def _rescatar_modal_al_activar(self):
            self.rescatado += 1

        def _catchup_ligero_al_enfocar(self):
            self.catchup += 1

    llamadas_call_after = []
    monkeypatch.setattr(mat.wx, "CallAfter", lambda fn, *a, **kw: llamadas_call_after.append(fn))

    frame = _Frame()
    evt = _FakeEvent(active=True)
    frame._on_activate_app(evt)
    assert evt.skipped is True
    assert frame.catchup == 0
    assert llamadas_call_after == [frame._rescatar_modal_al_activar]


# ---------------------------------------------------------------------------
# 2. BlueskyController._filas_posts_actual() omite filas ya pintadas
# ---------------------------------------------------------------------------
def test_bluesky_filas_posts_actual_omite_ya_en_lista(monkeypatch):
    from app.ui import bluesky_controller_carga as bcc
    from app.ui.bluesky_controller_carga import _CargaMixin

    class _Ctrl(_CargaMixin):
        def __init__(self, frame):
            self.f = frame
            self.formateados = []

        def _valores_post(self, r):
            self.formateados.append(r[0])
            return r[0], {"author": r[1], "content": r[3], "date": "ahora"}, r[4], None, "", r[3]

    frame = types.SimpleNamespace(
        active_bluesky_account_id=1,
        lista_items_db_ids=["1:at://did/post/viejo"],
        _cols_actuales=[("author", "Autor"), ("content", "Contenido")],
    )
    ctrl = _Ctrl(frame)

    rows = [
        ("1:at://did/post/nuevo", "Ana", "ana.bsky", "Hola", "2026-01-02T00:00:00Z"),
        ("1:at://did/post/viejo", "Luis", "luis.bsky", "Antes", "2026-01-01T00:00:00Z"),
    ]
    monkeypatch.setattr(
        bcc.db,
        "query",
        lambda sql, params=(): [] if "content_filters" in sql else list(rows),
    )
    monkeypatch.setattr(bcc, "limite_render", lambda *a, **kw: -1)
    monkeypatch.setattr(bcc.config, "get", lambda s, k, d=None: d)

    filas = ctrl._filas_posts_actual("home")
    assert [f[0] for f in filas] == ["1:at://did/post/nuevo", "1:at://did/post/viejo"]
    assert ctrl.formateados == ["1:at://did/post/nuevo"]
    assert filas[0][1] == ["Ana", "Hola"]
    assert filas[1][1] is None


# ---------------------------------------------------------------------------
# 3. Debounce con wx.Timer reutilizable y supresión de SetLabel/SetTitle redundantes
# ---------------------------------------------------------------------------
def test_mastodon_compose_timer_reutilizable_y_sin_setlabel_redundante(monkeypatch):
    from app.ui import mastodon_compose_acciones as mca
    from app.ui.mastodon_compose_acciones import _ComposeAccionesMixin

    monkeypatch.setattr(mca.config, "get", lambda s, k, d=None: True if k == "contador_en_vivo" else d)

    class _Dlg(_ComposeAccionesMixin):
        def __init__(self):
            self._titulo_base = "Nuevo Toot - Mastodon"
            self._max_chars = 500
            self._ultimo_lbl_contador = None
            self._ultimo_excedido = None
            self._ultimo_titulo_contador = self._titulo_base
            self._pendiente_restantes_titulo = None
            self._contador_timer = _FakeTimer()
            self._titulo_timer = _FakeTimer()
            self.txt_cuerpo = _FakeText("hola")
            self.txt_cw = _FakeText("")
            self.chk_cw = types.SimpleNamespace(IsChecked=lambda: False)
            self.lbl_contador = _FakeLabel()
            self.titulos = []

        def SetTitle(self, t):
            self.titulos.append(t)

    dlg = _Dlg()
    dlg._titulo_timer.running = True
    evt1, evt2 = _FakeEvent(), _FakeEvent()
    dlg._on_text_change(evt1)
    dlg._on_text_change(evt2)

    assert evt1.skipped and evt2.skipped
    assert dlg._contador_timer.calls == [180, 180]
    assert dlg._titulo_timer.stops >= 1  # no cambia título mientras teclea
    assert dlg.titulos == []

    # Dos recuentos con el mismo texto -> una sola llamada a SetLabel y SetForegroundColour.
    dlg._recontar_caracteres()
    dlg._recontar_caracteres()
    assert dlg.lbl_contador.labels == ["496"]
    assert len(dlg.lbl_contador.colours) == 1

    # El timer de título solo llama a SetTitle una vez por valor distinto.
    dlg._on_titulo_timer(None)
    dlg._on_titulo_timer(None)
    assert len(dlg.titulos) == 1

    # Destruir detiene ambos timers.
    dlg._on_destroy_timers(_FakeEvent(obj=dlg))
    assert not dlg._contador_timer.IsRunning()
    assert not dlg._titulo_timer.IsRunning()


def test_bluesky_compose_timer_reutilizable_y_sin_setlabel_redundante(monkeypatch):
    from app.ui import bluesky_dialogs as bd

    monkeypatch.setattr(bd.config, "get", lambda s, k, d=None: True if k == "contador_en_vivo" else d)

    class _Dlg:
        LIMITE = bd.BlueskyComposeDialog.LIMITE
        _on_text_change = bd.BlueskyComposeDialog._on_text_change
        _on_contador_timer = bd.BlueskyComposeDialog._on_contador_timer
        _on_titulo_timer = bd.BlueskyComposeDialog._on_titulo_timer
        _on_destroy_timers = bd.BlueskyComposeDialog._on_destroy_timers
        _recontar_caracteres = bd.BlueskyComposeDialog._recontar_caracteres

        def __init__(self):
            self._titulo_base = "Nuevo post de Bluesky"
            self._ultimo_lbl_contador = None
            self._ultimo_titulo_contador = self._titulo_base
            self._pendiente_restantes_titulo = None
            self._contador_timer = _FakeTimer()
            self._titulo_timer = _FakeTimer()
            self.txt = _FakeText("hola")
            self.lbl_contador = _FakeLabel()
            self.titulos = []

        def SetTitle(self, t):
            self.titulos.append(t)

    dlg = _Dlg()

    # Tecleo rápido: solo reprograma el mismo wx.Timer, NO toca lbl_contador ni título.
    dlg._titulo_timer.running = True
    evt = _FakeEvent()
    dlg._on_text_change(evt)
    assert evt.skipped is True
    assert dlg._contador_timer.calls == [180]
    assert dlg._titulo_timer.stops == 1
    assert dlg.lbl_contador.labels == []

    # Al disparar el debounce dos veces sin cambio, solo actualiza SetLabel una vez.
    dlg._on_contador_timer(None)
    dlg._on_contador_timer(None)
    assert len(dlg.lbl_contador.labels) == 1

    dlg._on_titulo_timer(None)
    dlg._on_titulo_timer(None)
    assert len(dlg.titulos) == 1

    dlg._on_destroy_timers(_FakeEvent(obj=dlg))
    assert not dlg._contador_timer.IsRunning()
    assert not dlg._titulo_timer.IsRunning()


def test_crosspost_timer_reutilizable_y_sin_setlabel_redundante(monkeypatch):
    from app.ui import crosspost_dialog as cd

    monkeypatch.setattr(cd.config, "get", lambda s, k, d=None: True if k == "contador_en_vivo" else d)

    class _Dlg:
        _on_text_change = cd.CrossPostDialog._on_text_change
        _on_contador_timer = cd.CrossPostDialog._on_contador_timer
        _on_destroy_timers = cd.CrossPostDialog._on_destroy_timers
        _actualizar_contador = cd.CrossPostDialog._actualizar_contador

        def __init__(self):
            self._ultimo_lbl_contador = None
            self._contador_timer = _FakeTimer()
            self.txt = _FakeText("mensaje")
            self.lbl_contador = _FakeLabel()

    dlg = _Dlg()

    evt = _FakeEvent()
    dlg._on_text_change(evt)
    assert evt.skipped is True
    assert dlg._contador_timer.calls == [180]
    assert dlg.lbl_contador.labels == []

    dlg._on_contador_timer(None)
    dlg._on_contador_timer(None)
    assert len(dlg.lbl_contador.labels) == 1

    dlg._on_destroy_timers(_FakeEvent(obj=dlg))
    assert not dlg._contador_timer.IsRunning()


# ---------------------------------------------------------------------------
# 4. Caché de (mods, keycode) en ShortcutManager
# ---------------------------------------------------------------------------
def test_shortcut_manager_cachea_par_evento_e_invalida_al_cambiar(monkeypatch):
    from app.ui.shortcut_manager import ShortcutManager

    sm = ShortcutManager()
    llamadas = []
    orig = ShortcutManager.combo_to_wx

    def _contando(combo, mid):
        llamadas.append(combo)
        return orig(combo, mid)

    monkeypatch.setattr(ShortcutManager, "combo_to_wx", staticmethod(_contando))

    ev_ctrl_h = _FakeEvent(mods=wx.MOD_CONTROL, key=ord("H"))
    ev_letra_a = _FakeEvent(mods=wx.MOD_NONE, key=ord("A"))

    # 10 pulsaciones -> solo se parsea una vez.
    for _ in range(5):
        assert sm.evento_coincide("ayuda_contexto", ev_ctrl_h) is True
        assert sm.evento_coincide("ayuda_contexto", ev_letra_a) is False
    assert len(llamadas) == 1

    # Cambiar un atajo invalida la caché y refleja la nueva tecla de inmediato.
    ev_orig = _FakeEvent(mods=wx.MOD_CONTROL | wx.MOD_SHIFT, key=ord("J"))
    assert sm.evento_coincide("insertar_fragmento", ev_orig) is True
    assert sm.establecer_atajo("insertar_fragmento", "Ctrl+Alt+Shift+J") is True
    try:
        ev_nuevo = _FakeEvent(mods=wx.MOD_CONTROL | wx.MOD_ALT | wx.MOD_SHIFT, key=ord("J"))
        assert sm.evento_coincide("insertar_fragmento", ev_orig) is False
        assert sm.evento_coincide("insertar_fragmento", ev_nuevo) is True
    finally:
        sm.restaurar("insertar_fragmento")
    assert sm.evento_coincide("insertar_fragmento", ev_orig) is True


# ---------------------------------------------------------------------------
# 5. Persistencia diferida del cursor de BlueskyJetstream
# ---------------------------------------------------------------------------
def test_jetstream_cursor_usa_set_diferido_y_flush_al_parar(monkeypatch):
    from app.core import config_manager as cm
    from app.services.bluesky.bluesky_jetstream import BlueskyJetstream

    estado = {}
    llamadas_set = []
    llamadas_diferido = []

    monkeypatch.setattr(cm.config, "get", lambda s, k, d=None: estado.get((s, k), d))
    monkeypatch.setattr(
        cm.config,
        "set",
        lambda s, k, v, **kw: (llamadas_set.append((s, k, dict(v))), estado.__setitem__((s, k), v)),
    )
    monkeypatch.setattr(
        cm.config,
        "set_diferido",
        lambda s, k, v, retraso=0.6: (llamadas_diferido.append((s, k, dict(v), retraso)), estado.__setitem__((s, k), v)),
    )

    js = BlueskyJetstream(clave_cursor="rt:1")
    js._cursor_us = 123456
    js._guardar_cursor()
    assert len(llamadas_diferido) == 1
    assert len(llamadas_set) == 0

    # Sin cambio de cursor no vuelve a escribir.
    js._guardar_cursor()
    assert len(llamadas_diferido) == 1

    # Al parar (inmediato=True) con cursor nuevo sí persiste de inmediato.
    js._cursor_us = 999999
    js._guardar_cursor(inmediato=True)
    assert len(llamadas_set) == 1
    assert llamadas_set[0][2]["rt:1"] == 999999


# ---------------------------------------------------------------------------
# 6. Compositores sin wx.TE_RICH2, SetMaxLength(0) y Ctrl+Retroceso en EDIT
# ---------------------------------------------------------------------------
def test_compositores_editables_sin_te_rich2_y_con_set_max_length_cero(monkeypatch):
    _app = wx.App.Get() or wx.App(False)

    from app.services.mastodon.mastodon_service import mastodon_service
    from app.ui.accessible_controls import AccessibleTextCtrl
    from app.ui.bluesky_dialogs import BlueskyComposeDialog
    from app.ui.crosspost_dialog import CrossPostDialog
    from app.ui.mastodon_compose import ComposeTootDialog
    from app.ui.thread_editor import ThreadEditorDialog

    monkeypatch.setattr(mastodon_service, "actualizar_limite_caracteres_async", lambda *a, **kw: None)
    monkeypatch.setattr(mastodon_service, "obtener_limite_caracteres", lambda *a, **kw: 500)
    monkeypatch.setattr(mastodon_service, "obtener_limite_descripcion", lambda *a, **kw: 1500)
    monkeypatch.setattr(mastodon_service, "visibilidad_predeterminada", lambda *a, **kw: "public")
    monkeypatch.setattr(mastodon_service, "version_api", lambda *a, **kw: 0)
    monkeypatch.setattr(CrossPostDialog, "_reunir_destinos", lambda self: [])

    llamadas_max_len = []
    orig_set_max_length = AccessibleTextCtrl.SetMaxLength

    def _spy_set_max_length(self, length):
        llamadas_max_len.append((self, length))
        return orig_set_max_length(self, length)

    monkeypatch.setattr(AccessibleTextCtrl, "SetMaxLength", _spy_set_max_length)

    casos = [
        (lambda: ComposeTootDialog(None, account_id=1), "txt_cuerpo"),
        (lambda: BlueskyComposeDialog(None, account_id=1), "txt"),
        (lambda: CrossPostDialog(None), "txt"),
        (lambda: ThreadEditorDialog(None, account_id=1), "txt_largo"),
    ]
    for construir, attr in casos:
        dlg = construir()
        try:
            ctrl = getattr(dlg, attr)
            assert isinstance(ctrl, AccessibleTextCtrl)
            assert ctrl.HasFlag(wx.TE_MULTILINE)
            assert not ctrl.HasFlag(wx.TE_RICH2)
            assert (ctrl, 0) in llamadas_max_len
        finally:
            dlg.Destroy()


def test_accessible_text_ctrl_borrado_y_descarte_del_selectivo():
    _app = wx.App.Get() or wx.App(False)
    from app.ui.accessible_controls import AccessibleTextCtrl

    class _KeyCharEv:
        def __init__(self, kc, uc=0, mods=0):
            self._kc = kc
            self._uc = uc
            self._mods = mods
            self.skipped = False

        def GetKeyCode(self):
            return self._kc

        def GetUnicodeKey(self):
            return self._uc

        def GetModifiers(self):
            return self._mods

        def Skip(self):
            self.skipped = True

    dlg = wx.Dialog(None)
    try:
        txt = AccessibleTextCtrl(dlg, style=wx.TE_MULTILINE)
        txt.SetMaxLength(0)
        assert not txt.HasFlag(wx.TE_RICH2)

        # --- Ctrl+Retroceso ---
        txt.SetValue("hola mundo")
        txt.SetInsertionPointEnd()
        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola "

        txt.SetValue("hola mundo   ")
        txt.SetInsertionPointEnd()
        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola "

        txt.SetValue("hola\nmundo")
        txt.SetInsertionPointEnd()
        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola\n"

        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola"

        txt.SetValue("hola 😀")
        txt.SetInsertionPointEnd()
        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola "

        txt.SetValue("hola mundo")
        txt.SetSelection(5, 10)
        txt._borrar_palabra_anterior()
        assert txt.GetValue() == "hola "

        # --- Ctrl+Supr ---
        txt.SetValue("hola mundo")
        txt.SetInsertionPoint(0)
        txt._borrar_palabra_siguiente()
        assert txt.GetValue() == "mundo"

        txt.SetValue("hola   mundo")
        txt.SetInsertionPoint(4)
        txt._borrar_palabra_siguiente()
        assert txt.GetValue() == "hola"

        txt.SetValue("hola\nmundo")
        txt.SetInsertionPoint(4)
        txt._borrar_palabra_siguiente()
        assert txt.GetValue() == "holamundo"

        txt.SetValue("hola 😀 mundo")
        txt.SetInsertionPoint(5)
        txt._borrar_palabra_siguiente()
        assert txt.GetValue() == "hola mundo"

        txt.SetValue("hola mundo")
        txt.SetSelection(0, 4)
        txt._borrar_palabra_siguiente()
        assert txt.GetValue() == " mundo"

        # --- Descarte de WM_CHAR(127): SOLO tras Ctrl+Retroceso, NUNCA para Supr (WXK_DELETE) ---
        txt.SetValue("hola mundo")
        txt.SetInsertionPointEnd()
        ev_ctrl_back = _KeyCharEv(wx.WXK_BACK, wx.WXK_BACK, wx.MOD_CONTROL)
        txt._on_key_down(ev_ctrl_back)
        assert ev_ctrl_back.skipped is False
        assert txt.GetValue() == "hola "

        ev_del_from_ctrl_back = _KeyCharEv(127, 127, wx.MOD_CONTROL)
        txt._on_char(ev_del_from_ctrl_back)
        assert ev_del_from_ctrl_back.skipped is False

        # Supr (WXK_DELETE == 127, unicodeKey == 0, mods == 0) SIEMPRE debe propagarse.
        ev_supr_kd = _KeyCharEv(wx.WXK_DELETE, wx.WXK_DELETE, 0)
        txt._on_key_down(ev_supr_kd)
        assert ev_supr_kd.skipped is True
        ev_supr_ch = _KeyCharEv(wx.WXK_DELETE, 0, 0)
        txt._on_char(ev_supr_ch)
        assert ev_supr_ch.skipped is True

        # Shift+Supr (cortar) también debe propagarse siempre.
        ev_shift_supr_kd = _KeyCharEv(wx.WXK_DELETE, wx.WXK_DELETE, wx.MOD_SHIFT)
        txt._on_key_down(ev_shift_supr_kd)
        assert ev_shift_supr_kd.skipped is True
        ev_shift_supr_ch = _KeyCharEv(wx.WXK_DELETE, 0, wx.MOD_SHIFT)
        txt._on_char(ev_shift_supr_ch)
        assert ev_shift_supr_ch.skipped is True

        # Carácter normal se propaga.
        ev_a = _KeyCharEv(ord("a"), ord("a"), 0)
        txt._on_char(ev_a)
        assert ev_a.skipped is True
    finally:
        dlg.Destroy()


def test_accessible_text_ctrl_seleccion_y_navegacion_parrafos():
    _app = wx.App.Get() or wx.App(False)
    from app.ui.accessible_controls import AccessibleTextCtrl

    class _KeyEv:
        def __init__(self, kc, mods=0):
            self._kc = kc
            self._mods = mods
            self.skipped = False

        def GetKeyCode(self):
            return self._kc

        def GetModifiers(self):
            return self._mods

        def Skip(self):
            self.skipped = True

    dlg = wx.Dialog(None)
    try:
        txt = AccessibleTextCtrl(dlg, style=wx.TE_MULTILINE)
        txt.SetMaxLength(0)

        # Ctrl+Shift+Inicio / Ctrl+Shift+Fin (y conservación de ancla al invertir)
        txt.SetValue("uno\ndos\ntres")
        pos_mitad = txt._longitud_nativa("uno\nd")
        txt.SetInsertionPoint(pos_mitad)

        ev_home = _KeyEv(wx.WXK_HOME, wx.MOD_CONTROL | wx.MOD_SHIFT)
        txt._on_key_down(ev_home)
        assert ev_home.skipped is False
        assert txt.GetSelection() == (0, pos_mitad)

        ev_end = _KeyEv(wx.WXK_END, wx.MOD_CONTROL | wx.MOD_SHIFT)
        txt._on_key_down(ev_end)
        assert ev_end.skipped is False
        assert txt.GetSelection() == (pos_mitad, txt.GetLastPosition())

        # Ctrl+Abajo / Ctrl+Arriba por párrafo (con líneas en blanco y emoji UTF-16)
        txt.SetValue("p1 😀\n\np2\nlinea b\n\np3")
        txt.SetInsertionPoint(0)

        for esperado in ("p1 😀\n\n", "p1 😀\n\np2\n", "p1 😀\n\np2\nlinea b\n\n"):
            ev = _KeyEv(wx.WXK_DOWN, wx.MOD_CONTROL)
            txt._on_key_down(ev)
            assert ev.skipped is False
            assert txt.GetRange(0, txt.GetInsertionPoint()) == esperado

        ev = _KeyEv(wx.WXK_DOWN, wx.MOD_CONTROL)
        txt._on_key_down(ev)
        assert txt.GetInsertionPoint() == txt.GetLastPosition()

        for esperado in ("p1 😀\n\np2\nlinea b\n\n", "p1 😀\n\np2\n", "p1 😀\n\n", ""):
            ev = _KeyEv(wx.WXK_UP, wx.MOD_CONTROL)
            txt._on_key_down(ev)
            assert ev.skipped is False
            assert txt.GetRange(0, txt.GetInsertionPoint()) == esperado

        # Ctrl+Shift+Abajo / Ctrl+Shift+Arriba (selección por párrafo)
        txt.SetInsertionPoint(0)
        txt._on_key_down(_KeyEv(wx.WXK_DOWN, wx.MOD_CONTROL | wx.MOD_SHIFT))
        assert txt.GetStringSelection() == "p1 😀\n\n"
        txt._on_key_down(_KeyEv(wx.WXK_DOWN, wx.MOD_CONTROL | wx.MOD_SHIFT))
        assert txt.GetStringSelection() == "p1 😀\n\np2\n"
        txt._on_key_down(_KeyEv(wx.WXK_UP, wx.MOD_CONTROL | wx.MOD_SHIFT))
        assert txt.GetStringSelection() == "p1 😀\n\n"

        # En solo lectura: Ctrl+Retroceso y Ctrl+Supr NO borran, pero Ctrl+Shift+Inicio sí selecciona.
        ro = AccessibleTextCtrl(dlg, value="uno\ndos", style=wx.TE_MULTILINE | wx.TE_READONLY)
        ro.SetInsertionPointEnd()
        ro._on_key_down(_KeyEv(wx.WXK_BACK, wx.MOD_CONTROL))
        ro._on_key_down(_KeyEv(wx.WXK_DELETE, wx.MOD_CONTROL))
        assert ro.GetValue() == "uno\ndos"
        ro._on_key_down(_KeyEv(wx.WXK_HOME, wx.MOD_CONTROL | wx.MOD_SHIFT))
        assert ro.GetSelection() == (0, ro.GetLastPosition())
    finally:
        dlg.Destroy()


def test_accessible_text_ctrl_paridad_win32_end_to_end():
    import sys
    if sys.platform != "win32":
        pytest.skip("Solo aplica a Win32 EDIT")

    import ctypes
    _app = wx.App.Get() or wx.App(False)
    from app.ui.accessible_controls import AccessibleTextCtrl

    user32 = ctypes.windll.user32
    WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
    VK_BACK, VK_SHIFT, VK_CONTROL = 0x08, 0x10, 0x11
    VK_END, VK_HOME = 0x23, 0x24
    VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x25, 0x26, 0x27, 0x28
    VK_INSERT, VK_DELETE = 0x2D, 0x2E

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint),
            ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_uint), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long),
        ]

    def _press(dlg, ctrl, vk, ctrl_down=False, shift_down=False, char_code=None):
        dlg_hwnd = int(dlg.GetHandle())
        hwnd = int(ctrl.GetHandle())
        state = (ctypes.c_ubyte * 256)()
        user32.GetKeyboardState(state)
        old_state = (ctypes.c_ubyte * 256)(*state)
        try:
            state[VK_CONTROL] = 0x80 if ctrl_down else 0x00
            state[VK_SHIFT] = 0x80 if shift_down else 0x00
            user32.SetKeyboardState(state)
            scan = user32.MapVirtualKeyW(vk, 0)
            lparam = 1 | (scan << 16)
            if vk in (VK_HOME, VK_END, VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_DELETE, VK_INSERT):
                lparam |= (1 << 24)
            msg = _MSG(hwnd, WM_KEYDOWN, vk, lparam, 0, 0, 0)
            if not user32.IsDialogMessageW(dlg_hwnd, ctypes.byref(msg)):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            if char_code is not None:
                user32.DispatchMessageW(ctypes.byref(_MSG(hwnd, WM_CHAR, char_code, lparam, 0, 0, 0)))
            m2 = _MSG()
            while user32.PeekMessageW(ctypes.byref(m2), hwnd, WM_CHAR, WM_CHAR, 1):
                user32.DispatchMessageW(ctypes.byref(m2))
            user32.DispatchMessageW(ctypes.byref(_MSG(hwnd, WM_KEYUP, vk, lparam | (1 << 30) | (1 << 31), 0, 0, 0)))
        finally:
            user32.SetKeyboardState(old_state)

    # Guardar el texto previo del portapapeles del usuario para restaurarlo al finalizar.
    prev_clip = None
    if wx.TheClipboard.Open():
        try:
            if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_UNICODETEXT)):
                data = wx.TextDataObject()
                if wx.TheClipboard.GetData(data):
                    prev_clip = data.GetText()
        finally:
            wx.TheClipboard.Close()

    dlg = wx.Dialog(None)
    try:
        txt = AccessibleTextCtrl(dlg, style=wx.TE_MULTILINE)
        txt.SetMaxLength(0)

        # 1. Supr sin selección y con selección
        txt.SetValue("hola mundo")
        txt.SetInsertionPoint(0)
        _press(dlg, txt, VK_DELETE)
        assert txt.GetValue() == "ola mundo"

        txt.SetValue("hola mundo")
        txt.SetSelection(0, 5)
        _press(dlg, txt, VK_DELETE)
        assert txt.GetValue() == "mundo"

        # 2. Ctrl+Retroceso con WM_CHAR(0x7F) + Supr inmediatamente después + Ctrl+Z
        txt.SetValue("hola mundo")
        txt.SetInsertionPointEnd()
        _press(dlg, txt, VK_BACK, ctrl_down=True, char_code=0x7F)
        assert txt.GetValue() == "hola "
        _press(dlg, txt, ord("Z"), ctrl_down=True)
        assert txt.GetValue() == "hola mundo"
        txt.SetInsertionPoint(0)
        _press(dlg, txt, VK_DELETE)
        assert txt.GetValue() == "ola mundo"

        # 3. Ctrl+Supr
        txt.SetValue("hola mundo")
        txt.SetInsertionPoint(0)
        _press(dlg, txt, VK_DELETE, ctrl_down=True)
        assert txt.GetValue() == "mundo"

        # 4. Ctrl+A, Ctrl+Inicio, Ctrl+Fin, Ctrl+Shift+Inicio, Ctrl+Shift+Fin
        txt.SetValue("uno\ndos\ntres")
        txt.SetInsertionPoint(5)
        _press(dlg, txt, ord("A"), ctrl_down=True)
        assert txt.GetSelection() == (0, txt.GetLastPosition())

        _press(dlg, txt, VK_HOME, ctrl_down=True)
        assert txt.GetInsertionPoint() == 0
        _press(dlg, txt, VK_END, ctrl_down=True)
        assert txt.GetInsertionPoint() == txt.GetLastPosition()

        pos_mid = txt._longitud_nativa("uno\nd")
        txt.SetInsertionPoint(pos_mid)
        _press(dlg, txt, VK_HOME, ctrl_down=True, shift_down=True)
        assert txt.GetSelection() == (0, pos_mid)
        _press(dlg, txt, VK_END, ctrl_down=True, shift_down=True)
        assert txt.GetSelection() == (pos_mid, txt.GetLastPosition())

        # 5. Shift+Flechas y Ctrl+Shift+Izq/Der
        txt.SetValue("hola mundo feliz")
        txt.SetInsertionPoint(5)
        _press(dlg, txt, VK_RIGHT, shift_down=True)
        assert txt.GetSelection() == (5, 6)
        txt.SetInsertionPoint(5)
        _press(dlg, txt, VK_RIGHT, ctrl_down=True, shift_down=True)
        assert txt.GetSelection() == (5, 11)
        txt.SetInsertionPoint(10)
        _press(dlg, txt, VK_LEFT, ctrl_down=True, shift_down=True)
        assert txt.GetSelection() == (5, 10)

        # 6. Portapapeles: Ctrl+C/V, Ctrl+X, Ctrl+Ins/Shift+Ins, Shift+Supr
        # El portapapeles es de todo Windows: si otro programa lo tiene abierto en ese instante, el
        # control no corta ni pega. Cada caso se repite unas veces antes de darlo por fallido.
        def _con_portapapeles(inicial, hasta, teclas, esperado):
            import time
            for _intento in range(10):
                txt.SetValue(inicial)
                txt.SetSelection(0, hasta)
                for vk, mods in teclas:
                    if vk is None:
                        txt.SetInsertionPointEnd()
                    else:
                        _press(dlg, txt, vk, **mods)
                if txt.GetValue() == esperado:
                    return
                time.sleep(0.1)
            assert txt.GetValue() == esperado

        al_final = (None, {})
        ctrl, mayus = {"ctrl_down": True}, {"shift_down": True}
        _con_portapapeles("abc def", 3, [(ord("C"), ctrl), al_final, (ord("V"), ctrl)], "abc defabc")
        _con_portapapeles("abc def", 4, [(ord("X"), ctrl)], "def")
        _con_portapapeles("xyz 123", 3, [(VK_INSERT, ctrl), al_final, (VK_INSERT, mayus)], "xyz 123xyz")
        _con_portapapeles("xyz 123", 4, [(VK_DELETE, mayus)], "123")
    finally:
        dlg.Destroy()
        if prev_clip is not None and wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(prev_clip))
            finally:
                wx.TheClipboard.Close()


# ---------------------------------------------------------------------------
# 7. Arreglos al integrar: menciones con varias líneas y guardado del cursor
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("previo, resto", [
    ("hola ", ""), ("uno\ndos\n", " y sigue\notra"), ("\U0001F600\n\U0001F680 ", " fin \U0001F600")])
def test_autocompletar_mencion_con_saltos_de_linea_y_emojis(monkeypatch, previo, resto):
    _app = wx.App.Get() or wx.App(False)
    import app.ui.mastodon_compose_acciones as mod
    from app.ui.accessible_controls import AccessibleTextCtrl

    class _Dlg:
        def __init__(self, *a):
            pass

        def ShowModal(self):
            return wx.ID_OK

        def GetSelection(self):
            return 0

        def Destroy(self):
            pass
    monkeypatch.setattr(mod.wx, "SingleChoiceDialog", _Dlg)
    monkeypatch.setattr(mod, "speak", lambda *a, **k: None)
    monkeypatch.setattr(mod.db, "query", lambda *a: [("@pepe@m.test", "Pepe")])
    marco = wx.Frame(None)
    try:
        c = mod._ComposeAccionesMixin.__new__(mod._ComposeAccionesMixin)
        c.txt_cuerpo = t = AccessibleTextCtrl(marco, style=wx.TE_MULTILINE)
        t.SetValue(previo + "@pe" + resto)
        t.SetInsertionPoint(t._longitud_nativa(previo + "@pe"))
        c._autocompletar_mencion()
        assert t.GetValue() == previo + "@pepe@m.test " + resto
        assert t.GetRange(0, t.GetInsertionPoint()) == previo + "@pepe@m.test "
    finally:
        marco.Destroy()


def test_cursor_jetstream_no_aplaza_los_guardados(monkeypatch):
    import inspect
    from app.core import config_manager as cm
    from app.services.bluesky import bluesky_jetstream as bj
    usados = []
    monkeypatch.setattr(cm.config, "set_diferido", lambda *a, **k: usados.append(k))
    js = bj.BlueskyJetstream(clave_cursor="rt:2")
    js._cursor_us = 5
    js._guardar_cursor()
    defecto = inspect.signature(cm.ConfigManager.set_diferido).parameters["retraso"].default
    assert usados and usados[0].get("retraso", defecto) < bj.INTERVALO_CURSOR_SEC / 10
