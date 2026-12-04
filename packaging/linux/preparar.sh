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
# tgcrypto (acelera el cifrado de Telegram) no trae versión precompilada para Linux: hay que
# compilarlo, y eso necesita gcc y las cabeceras de Python. Es OPCIONAL (Telegram funciona sin él,
# algo más lento), así que se instala aparte y su fallo no impide terminar.
OPCIONALES="tgcrypto"
BASICOS="$(mktemp)"
grep -viE "^[[:space:]]*(tgcrypto)([^a-z0-9_-]|$)" "$REQ" > "$BASICOS"
{
    echo "=== $(date) ==="
    "$VENV/bin/python" -m pip install --upgrade pip \
        && "$VENV/bin/python" -m pip install --no-warn-script-location -r "$BASICOS"
} >> "$REGISTRO" 2>&1
estado=$?
rm -f "$BASICOS"
if [ "$estado" = "0" ]; then
    for opcional in $OPCIONALES; do
        linea="$(grep -iE "^[[:space:]]*$opcional" "$REQ" | head -1)"
        [ -n "$linea" ] || continue
        if ! "$VENV/bin/python" -m pip install --no-warn-script-location "$linea" >> "$REGISTRO" 2>&1; then
            echo "SocialRSS: aviso: no se pudo compilar $opcional (opcional; hace falta gcc y python3-dev"
            echo "  o python3-devel). La aplicación funciona igual."
        fi
    done
    # Precompila el programa (la carpeta es de solo lectura para quien lo usa).
    "$VENV/bin/python" -m compileall -q -j0 "$APP/app" "$APP/main.py" >/dev/null 2>&1 || true
    echo "$huella" > "$LISTO"
    chmod -R u=rwX,go=rX "$VENV"
    echo "SocialRSS: listo. Arráncala desde el menú de aplicaciones o con la orden: socialrss"
    exit 0
fi
rm -f "$LISTO"
echo "SocialRSS: no se pudieron instalar las bibliotecas de Python. Los detalles están en $REGISTRO."
echo "Comprueba la conexión a Internet y vuelve a intentarlo con: sudo $APP/preparar.sh"
# No se hace fallar la instalación del paquete: el lanzador explica cómo terminarla.
exit 0
