# -*- coding: utf-8 -*-
"""Presentación de REPOSTS y RESPUESTAS en las redes de AT Protocol (Bluesky y W Social).

Funciones puras (sin wx ni base de datos) para poder probarlas aisladas:

- Datos: quién reposteó (a partir del motivo `reason` que da el servidor) y a quién responde una
  publicación (a partir del `reply` hidratado del FeedViewPost, lexicon app.bsky.feed.defs#replyRef,
  cuyo `parent` puede ser postView, notFoundPost o blockedPost).
- Lectura: cómo se cuenta un repost ("Mensaje de Y reposteado por X", el formato histórico, o
  "X reposteó el mensaje de Y") y si se antepone "En respuesta a @x" al texto. Ambas cosas son
  preferencias por red; los valores por defecto reproducen exactamente lo de siempre.
"""
import json

# Formatos del repost en la lista.
FORMATO_REPOST_ORIGINAL = "original"    # De Y. [Reposteado por @X] texto   (el de siempre)
FORMATO_REPOST_QUIEN = "repostea"       # De X. Reposteó el mensaje de Y: texto
FORMATOS_REPOST = (FORMATO_REPOST_ORIGINAL, FORMATO_REPOST_QUIEN)


def _g(obj, *nombres, default=None):
    """Lee un atributo o clave probando varios nombres (modelos atproto o dicts)."""
    if obj is None:
        return default
    for n in nombres:
        v = obj.get(n) if isinstance(obj, dict) else getattr(obj, n, None)
        if v is not None:
            return v
    return default


def did_de_uri(uri) -> str:
    """DID del autor de una AT-URI (at://did:plc:xxx/app.bsky.feed.post/rkey). Ojo: los DID llevan
    dos puntos, así que se corta por barras, nunca por ':'."""
    s = str(uri or "")
    if not s.startswith("at://"):
        return ""
    return s[5:].split("/", 1)[0]


def autor_del_padre(feed_item, parent_uri, author_did="", author_handle="", author_name=""):
    """(handle, nombre) del autor de la publicación a la que responde `feed_item`.

    1. Si el servidor hidrató la respuesta (FeedViewPost.reply.parent es un postView), su autor.
    2. Si el padre es del MISMO autor (un hilo propio), el propio autor: eso se sabe por el DID de
       la URI del padre sin pedir nada a la red.
    3. Si no hay forma de saberlo (búsquedas, menciones, padre borrado o bloqueado), ("", "").
       La interfaz intenta además resolverlo con la caché local al pintar.
    """
    reply = _g(feed_item, "reply") if feed_item is not None and _g(feed_item, "post") is not None else None
    padre = _g(reply, "parent")
    if padre is not None:
        autor = _g(padre, "author")
        # blockedPost también trae author, pero solo con el DID (blockedAuthor): sin handle no sirve.
        handle = _g(autor, "handle", default="") or ""
        if handle:
            nombre = _g(autor, "display_name", "displayName", default="") or handle
            return handle, nombre
    if parent_uri and author_did and did_de_uri(parent_uri) == author_did:
        return author_handle or "", author_name or author_handle or ""
    return "", ""


def repost_de_reason(reason):
    """(handle, nombre) de quien reposteó, a partir del `reason` de un FeedViewPost."""
    if reason is None:
        return "", ""
    tipo = str(_g(reason, "py_type", "$type", default="") or "").lower()
    if "repost" not in tipo:
        return "", ""
    by = _g(reason, "by")
    handle = _g(by, "handle", default="") or ""
    nombre = _g(by, "display_name", "displayName", default="") or handle
    return handle, nombre


def repost_de_reason_json(reason_json):
    """(handle, nombre) de quien reposteó, a partir del motivo guardado en JSON por buffer
    (bluesky_timeline_posts.reason_json, volcado con by_alias: claves $type, by.displayName...)."""
    if not reason_json:
        return "", ""
    try:
        datos = json.loads(reason_json)
    except (TypeError, ValueError):
        return "", ""
    if not isinstance(datos, dict):
        return "", ""
    return repost_de_reason(datos)


def _nombre_visible(nombre, handle, con_usuario):
    """Cómo se nombra a una cuenta en la lectura, respetando "mostrar nombres de usuario"."""
    nombre = (nombre or "").strip()
    handle = (handle or "").strip()
    if con_usuario and handle:
        return f"{nombre} (@{handle})" if nombre and nombre != handle else f"@{handle}"
    return nombre or (f"@{handle}" if handle else "")


