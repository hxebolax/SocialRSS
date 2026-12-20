# -*- coding: utf-8 -*-
"""Edición de publicaciones de Bluesky (reglas del AppView) y descripción con IA de TODAS
las imágenes de una publicación."""
import builtins
from datetime import datetime, timedelta, timezone

import pytest

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

from app.services.bluesky import bluesky_edicion as ed


def _registro():
    texto = "hola https://ejemplo.com/a… #tag"
    b = texto.encode("utf-8")
    ini_l = b.find(b"https://")
    fin_l = b.find(" #".encode())
    ini_t = b.find(b"#tag")
    return {
        "$type": "app.bsky.feed.post",
        "text": texto,
        "createdAt": "2026-12-20T10:00:00.000Z",
        "langs": ["es"],
        "via": "OtroCliente",
        "facets": [
            {"$type": "app.bsky.richtext.facet",
             "index": {"$type": "app.bsky.richtext.facet#byteSlice", "byteStart": ini_l, "byteEnd": fin_l},
             "features": [{"$type": "app.bsky.richtext.facet#link", "uri": "https://ejemplo.com/a/largo"}]},
            {"index": {"byteStart": ini_t, "byteEnd": ini_t + 4},
             "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": "tag"}]},
        ],
        "embed": {"$type": "app.bsky.embed.images", "images": [
            {"alt": "", "image": {"$type": "blob", "ref": {"$link": "bafk"}, "mimeType": "image/jpeg", "size": 1}},
            {"alt": "vieja", "image": {"$type": "blob", "ref": {"$link": "bafk2"}, "mimeType": "image/png", "size": 2}},
        ]},
    }


def test_reindexa_facets_y_conserva_todo_lo_demas():
    reg = _registro()
    nuevo = ed.construir_registro_editado(reg, "¡Hola, mundo! https://ejemplo.com/a… y #tag")
    b = nuevo["text"].encode("utf-8")
    f0, f1 = nuevo["facets"]
    assert b[f0["index"]["byteStart"]:f0["index"]["byteEnd"]] == "https://ejemplo.com/a…".encode("utf-8")
    assert b[f1["index"]["byteStart"]:f1["index"]["byteEnd"]] == b"#tag"
    # Todo lo que no es editable queda idéntico (incluidos los $type anidados).
    for clave in ("createdAt", "via", "embed", "langs", "$type"):
        assert nuevo[clave] == reg[clave]
    assert f0["features"] == reg["facets"][0]["features"]
    assert f0["$type"] == "app.bsky.richtext.facet"
    assert f0["index"]["$type"] == "app.bsky.richtext.facet#byteSlice"
    assert reg["text"] == "hola https://ejemplo.com/a… #tag"  # el original no se toca


def test_quitar_un_enlace_o_etiqueta_no_se_permite():
    with pytest.raises(ed.EdicionNoPermitida):
        ed.construir_registro_editado(_registro(), "hola #tag")
    with pytest.raises(ed.EdicionNoPermitida):
        ed.construir_registro_editado(_registro(), "hola https://ejemplo.com/a…")


def test_cambia_alts_de_las_imagenes():
    reg = _registro()
    assert ed.alts_de_registro(reg) == ["", "vieja"]
    nuevo = ed.construir_registro_editado(reg, reg["text"], ["un gato", "un perro"])
    assert ed.alts_de_registro(nuevo) == ["un gato", "un perro"]
    assert nuevo["embed"]["images"][0]["image"] == reg["embed"]["images"][0]["image"]
    assert ed.hay_cambios(reg, nuevo)
    assert not ed.hay_cambios(reg, ed.construir_registro_editado(reg, reg["text"]))


def test_post_sin_facets():
    reg = {"$type": "app.bsky.feed.post", "text": "abc", "createdAt": "x"}
    nuevo = ed.construir_registro_editado(reg, "abcd")
    assert nuevo["text"] == "abcd" and "facets" not in nuevo


def test_ventana_de_cinco_minutos_y_una_sola_edicion():
    ahora = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    hace = lambda s: (ahora - timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
    assert ed.segundos_restantes(hace(60), ahora) == 240
    assert ed.segundos_restantes(hace(301), ahora) == 0
    assert ed.segundos_restantes(hace(310), ahora, margen=ed.MARGEN_SERVIDOR_S) == 20
    assert ed.formatear_restante(65) == "1:05"
    assert ed.motivo_no_editable(True, hace(10), "", ahora) == ""
    assert ed.motivo_no_editable(False, hace(10), "", ahora)
    assert ed.motivo_no_editable(True, hace(10), "2026-12-20T10:00:00Z", ahora)
    assert ed.motivo_no_editable(True, hace(400), "", ahora)
    assert ed.motivo_no_editable(True, "", "", ahora)


# ---------------------------------------------------------------- imágenes con IA
def test_describe_todas_las_imagenes(monkeypatch):
    from app.services.ai import imagenes_ia
    vistas = []

    def falsa(url, modo, idioma, indice):
        vistas.append(url)
        if url == "rota":
            raise RuntimeError("404")
        return f"desc de {url}"
    monkeypatch.setattr(imagenes_ia, "_analizar_una", falsa)
    txt = imagenes_ia.analizar_imagenes(["a", "rota", "c"], "describir")
    assert vistas == ["a", "rota", "c"]
    assert "Imagen 1 de 3: desc de a" in txt
    assert "Imagen 2 de 3: no se pudo analizar" in txt
    assert "Imagen 3 de 3: desc de c" in txt
    # Con una sola imagen, el resultado tal cual.
    assert imagenes_ia.analizar_imagenes(["a"], "describir") == "desc de a"


def test_si_fallan_todas_se_lanza_el_error(monkeypatch):
    from app.services.ai import imagenes_ia
    monkeypatch.setattr(imagenes_ia, "_analizar_una",
                        lambda *a: (_ for _ in ()).throw(RuntimeError("sin IA")))
    with pytest.raises(RuntimeError):
        imagenes_ia.analizar_imagenes(["a", "b"], "describir")


def test_ocr_sin_texto_en_ninguna_devuelve_vacio(monkeypatch):
    from app.services.ai import imagenes_ia
    monkeypatch.setattr(imagenes_ia, "_analizar_una", lambda *a: "  ")
    assert imagenes_ia.analizar_imagenes(["a", "b"], "ocr") == ""
