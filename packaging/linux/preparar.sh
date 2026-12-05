#!/usr/bin/env bash
# Prepara (o pone al día) las bibliotecas de Python de SocialRSS instalada como paquete .deb o .rpm.
#
# Lo ejecuta el propio paquete al instalarse o actualizarse; también se puede lanzar a mano con
#   sudo /opt/socialrss/preparar.sh
# si al instalar no había conexión. Crea un entorno de Python en /opt/socialrss/venv que ve las
# bibliotecas del sistema (PyGObject, GTK, GStreamer y, si está, python-olm) y descarga con pip las
# que las distribuciones no traen (Mastodon.py, atproto, kurigram...). Así el mismo paquete vale
# para cualquier versión de Python de la distribución.
set -u
APP=/opt/socialrss
VENV="$APP/venv"
REQ="$APP/requirements-linux.txt"
LISTO="$VENV/.socialrss-listo"
PY=/usr/bin/python3

if [ "$(id -u)" != "0" ]; then
    echo "Ejecútalo como administrador: sudo $0"
    exit 1
fi
if [ ! -x "$PY" ]; then
    echo "SocialRSS: no se encontró python3."
    exit 1
fi

# Huella de lo que hay instalado: Python del sistema + lista de requisitos. Si no cambia, no hay
# nada que hacer (una reinstalación del mismo paquete es instantánea).
huella="$("$PY" -c 'import sys; print(sys.version)') $(sha256sum "$REQ" | cut -d' ' -f1)"
if [ -f "$LISTO" ] && [ "$(cat "$LISTO")" = "$huella" ] && [ -x "$VENV/bin/python" ]; then
    exit 0
fi

# Si cambió la versión de Python del sistema (actualización de la distribución), el entorno viejo
# no sirve: se rehace entero.
if [ -x "$VENV/bin/python" ] && ! "$VENV/bin/python" -c 'import gi' >/dev/null 2>&1; then
    rm -rf "$VENV"
fi
if [ ! -x "$VENV/bin/python" ]; then
    echo "SocialRSS: creando el entorno de Python en $VENV ..."
    "$PY" -m venv --system-site-packages "$VENV" || {
        echo "SocialRSS: no se pudo crear el entorno de Python (¿falta python3-venv?)."
        exit 1
    }
fi

echo "SocialRSS: descargando las bibliotecas de Python (puede tardar unos minutos)..."
REGISTRO=/var/log/socialrss-preparar.log
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
# Hay bibliotecas sin versión precompilada para Linux (o para el Python de la distribución, p. ej.
# el 3.15 de Fedora) que pip tiene que compilar, y eso necesita gcc y las cabeceras de Python:
#   tgcrypto        acelera el cifrado de Telegram (sin él, Telegram va algo más lento);
#   browser-cookie3 importar las cookies del navegador (X y medios de pago del RSS);
#   slixmpp-omemo   cifrado OMEMO de XMPP (necesita además libxeddsa, que casi nunca está).
# Son OPCIONALES: se instalan aparte y su fallo no impide terminar. La aplicación funciona sin ellas.
OPCIONALES="tgcrypto browser-cookie3 slixmpp-omemo"
BASICOS="$(mktemp)"
grep -viE "^[[:space:]]*(tgcrypto|browser-cookie3|slixmpp-omemo)([^a-z0-9_-]|$)" "$REQ" > "$BASICOS"
{
    echo "=== $(date) ==="
    "$VENV/bin/python" --version
    "$VENV/bin/python" -m pip install --upgrade pip
    "$VENV/bin/python" -m pip install --no-warn-script-location -r "$BASICOS"
} >> "$REGISTRO" 2>&1
estado=$?
FALLIDAS=""
if [ "$estado" != "0" ]; then
    # Si pip no puede con la lista entera, una sola biblioteca rota lo deja TODO sin instalar.
    # Se instalan entonces una a una: lo que falle se anota y lo demás queda instalado.
    echo "SocialRSS: la instalación de golpe falló; se instalan las bibliotecas una a una..."
    while IFS= read -r linea; do
        linea="${linea%%#*}"
        linea="$(echo "$linea" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
        [ -n "$linea" ] || continue
        if ! "$VENV/bin/python" -m pip install --no-warn-script-location "$linea" >> "$REGISTRO" 2>&1; then
            FALLIDAS="$FALLIDAS
  $linea"
        fi
    done < "$BASICOS"
fi
rm -f "$BASICOS"
for opcional in $OPCIONALES; do
    linea="$(grep -iE "^[[:space:]]*$opcional([^a-z0-9_-]|$)" "$REQ" | head -1)"
    [ -n "$linea" ] || continue
    if ! "$VENV/bin/python" -m pip install --no-warn-script-location "$linea" >> "$REGISTRO" 2>&1; then
        echo "SocialRSS: aviso: no se pudo instalar $opcional (opcional; para compilarlo hacen falta gcc y"
        echo "  python3-dev o python3-devel). La aplicación funciona igual."
    fi
done
# Comprueba que lo imprescindible para arrancar está: sin esto la aplicación no abre.
if "$VENV/bin/python" -c "import gi, requests, mastodon, feedparser, bs4, cryptography" >> "$REGISTRO" 2>&1; then
    # Precompila el programa (la carpeta es de solo lectura para quien lo usa).
    "$VENV/bin/python" -m compileall -q -j0 "$APP/app" "$APP/main.py" >/dev/null 2>&1 || true
    if [ -n "$FALLIDAS" ]; then
        # Huella distinta: la próxima vez que se ejecute este script volverá a intentarlo.
        echo "$huella incompleto" > "$LISTO"
        echo "SocialRSS: aviso: no se pudieron instalar estas bibliotecas (detalles en $REGISTRO):$FALLIDAS"
        echo "  La aplicación arranca, pero lo que dependa de ellas no funcionará. Reinténtalo con:"
        echo "  sudo $APP/preparar.sh"
    else
        echo "$huella" > "$LISTO"
    fi
    chmod -R u=rwX,go=rX "$VENV"
    echo "SocialRSS: listo. Arráncala desde el menú de aplicaciones o con la orden: socialrss"
    exit 0
fi
rm -f "$LISTO"
echo "SocialRSS: no se pudieron instalar las bibliotecas de Python. Los detalles están en $REGISTRO."
echo "Comprueba la conexión a Internet y vuelve a intentarlo con: sudo $APP/preparar.sh"
# No se hace fallar la instalación del paquete: el lanzador explica cómo terminarla.
exit 0
