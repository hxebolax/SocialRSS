# -*- coding: utf-8 -*-
"""Teclas y enlaces comunes de los VISORES DE CONVERSACIÓN (Mastodon, Bluesky, W Social y X).

Petición de usuarios (2026-12-13): dentro de la conversación (Ctrl+Mayús+V) Intro no abría los
enlaces y las teclas de los buffers (responder, favorito...) solo funcionaban si eran las de
fábrica, porque cada visor tenía Ctrl+R, Ctrl+B... escritos a mano. Ahora:

- `accion_de_tecla` traduce la pulsación con las teclas ACTUALES del editor de atajos (las mismas
  acciones que en la lista principal) al nombre de acción que entiende cada visor.
- `abrir_enlaces` hace lo mismo que Intro en un buffer: un enlace se abre directamente y, si hay
  varios, se pregunta cuál.
"""
import builtins
import re

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

import wx

from app.core.speech import speak
from app.core.event_bus import event_bus

# (acción del editor de atajos, acción del visor)
ACCIONES_VISOR = (
    ("pub_responder", "responder"),
    ("pub_citar", "citar"),
    ("pub_boost_like", "favorito"),
    ("pub_impulsar", "impulsar"),
    ("ia_traducir", "traducir"),
    ("ver_descripcion", "descripcion"),
    ("ia_describir", "ia_imagen"),
    ("pub_abrir_navegador", "navegador"),
    ("pub_copiar_enlace", "copiar"),
    ("pub_menu_contextual", "menu"),
)

_RE_URL = re.compile(r"https?://[^\s\)\]<>\"']+")


def accion_de_tecla(event, admitidas):
    """Nombre de la acción del visor que corresponde a la pulsación (o None). `admitidas`: las
    acciones que ese visor sabe hacer. La tecla Aplicaciones siempre abre el menú."""
    from .shortcut_manager import coincide
    for accion, clave in ACCIONES_VISOR:
        if clave in admitidas:
            try:
                if coincide(accion, event):
                    return clave
            except Exception:
                continue
    if "menu" in admitidas and event.GetKeyCode() == wx.WXK_WINDOWS_MENU:
        return "menu"
    return None


def urls_de_texto(texto):
    """Enlaces escritos en un texto plano, sin duplicados y sin la puntuación final."""
    salida = []
    for u in _RE_URL.findall(texto or ""):
        u = u.rstrip(".,;:!?…")
        if u and u not in salida:
            salida.append(u)
    return salida


def urls_de_html(html):
    """Enlaces de un toot en HTML, como los guarda la lista: sin menciones ni hashtags."""
    if not html:
        return []
    salida = []
    try:
        from bs4 import BeautifulSoup
        for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
            clases = " ".join(a.get("class") or [])
            if "mention" in clases or "hashtag" in clases:
                continue
            href = a["href"]
            if href.startswith(("http://", "https://")) and href not in salida:
                salida.append(href)
    except Exception:
        salida = urls_de_texto(re.sub(r"<[^>]+>", " ", html))
    return salida


def abrir_enlaces(parent, urls):
    """Igual que Intro en un buffer: uno se abre ya; varios, se pregunta cuál."""
    from app.core.privacy import abrir_url, limpiar_url
    urls = [u for u in (urls or []) if u]
    if not urls:
        speak(_("No hay enlaces en esta publicación."), interrupt=True)
        event_bus.emit("sound_trigger", "warning")
        return
    if len(urls) == 1:
        url = limpiar_url(urls[0])
        speak(_("Abriendo enlace: {0}").format(url), interrupt=True)
        abrir_url(url)
        return
    dlg = wx.SingleChoiceDialog(parent, _("Seleccione el enlace que desea abrir:"),
                                _("Abrir Enlace"), urls)
    try:
        if dlg.ShowModal() == wx.ID_OK:
            url = limpiar_url(dlg.GetStringSelection())
            speak(_("Abriendo enlace: {0}").format(url), interrupt=True)
            abrir_url(url)
    finally:
        dlg.Destroy()


def con_tecla(texto, clave_visor):
    """Etiqueta de menú con la tecla ACTUAL de esa acción entre paréntesis (si tiene)."""
    from .shortcut_manager import shortcut_manager
    for accion, clave in ACCIONES_VISOR:
        if clave == clave_visor:
            try:
                combo = shortcut_manager.combo_legible(accion)
            except Exception:
                combo = ""
            return f"{texto} ({combo})" if combo else texto
    return texto
