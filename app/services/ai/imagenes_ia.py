# -*- coding: utf-8 -*-
"""Análisis con IA (descripción u OCR) de TODAS las imágenes de una publicación.

Antes solo se enviaba la primera imagen: si un post llevaba varias sin descripción, las
demás se quedaban sin describir. Aquí se descargan y analizan una a una (en el hilo de
fondo que llama) y se devuelve un único texto con «Imagen N: ...» por cada una. Si una
falla, se anota su error y se sigue con las demás; solo si fallan TODAS se lanza la
excepción, para que la interfaz avise como antes. Núcleo sin wx (lo usan Windows y Linux).
"""
import builtins
import logging
import os

if not hasattr(builtins, "_"):
    builtins._ = lambda s: s

log = logging.getLogger(__name__)

_CABECERAS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _analizar_una(url: str, modo: str, idioma: str, indice: int) -> str:
    import requests
    from app.core.paths import get_data_path
    ruta = get_data_path(f"temp/ia_imagen_{indice}.jpg")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    resp = requests.get(url, timeout=25, headers=_CABECERAS)
    resp.raise_for_status()
    ruta.write_bytes(resp.content)
    try:
        if modo == "ocr_local":
            from app.services.ai import ocr_local
            return ocr_local.ocr_imagen(str(ruta), idioma or "es") or ""
        from app.services.ai.ai_service import ai_service
        if modo == "ocr":
            return ai_service.ocr_imagen(ruta) or ""
        return ai_service.describir_imagen(ruta) or ""
    finally:
        try:
            os.remove(ruta)
        except OSError:
            pass


def analizar_imagenes(urls, modo: str = "describir", idioma: str = "es", ctx=None) -> str:
    """Analiza cada URL y devuelve el texto combinado. Con una sola imagen devuelve su
    resultado tal cual (sin el prefijo «Imagen 1»)."""
    urls = [u for u in (urls or []) if u]
    if not urls:
        return ""
    resultados = []
    errores = 0
    ultimo_error = None
    for i, url in enumerate(urls, 1):
        if ctx is not None and getattr(ctx, "cancelled", False):
            break
        try:
            resultados.append((i, (_analizar_una(url, modo, idioma, i) or "").strip(), None))
        except Exception as e:  # una imagen rota no debe impedir describir las demás
            log.debug("No se pudo analizar la imagen %s: %s", i, e)
            errores += 1
            ultimo_error = e
            resultados.append((i, "", e))
    if errores and errores == len(resultados):
        raise ultimo_error
    if len(urls) == 1:
        return resultados[0][1]
    es_ocr = modo in ("ocr", "ocr_local")
    partes = []
    for i, texto, err in resultados:
        if err is not None:
            cuerpo = _("no se pudo analizar ({0})").format(err)
        elif not texto:
            cuerpo = _("no se reconoció ningún texto") if es_ocr else _("sin resultado")
        else:
            cuerpo = texto
        partes.append(_("Imagen {0} de {1}: {2}").format(i, len(urls), cuerpo))
    # Si es OCR y ninguna tenía texto, se devuelve vacío para el aviso «sin texto».
    if es_ocr and not any(t for _i, t, e in resultados if e is None and t):
        return ""
    return "\n\n".join(partes)
