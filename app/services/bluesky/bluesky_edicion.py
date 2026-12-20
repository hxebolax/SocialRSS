# -*- coding: utf-8 -*-
"""Edición de publicaciones de Bluesky: reglas y transformaciones PURAS (sin red ni wx).

Bluesky estrenó la edición en diciembre de 2026 (social-app #12551, AppView
packages/bsky/src/data-plane/server/indexing/post-edit.ts). No hay un endpoint nuevo: se
reescribe el registro con com.atproto.repo.putRecord, y el AppView solo ACEPTA la edición si:

- es la PRIMERA (POST_EDIT_LIMIT = 1) y llega dentro de los 5 minutos desde que indexó el post
  (el AppView da 30 s de margen; la app oficial muestra 5:00 de cuenta atrás);
- cambia solo text, langs, el alt de las imágenes y añade (nunca quita) etiquetas propias;
  todo lo demás (createdAt, reply, embed, facets salvo su «index»...) debe quedar IDÉNTICO,
  así que los enlaces, menciones y hashtags no pueden añadirse ni quitarse;
- la cuenta tiene al menos 7 días (comprobación de la app oficial).

El PDS acepta cualquier putRecord: si el AppView la rechaza, el post sigue mostrándose con
su versión anterior. Por eso, tras escribir, se comprueba con getPosts que el CID nuevo es el
visible (lo hace bluesky_publicar.editar_post_async).

Ojo: el registro se trata como JSON CRUDO. Reserializarlo con los modelos del SDK añade
«$type» a objetos anidados (aspectRatio, imagen, facet...) y el AppView lo vería como un
cambio no editable.
"""
import builtins
import copy
from datetime import datetime, timezone

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

VENTANA_EDICION_S = 5 * 60
# Margen del AppView para conexiones lentas y relojes algo desfasados.
MARGEN_SERVIDOR_S = 30
EDAD_MINIMA_CUENTA_DIAS = 7


class EdicionNoPermitida(Exception):
    """La edición incumple una regla del AppView (se explica al usuario tal cual)."""


def _parse_iso(valor):
    if not valor:
        return None
    try:
        txt = str(valor).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(txt)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def segundos_restantes(indexed_at, ahora=None, margen: int = 0) -> int:
    """Segundos que quedan para poder editar (0 si ya pasó la ventana o no se sabe)."""
    dt = _parse_iso(indexed_at)
    if dt is None:
        return 0
    ahora = ahora or datetime.now(timezone.utc)
    resto = (dt - ahora).total_seconds() + VENTANA_EDICION_S + margen
    return max(0, int(resto))


def formatear_restante(segundos: int) -> str:
    segundos = max(0, int(segundos))
    return "{0}:{1:02d}".format(segundos // 60, segundos % 60)


def motivo_no_editable(es_propio: bool, indexed_at, edited_at, ahora=None) -> str:
    """Motivo legible por el que no se puede editar, o "" si se puede."""
    if not es_propio:
        return _("Solo puedes editar tus propias publicaciones.")
    if edited_at:
        return _("Esta publicación ya se editó una vez. Bluesky solo permite una edición.")
    if segundos_restantes(indexed_at, ahora) <= 0:
        return _("Ya han pasado los 5 minutos en los que Bluesky permite editar una publicación.")
    return ""


def reindexar_facets(texto_original: str, facets, texto_nuevo: str):
    """Recalcula el «index» (bytes UTF-8) de cada facet en el texto nuevo, conservando el
    resto del facet IDÉNTICO (el AppView compara todo salvo el index).

    Cada facet apunta a un trozo del texto original (el enlace acortado, @handle o #tag tal
    como se escribió). Se busca ese mismo trozo en el texto nuevo, en orden; si falta alguno,
    la edición quitaría un enlace, mención o etiqueta, cosa que Bluesky no admite."""
    if not facets:
        return facets
    orig = (texto_original or "").encode("utf-8")
    nuevo = (texto_nuevo or "").encode("utf-8")
    con_pos = []
    for f in facets:
        idx = (f or {}).get("index") or {}
        try:
            ini, fin = int(idx.get("byteStart")), int(idx.get("byteEnd"))
        except (TypeError, ValueError):
            raise EdicionNoPermitida(_("La publicación tiene un enlace o mención con un formato "
                                       "que no se puede conservar al editar."))
        con_pos.append((ini, fin, f))
    con_pos.sort(key=lambda t: t[0])
    resultado = []
    cursor = 0
    for ini, fin, f in con_pos:
        trozo = orig[ini:fin]
        pos = nuevo.find(trozo, cursor) if trozo else -1
        if pos < 0:
            visible = trozo.decode("utf-8", "replace") or "?"
            raise EdicionNoPermitida(
                _("Falta «{0}» en el texto editado. Bluesky no deja quitar ni cambiar enlaces, "
                  "menciones ni etiquetas al editar: solo el resto del texto.").format(visible))
        copia = copy.deepcopy(f)
        nuevo_idx = dict(copia.get("index") or {})
        nuevo_idx["byteStart"] = pos
        nuevo_idx["byteEnd"] = pos + len(trozo)
        copia["index"] = nuevo_idx
        resultado.append(copia)
        cursor = pos + len(trozo)
    return resultado


def alts_de_registro(registro) -> list:
    """Textos alternativos actuales de las imágenes del registro (en orden), o [] si el post
    no lleva imágenes. Contempla imágenes sueltas y la cita con imágenes (recordWithMedia)."""
    imagenes = _imagenes_de_registro(registro)
    return [str((im or {}).get("alt") or "") for im in imagenes]


def _imagenes_de_registro(registro):
    embed = (registro or {}).get("embed") or {}
    tipo = embed.get("$type") or ""
    if tipo == "app.bsky.embed.images":
        return embed.get("images") or []
    if tipo == "app.bsky.embed.recordWithMedia":
        media = embed.get("media") or {}
        if media.get("$type") == "app.bsky.embed.images":
            return media.get("images") or []
    return []


def construir_registro_editado(registro, texto_nuevo: str, alts=None):
    """Copia del registro CRUDO con el texto nuevo (facets reindexados) y, si se dan, los
    textos alternativos nuevos de sus imágenes. No toca nada más."""
    if not isinstance(registro, dict):
        raise EdicionNoPermitida(_("No se pudo leer la publicación original."))
    texto_nuevo = (texto_nuevo or "").strip()
    if not texto_nuevo and not _imagenes_de_registro(registro) and not registro.get("embed"):
        raise EdicionNoPermitida(_("El texto no puede quedar vacío."))
    nuevo = copy.deepcopy(registro)
    facets = reindexar_facets(registro.get("text") or "", registro.get("facets"), texto_nuevo)
    nuevo["text"] = texto_nuevo
    if facets:
        nuevo["facets"] = facets
    else:
        nuevo.pop("facets", None)
    if alts is not None:
        imagenes = _imagenes_de_registro(nuevo)
        for i, im in enumerate(imagenes):
            if i < len(alts) and isinstance(im, dict):
                im["alt"] = (alts[i] or "").strip()
    return nuevo


def hay_cambios(registro, nuevo) -> bool:
    return (registro or {}) != (nuevo or {})
