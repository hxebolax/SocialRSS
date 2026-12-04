# -*- coding: utf-8 -*-
"""Publicaciones citadas en Bluesky y W Social: se lee de quién es la cita y qué dice."""
import builtins

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

from app.core.at_lectura import datos_cita, texto_cita, incorporar_cita


def _post_con_cita(tipo_embed="app.bsky.embed.record#view"):
    vista = {
        "$type": "app.bsky.embed.record#viewRecord",
        "uri": "at://did:plc:abc/app.bsky.feed.post/3n3qwpw62f226",
        "cid": "bafy",
        "author": {"did": "did:plc:abc", "handle": "europapress.es", "displayName": "Europa Press"},
        "value": {"$type": "app.bsky.feed.post", "text": "Garamendi afirma\nalgo", "createdAt": "2026-12-03T09:13:21Z"},
        "embeds": [{"$type": "app.bsky.embed.images#view",
                    "images": [{"thumb": "x", "fullsize": "y", "alt": ""}]}],
        "indexedAt": "2026-12-03T09:13:23Z",
    }
    if "recordwithmedia" in tipo_embed.lower():
        embed = {"$type": tipo_embed, "record": {"$type": "app.bsky.embed.record#view", "record": vista},
                 "media": {"$type": "app.bsky.embed.images#view", "images": []}}
    else:
        embed = {"$type": tipo_embed, "record": vista}
    return {
        "uri": "at://did:plc:yo/app.bsky.feed.post/3n3r2mboews26", "cid": "bafz",
        "author": {"did": "did:plc:yo", "handle": "ana.bsky.social", "displayName": "Ana"},
        "record": {"$type": "app.bsky.feed.post", "text": "Comentario", "createdAt": "2026-12-03T10:00:00Z"},
        "embed": embed, "indexedAt": "2026-12-03T10:00:00Z",
    }


def test_cita_simple_con_autor_texto_y_adjuntos():
    q = datos_cita(_post_con_cita()["embed"])
    assert q["h"] == "europapress.es" and q["n"] == "Europa Press" and q["m"] == 1
    assert texto_cita(q) == "Cita de Europa Press (@europapress.es): Garamendi afirma algo (con 1 adjunto)"
    assert texto_cita(q, con_usuario=False).startswith("Cita de Europa Press: ")


def test_cita_con_multimedia_propia():
    q = datos_cita(_post_con_cita("app.bsky.embed.recordWithMedia#view")["embed"])
    assert q["h"] == "europapress.es" and "Garamendi" in q["tx"]


def test_cita_no_disponible_bloqueada_y_feed():
    assert texto_cita(datos_cita({"$type": "app.bsky.embed.record#view",
                                  "record": {"$type": "app.bsky.embed.record#viewNotFound", "uri": "at://x"}})
                      ).startswith("Cita de una publicación eliminada")
    assert "bloqueada" in texto_cita(datos_cita({"$type": "app.bsky.embed.record#view",
                                                 "record": {"$type": "app.bsky.embed.record#viewBlocked",
                                                            "uri": "at://x"}}))
    feed = datos_cita({"$type": "app.bsky.embed.record#view",
                       "record": {"$type": "app.bsky.feed.defs#generatorView", "uri": "at://f",
                                  "displayName": "Ciencia"}})
    assert texto_cita(feed) == "Cita el feed Ciencia"
    assert datos_cita({"$type": "app.bsky.embed.images#view", "images": []}) == {}
    assert datos_cita(None) == {} and texto_cita({}) == ""


def test_cita_con_modelos_de_atproto():
    from atproto_client import models
    from atproto_client.models.utils import get_or_create
    post = get_or_create(_post_con_cita(), models.AppBskyFeedDefs.PostView, strict=False)
    q = datos_cita(post.embed)
    assert q["h"] == "europapress.es" and q["m"] == 1


def test_extraer_datos_post_guarda_la_cita_legible():
    from app.services.bluesky.bluesky_moddatos import extraer_datos_post
    d = extraer_datos_post(_post_con_cita())
    assert d["qv"]["h"] == "europapress.es"
    assert d["q"]["u"].endswith("3n3qwpw62f226")


def test_incorporar_cita_segun_plantilla():
    v = incorporar_cita({"content": "Comentario"}, "Cita de A: b", "De {author}. {content}. {date}.")
    assert v["content"] == "Comentario. Cita de A: b" and v["quote"] == "Cita de A: b"
    v = incorporar_cita({"content": "Comentario"}, "Cita de A: b", "{content}. {quote}")
    assert v["content"] == "Comentario"
    v = incorporar_cita({"content": "Hola."}, "", "{content}")
    assert v["content"] == "Hola." and v["quote"] == ""


def test_plantillas_at_conocen_quote():
    from app.core.plantillas import definicion
    for clave in ("bluesky_post", "wsocial_post"):
        assert "quote" in [c for c, _d in definicion(clave)["campos"]]