def mi_handle(servicio, account_id) -> str:
    """Handle de la cuenta propia SIN red: el que el servicio ya tiene en memoria o, si aún no,
    el nombre de la cuenta ("@handle", como se da de alta). "" si no se sabe."""
    try:
        yo = (getattr(servicio, "_me", None) or {}).get(account_id) or {}
        handle = yo.get("handle", "") if isinstance(yo, dict) else ""
        if handle:
            return handle
        from app.core.database import db
        fila = db.query_one("SELECT name FROM accounts WHERE id = ?", (account_id,))
        nombre = str(fila[0] or "") if fila else ""
        return nombre[1:] if nombre.startswith("@") else ""
    except Exception:
        return ""


# Cuántos niveles del hilo reciben aviso de una respuesta. En el AppView oficial de AT Protocol
# (packages/bsky/.../indexing/plugins/post.ts, idéntico en el fork de W Social)
# REPLY_NOTIF_DEPTH = 5 contando la propia respuesta (altura 0): el padre y hasta 3 más arriba.
AVISO_RESPUESTA_NIVELES = 4


def contexto_desde_hilo(thread, mi_did="", mi_handle=""):
    """Recorre hacia arriba el hilo de getPostThread (pedido desde la publicación a la que se
    responde) y devuelve {"padre": {handle, nombre, texto} o None, "avisados": [{handle, nombre}],
    "yo": handle}. "avisados" = autores que recibirán aviso de la respuesta según la regla
    oficial, sin repetidos y sin la cuenta propia. Una publicación borrada o bloqueada corta la
    cadena (el servidor tampoco sigue por ahí)."""
    padre, avisados, vistos = None, [], {mi_did} if mi_did else set()
    nodo, nivel = thread, 0
    while nodo is not None and nivel < AVISO_RESPUESTA_NIVELES:
        post = _g(nodo, "post")
        if post is None:
            break
        autor = _g(post, "author")
        handle = _g(autor, "handle", default="") or ""
        datos = {"handle": handle,
                 "nombre": _g(autor, "display_name", "displayName", default="") or handle}
        if padre is None:
            padre = dict(datos, texto=_g(_g(post, "record"), "text", default="") or "")
        did = _g(autor, "did", default="") or handle
        if did not in vistos:
            vistos.add(did)
            avisados.append(datos)
        nodo = _g(nodo, "parent")
        nivel += 1
    return {"padre": padre, "avisados": avisados, "yo": mi_handle or ""}


def menciones_al_responder(autor_handle, texto, mi_handle="") -> str:
    """"@autor @mencionado ... " para empezar una respuesta como en Mastodon (y como FastSM o
    TWBlue): el autor de la publicación y quien ella menciona, sin la cuenta propia ni
    repetidos. Es OPCIONAL en Bluesky (Preferencias): el servidor ya avisa a los de encima en el
    hilo sin menciones, y cada mención ocupa caracteres del límite de 300."""
    from app.services.bluesky.bluesky_facets import detectar_facets
    yo = str(mi_handle or "").strip().lstrip("@").lower()
    salida, vistos = [], {yo} if yo else set()
    candidatos = [autor_handle] + [f["valor"] for f in detectar_facets(texto or "")
                                   if f.get("tipo") == "mention"]
    for h in candidatos:
        h = str(h or "").strip().lstrip("@")
        if h and h.lower() not in vistos:
            vistos.add(h.lower())
            salida.append("@" + h)
    return (" ".join(salida) + " ") if salida else ""


def _lista_legible(elementos):
    if not elementos:
        return ""
    if len(elementos) == 1:
        return elementos[0]
    return _("{0} y {1}").format(", ".join(elementos[:-1]), elementos[-1])


def texto_contexto_respuesta(ctx) -> str:
    """Texto del campo "Respondiendo a" del editor, a partir de contexto_respuesta_async:
    la publicación a la que respondes y quién recibirá el aviso de tu respuesta.

    Así se sabe, como en Mastodon, a quién va dirigida, pero sin menciones: en Bluesky el
    servidor avisa solo a los autores de encima en el hilo (regla oficial, hasta 4 niveles)."""
    ctx = ctx or {}
    padre = ctx.get("padre") or {}
    lineas = []
    if padre:
        quien = padre.get("nombre") or padre.get("handle") or ""
        if padre.get("handle"):
            quien = _("{0} (@{1})").format(quien, padre["handle"])
        lineas.append(_("{0}: {1}").format(quien, (padre.get("texto") or "").replace("\n", " ").strip()))
    else:
        lineas.append(_("La publicación a la que respondes no está disponible."))
    avisados = [(_("{0} (@{1})").format(a.get("nombre") or a["handle"], a["handle"])
                 if a.get("handle") else a.get("nombre") or "")
                for a in (ctx.get("avisados") or [])]
    avisados = [a for a in avisados if a]
    if avisados:
        if len(avisados) == 1:
            lineas.append(_("Recibirá aviso de tu respuesta: {0}. No hace falta "
                            "mencionarlo.").format(avisados[0]))
        else:
            lineas.append(_("Recibirán aviso de tu respuesta: {0}. No hace falta "
                            "mencionarlos.").format(_lista_legible(avisados)))
    elif padre:
        lineas.append(_("Es una publicación tuya: solo recibirá aviso quien menciones."))
    return "\n".join(lineas)


