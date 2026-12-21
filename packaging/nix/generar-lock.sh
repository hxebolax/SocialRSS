#!/usr/bin/env bash
# Regenera packaging/nix/pyproject.toml y packaging/nix/uv.lock a partir de requirements-linux.txt.
#
# uv2nix (que construye el entorno de Python del paquete de Nix) necesita un proyecto con uv.lock.
# La lista de dependencias sigue siendo requirements-linux.txt: aquí solo se copia. Ejecútalo cada
# vez que cambie ese archivo (o al subir la versión de Python de packaging/nix/package.nix):
#
#   packaging/nix/generar-lock.sh      (si no hay uv, lo trae con «nix shell nixpkgs#uv»)
set -euo pipefail

AQUI="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
RAIZ="$(cd "$AQUI/../.." && pwd)"
REQ="$RAIZ/requirements-linux.txt"
PYTHON_MIN="3.12"
PYTHON_MAX="3.15"

if ! command -v uv >/dev/null 2>&1; then
    exec nix shell nixpkgs#uv nixpkgs#python313 -c "$0" "$@"
fi

{
    echo '# Generado por packaging/nix/generar-lock.sh a partir de requirements-linux.txt. No editar a mano.'
    echo '[project]'
    echo 'name = "socialrss"'
    echo 'version = "0"'
    echo "requires-python = \">=$PYTHON_MIN,<$PYTHON_MAX\""
    echo 'dependencies = ['
    # Quita comentarios y líneas vacías; conserva los marcadores de entorno (; python_version ...).
    sed -e 's/[[:space:]]*#.*$//' -e '/^[[:space:]]*$/d' "$REQ" \
        | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/^/    "/' -e 's/$/",/'
    echo ']'
} > "$AQUI/pyproject.toml"

cd "$AQUI"
# Usa el Python del sistema (el de Nix en NixOS): uv no debe descargar el suyo.
UV_PYTHON_DOWNLOADS=never uv lock
echo "Hecho: $AQUI/pyproject.toml y $AQUI/uv.lock"