def texto_respuesta_a(handle, nombre="", mi_handle="") -> str:
    """Valor del campo {reply_to}: "En respuesta a @x", "En respuesta a ti" si la publicación
    original es tuya (como el "Replied to you" de la app oficial), o "" si no se sabe a quién."""
    handle = (handle or "").strip()
    if handle and mi_handle and handle.lower() == str(mi_handle).strip().lstrip("@").lower():
        return _("En respuesta a ti")
    if handle:
        return _("En respuesta a @{0}").format(handle)
    if (nombre or "").strip():
        return _("En respuesta a {0}").format(nombre.strip())
    return ""


def aplicar_repost_y_respuesta(valores, *, red, autor, handle, repost_handle, repost_name,
                               reply_handle, reply_name, formato_repost, prefijo_respuesta,
                               plantilla, con_usuario, mi_handle=""):
    """Completa `valores` (los campos de la plantilla de una publicación) con el repost y la
    respuesta según las preferencias. Modifica y devuelve el mismo dict.

    - Formato "original" (por defecto): el de siempre, "[Reposteado por @X] " delante del texto
      (W Social: "[Republicado por @X] ").
    - Formato "repostea": el autor de la fila pasa a ser quien reposteó y el texto empieza por
      "Reposteó el mensaje de Y: ", como se lee en Mastodon un impulso.
    - {reply_to} siempre lleva "En respuesta a @x" cuando se sabe; si la plantilla no tiene ese
      campo y el usuario lo pidió, se antepone al texto.
    """
    respuesta = texto_respuesta_a(reply_handle, reply_name, mi_handle)
    valores["reply_to"] = respuesta
    cuerpo = valores.get("content", "") or ""
    if respuesta and prefijo_respuesta and "{reply_to}" not in (plantilla or ""):
        cuerpo = _("{0}: ").format(respuesta) + cuerpo

    if repost_handle or repost_name:
        es_wsocial = red == "wsocial"
        if formato_repost == FORMATO_REPOST_QUIEN:
            original = _nombre_visible(autor, handle, con_usuario) or _("otra cuenta")
            verbo = (_("Republicó el mensaje de {0}: ") if es_wsocial
                     else _("Reposteó el mensaje de {0}: "))
            cuerpo = verbo.format(original) + cuerpo
            valores["author"] = _nombre_visible(repost_name, repost_handle, con_usuario)
            if repost_handle:
                valores["username"] = f"@{repost_handle}"
        else:
            etiqueta = (_("[Republicado por @{0}] ") if es_wsocial
                        else _("[Reposteado por @{0}] "))
            cuerpo = etiqueta.format(repost_handle or repost_name) + cuerpo
    valores["content"] = cuerpo
    return valores


# ---------------------------------------------------------------------------------------------
# PUBLICACIONES CITADAS (app.bsky.embed.record y app.bsky.embed.recordWithMedia)
# ---------------------------------------------------------------------------------------------
# Antes solo se guardaba la URI de la publicación citada y la lista decía, como mucho, «Cita»,
# sin decir de quién ni qué. Ahora se guarda lo necesario para leerla (claves cortas):
#   u: URI; h: usuario (handle); n: nombre visible; tx: texto; m: número de adjuntos;
#   k: tipo si no es una publicación ("feed", "lista", "pack", "labeler");
#   e: estado si no se puede ver ("nf" no disponible, "bl" bloqueada, "dt" retirada por su autor).

def _tipo_at(obj) -> str:
    return str(_g(obj, "py_type", "$type", default="") or "").lower()


def datos_cita(embed) -> dict:
    """Datos de LECTURA de la publicación citada en el embed hidratado de un post ({} si no cita)."""
    tipo = _tipo_at(embed)
    if "recordwithmedia" in tipo:
        vr = _g(_g(embed, "record"), "record")
    elif "embed.record" in tipo:
        vr = _g(embed, "record")
    else:
        return {}
    if vr is None:
        return {}
    tv = _tipo_at(vr)
    uri = str(_g(vr, "uri", default="") or "")
    if "viewnotfound" in tv:
        return {"u": uri, "e": "nf"}
    if "viewblocked" in tv:
        return {"u": uri, "e": "bl"}
    if "viewdetached" in tv:
        return {"u": uri, "e": "dt"}
    if "generatorview" in tv:
        return {"u": uri, "k": "feed", "n": str(_g(vr, "display_name", "displayName", default="") or "")}
    if "listview" in tv:
        return {"u": uri, "k": "lista", "n": str(_g(vr, "name", default="") or "")}
    if "starterpack" in tv:
        return {"u": uri, "k": "pack", "n": str(_g(_g(vr, "record"), "name", default="") or "")}
    if "labeler" in tv:
        creador = _g(vr, "creator")
        return {"u": uri, "k": "labeler",
                "n": str(_g(creador, "display_name", "displayName", default="") or _g(creador, "handle", default="") or "")}
    valor = _g(vr, "value")
    if valor is None:
        return {}
    autor = _g(vr, "author")
    q = {"u": uri, "h": str(_g(autor, "handle", default="") or ""),
         "n": str(_g(autor, "display_name", "displayName", default="") or ""),
         "tx": str(_g(valor, "text", default="") or "")}
    adjuntos = 0
    for emb in (_g(vr, "embeds", default=None) or []):
        te = _tipo_at(emb)
        if "recordwithmedia" in te:
            emb = _g(emb, "media")
            te = _tipo_at(emb)
        if "images" in te:
            adjuntos += len(_g(emb, "images", default=None) or [])
        elif "gallery" in te:
            adjuntos += len(_g(emb, "items", default=None) or [])
        elif "video" in te:
            adjuntos += 1
    if adjuntos:
        q["m"] = adjuntos
    return q


def texto_cita(q, con_usuario: bool = True) -> str:
    """«Cita de Ana (@ana.bsky.social): texto» (o el aviso que toque), o "" si no hay cita."""
    if not q or not isinstance(q, dict):
        return ""
    estado = q.get("e")
    if estado == "nf":
        return _("Cita de una publicación eliminada o no disponible")
    if estado == "bl":
        return _("Cita de una publicación bloqueada")
    if estado == "dt":
        return _("Cita retirada por su autor")
    nombre = " ".join(str(q.get("n") or "").split())
    clase = q.get("k")
    if clase == "feed":
        return _("Cita el feed {0}").format(nombre).strip()
    if clase == "lista":
        return _("Cita la lista {0}").format(nombre).strip()
    if clase == "pack":
        return _("Cita el paquete de inicio {0}").format(nombre).strip()
    if clase == "labeler":
        return _("Cita el servicio de moderación {0}").format(nombre).strip()
    handle = str(q.get("h") or "")
    autor = nombre or (("@" + handle) if handle else "")
    if nombre and handle and con_usuario:
        autor = f"{nombre} (@{handle})"
    if not autor:
        return _("Cita") if q.get("u") else ""
    texto = " ".join(str(q.get("tx") or "").split())
    salida = _("Cita de {0}: {1}").format(autor, texto) if texto else _("Cita de {0}").format(autor)
    n = int(q.get("m") or 0)
    if n:
        salida += " " + (_("(con 1 adjunto)") if n == 1 else _("(con {0} adjuntos)").format(n))
    return salida


def incorporar_cita(valores: dict, cita: str, plantilla: str) -> dict:
    """Pone la cita en el campo {quote} y, si la plantilla no lo usa, la añade al final del texto
    para que se lea igualmente (las plantillas personalizadas antiguas no conocen {quote})."""
    valores["quote"] = cita or ""
    if cita and "{quote}" not in (plantilla or ""):
        cuerpo = (valores.get("content") or "").rstrip()
        sep = "" if not cuerpo else (" " if cuerpo[-1] in ".!?…:" else ". ")
        valores["content"] = cuerpo + sep + cita
    return valores


def leer_cita_guardada(tabla: str, db_id: str) -> dict:
    """Cita legible ya guardada de una publicación: quote_json (W Social) o mod_json["qv"]
    (Bluesky). Consulta por clave primaria: barata incluso al pintar la lista."""
    try:
        from app.core.database import db
        if tabla == "wsocial_posts":
            fila = db.query_one("SELECT COALESCE(quote_json,'') FROM wsocial_posts WHERE id = ?", (db_id,))
            return json.loads(fila[0]) if fila and fila[0] else {}
        if tabla == "bluesky_posts":
            fila = db.query_one("SELECT COALESCE(mod_json,'') FROM bluesky_posts WHERE id = ?", (db_id,))
            d = json.loads(fila[0]) if fila and fila[0] else {}
            return d.get("qv") or {} if isinstance(d, dict) else {}
    except Exception:
        pass
    return {}
