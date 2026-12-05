# -*- coding: utf-8 -*-
"""
Genera los paquetes INSTALABLES de Linux de una versión:

- build/socialrss_<versión>_all.deb      Debian, Ubuntu, Linux Mint... (sudo apt install ./archivo.deb)
- build/socialrss-<versión>-1.noarch.rpm Fedora...                     (sudo dnf install ./archivo.rpm)

Los dos instalan lo mismo: el programa en /opt/socialrss, la orden «socialrss» y su entrada en el
menú de aplicaciones. Las dependencias del SISTEMA (GTK 4, PyGObject, GStreamer, AT-SPI...) las trae el
gestor de paquetes; las bibliotecas de Python que las distribuciones no tienen (Mastodon.py, atproto,
kurigram...) las descarga el propio paquete al instalarse (packaging/linux/preparar.sh) en
/opt/socialrss/venv. Por eso el paquete es «noarch/all»: vale para cualquier versión de Python 3.12+.

El .deb se construye aquí mismo, en Python puro (un .deb es un archivo «ar» con dos tar dentro), así
que sale también al compilar en Windows. El .rpm necesita rpmbuild: en Windows se usa el WSL (Debian
con el paquete «rpm»); si no está, se avisa y se sigue sin él.

Lo llama comprimir_build.py; también se puede lanzar solo: python tools/paquetes_linux.py
"""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from empaquetar_linux import archivos_del_paquete, version  # noqa: E402

PREFIJO = "opt/socialrss"
MANTENEDOR = "hxebolax <https://github.com/hxebolax/SocialRSS>"
WEB = "https://github.com/hxebolax/SocialRSS"
RESUMEN = "Redes sociales, chats y noticias en una sola ventana accesible"
DESCRIPCION = ("Cliente accesible con lector de pantalla (Orca) de Mastodon, Bluesky, W Social, X, "
               "Telegram, Matrix, XMPP, IRC, Reddit, PeerTube y lector RSS, con interfaz GTK 4.")

# Dependencias del sistema. Las «recomendadas» se instalan por defecto en Debian/Ubuntu y Fedora,
# pero el paquete funciona sin ellas (menos formatos de audio, sin voz propia, sin llavero...).
DEB_DEPENDE = ["python3 (>= 3.12)", "python3-venv", "python3-gi", "gir1.2-gtk-4.0",
               "gir1.2-gstreamer-1.0", "gstreamer1.0-plugins-base", "gstreamer1.0-plugins-good",
               "at-spi2-core"]
# gcc y las cabeceras de Python: para compilar tgcrypto (acelera Telegram), que no trae versión
# precompilada para Linux. Recomendados, no obligatorios: sin ellos Telegram va algo más lento.
DEB_RECOMIENDA = ["gcc", "python3-dev", "gstreamer1.0-plugins-bad", "gstreamer1.0-plugins-ugly", "gstreamer1.0-libav",
                  "gstreamer1.0-pulseaudio", "speech-dispatcher", "libsecret-tools", "ffmpeg",
                  "python3-olm", "orca"]
RPM_REQUIERE = ["python3 >= 3.12", "python3-gobject", "gtk4", "gstreamer1-plugins-base",
                "gstreamer1-plugins-good", "at-spi2-core"]
RPM_RECOMIENDA = ["gcc", "python3-devel", "gstreamer1-plugins-bad-free", "gstreamer1-plugins-ugly-free", "speech-dispatcher",
                  "libsecret", "python3-olm", "orca", "ffmpeg-free"]

# Del árbol del proyecto, qué va a /opt/socialrss (instalar.sh y scripts/ son de la instalación
# manual: aquí sobran).
_VA_AL_PROGRAMA = ("app/", "data/docs/", "data/locales/", "data/plugins/", "data/sounds/")
_ARCHIVOS_PROGRAMA = ("main.py", "requirements-linux.txt")
_DOCS = ("README.md", "MANUAL.md", "TECLAS.md")


def _escritorio() -> bytes:
    with open(os.path.join(RAIZ, "socialrss.desktop"), encoding="utf-8") as f:
        lineas = f.read().splitlines()
    salida = []
    for linea in lineas:
        if linea.startswith("Exec="):
            linea = "Exec=/usr/bin/socialrss"
        elif linea.startswith("Icon="):
            linea = "Icon=internet-news-reader"
        salida.append(linea)
    return ("\n".join(salida) + "\n").encode("utf-8")


def _leer(rel) -> bytes:
    with open(os.path.join(RAIZ, rel), "rb") as f:
        return f.read()


def contenido(tipo: str) -> list:
    """Lista de (ruta absoluta en el sistema sin «/» inicial, bytes, modo) del paquete `tipo`
    ("deb" o "rpm")."""
    elementos = []
    for rel in archivos_del_paquete():
        if rel in _ARCHIVOS_PROGRAMA or rel.startswith(_VA_AL_PROGRAMA):
            elementos.append((f"{PREFIJO}/{rel}", _leer(rel), 0o644))
    elementos.append((f"{PREFIJO}/preparar.sh", _leer("packaging/linux/preparar.sh"), 0o755))
    elementos.append((f"{PREFIJO}/paquete", (tipo + "\n").encode(), 0o644))
    elementos.append(("usr/bin/socialrss", _leer("packaging/linux/socialrss.sh"), 0o755))
    elementos.append(("usr/share/applications/socialrss.desktop", _escritorio(), 0o644))
    for doc in _DOCS:
        elementos.append((f"usr/share/doc/socialrss/{doc}", _leer(doc), 0o644))
    elementos.append(("usr/share/doc/socialrss/copyright", _leer("LICENSE"), 0o644))
    return elementos


def _tar(elementos, comprimir="xz", con_punto=True) -> bytes:
    """tar (en memoria) con carpetas, propietario root y fechas fijas de la compilación."""
    ahora = int(time.time())
    buf = io.BytesIO()
    pre = "./" if con_punto else ""
    with tarfile.open(fileobj=buf, mode=f"w:{comprimir}", format=tarfile.GNU_FORMAT) as tf:
        carpetas = sorted({"/".join(r.split("/")[:i]) for r, _d, _m in elementos
                           for i in range(1, r.count("/") + 1)})
        if con_punto:
            ti = tarfile.TarInfo("./")
            ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, ahora
            tf.addfile(ti)
        for c in carpetas:
            ti = tarfile.TarInfo(pre + c + "/")
            ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, ahora
            tf.addfile(ti)
        for ruta, datos, modo in elementos:
            ti = tarfile.TarInfo(pre + ruta)
            ti.size, ti.mode, ti.mtime = len(datos), modo, ahora
            tf.addfile(ti, io.BytesIO(datos))
    return buf.getvalue()


_POSTINST = """#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    /opt/socialrss/preparar.sh || true
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
fi
exit 0
"""
_POSTRM = """#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    # El entorno de Python y los .pyc los creó el paquete al instalarse: se van con él.
    rm -rf /opt/socialrss/venv
    find /opt/socialrss -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
    # Las carpetas que solo tenían cachés quedan vacías: fuera también.
    find /opt/socialrss -depth -type d -empty -delete 2>/dev/null || true
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
fi
exit 0
"""


def _ar(miembros) -> bytes:
    """Archivo «ar» (formato común de Unix) con los miembros (nombre, bytes) dados."""
    salida = io.BytesIO()
    salida.write(b"!<arch>\n")
    ahora = int(time.time())
    for nombre, datos in miembros:
        cab = (f"{nombre + '/':<16}{ahora:<12}{0:<6}{0:<6}{'100644':<8}{len(datos):<10}`\n")
        salida.write(cab.encode("ascii"))
        salida.write(datos)
        if len(datos) % 2:
            salida.write(b"\n")
    return salida.getvalue()


def construir_deb(destino_dir: str) -> str:
    ver = version()
    elementos = contenido("deb")
    tam_kb = sum(len(d) for _r, d, _m in elementos) // 1024 + 1
    control = "\n".join([
        "Package: socialrss",
        f"Version: {ver}",
        "Architecture: all",
        f"Maintainer: {MANTENEDOR}",
        f"Installed-Size: {tam_kb}",
        "Depends: " + ", ".join(DEB_DEPENDE),
        "Recommends: " + ", ".join(DEB_RECOMIENDA),
        "Section: net",
        "Priority: optional",
        f"Homepage: {WEB}",
        f"Description: {RESUMEN}",
        " " + DESCRIPCION,
        " .",
        " Al instalarse descarga con pip las bibliotecas de Python que la distribución no trae.",
    ]) + "\n"
    md5 = "".join(f"{hashlib.md5(d).hexdigest()}  {r}\n" for r, d, _m in elementos)
    ctrl = [("control", control.encode("utf-8"), 0o644), ("md5sums", md5.encode("utf-8"), 0o644),
            ("postinst", _POSTINST.encode(), 0o755), ("postrm", _POSTRM.encode(), 0o755)]
    deb = _ar([("debian-binary", b"2.0\n"),
               ("control.tar.xz", _tar(ctrl)),
               ("data.tar.xz", _tar(elementos))])
    os.makedirs(destino_dir, exist_ok=True)
    ruta = os.path.join(destino_dir, f"socialrss_{ver}_all.deb")
    with open(ruta, "wb") as f:
        f.write(deb)
    return ruta


def _spec(ver: str, release: int = 1) -> str:
    requiere = "\n".join(f"Requires: {r}" for r in RPM_REQUIERE)
    recomienda = "\n".join(f"Recommends: {r}" for r in RPM_RECOMIENDA)
    return f"""Name: socialrss
Version: {ver}
Release: {release}
Summary: {RESUMEN}
License: GPL-3.0-or-later
URL: {WEB}
BuildArch: noarch
Source0: contenido.tar
{requiere}
{recomienda}
AutoReqProv: no
%global __os_install_post %{{nil}}
%global __brp_mangle_shebangs %{{nil}}
%global debug_package %{{nil}}
%global _build_id_links none

%description
{DESCRIPCION}
Al instalarse descarga con pip las bibliotecas de Python que la distribución no trae.

%prep

%build

%install
mkdir -p %{{buildroot}}
tar -xf %{{SOURCE0}} -C %{{buildroot}}

%post
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || :

# En %posttrans (al FINAL de la transacción) y no en %post: dnf instala los paquetes recomendados
# (gcc, python3-devel) en la misma transacción y en %post aún podían faltar, con lo que tgcrypto y
# compañía no se compilaban.
%posttrans
/opt/socialrss/preparar.sh || :

%postun
if [ "$1" = "0" ]; then
    rm -rf /opt/socialrss/venv
    find /opt/socialrss -name __pycache__ -type d -prune -exec rm -rf {{}} + 2>/dev/null || :
    find /opt/socialrss -depth -type d -empty -delete 2>/dev/null || :
fi

%files
# Permisos EXPLÍCITOS: rpm toma los del disco al construir, y en Windows (carpeta compartida con WSL)
# todo aparece como 777. Así el paquete queda siempre con 644 / 755, propiedad de root.
%defattr(0644,root,root,0755)
%dir /opt/socialrss
/opt/socialrss/app
/opt/socialrss/data
/opt/socialrss/main.py
/opt/socialrss/paquete
/opt/socialrss/requirements-linux.txt
%attr(0755,root,root) /opt/socialrss/preparar.sh
%attr(0755,root,root) /usr/bin/socialrss
/usr/share/applications/socialrss.desktop
%doc /usr/share/doc/socialrss
"""


def _wsl_ruta(ruta_windows: str) -> str:
    unidad, resto = os.path.splitdrive(os.path.abspath(ruta_windows))
    return f"/mnt/{unidad[0].lower()}{resto.replace(os.sep, '/')}"


def construir_rpm(destino_dir: str, distro_wsl: str = "Debian", release: int = 1) -> str:
    """Construye el .rpm con rpmbuild (directamente en Linux, o por WSL en Windows). Devuelve la ruta
    o lanza RuntimeError si no se puede. release > 1 sirve para rehacer el paquete de una misma
    versión (corrección del empaquetado): dnf lo trata como actualización."""
    ver = version()
    trabajo = os.path.join(destino_dir, "_rpmbuild")
    shutil.rmtree(trabajo, ignore_errors=True)
    for sub in ("SOURCES", "SPECS", "RPMS", "BUILD", "BUILDROOT", "SRPMS"):
        os.makedirs(os.path.join(trabajo, sub), exist_ok=True)
    with open(os.path.join(trabajo, "SOURCES", "contenido.tar"), "wb") as f:
        f.write(_tar(contenido("rpm"), comprimir="", con_punto=False))
    with open(os.path.join(trabajo, "SPECS", "socialrss.spec"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_spec(ver, release))
    if os.name == "nt":
        top = _wsl_ruta(trabajo)
        orden = ["wsl", "-d", distro_wsl, "--", "rpmbuild", "-bb", "--quiet",
                 "--define", f"_topdir {top}", f"{top}/SPECS/socialrss.spec"]
    else:
        orden = ["rpmbuild", "-bb", "--quiet", "--define", f"_topdir {trabajo}",
                 os.path.join(trabajo, "SPECS", "socialrss.spec")]
    res = subprocess.run(orden, capture_output=True)
    origen = os.path.join(trabajo, "RPMS", "noarch", f"socialrss-{ver}-{release}.noarch.rpm")
    if res.returncode != 0 or not os.path.isfile(origen):
        error = (res.stderr or b"").decode("utf-8", "replace")[-800:]
        raise RuntimeError(f"rpmbuild no pudo generar el paquete: {error}")
    ruta = os.path.join(destino_dir, os.path.basename(origen))
    shutil.move(origen, ruta)
    shutil.rmtree(trabajo, ignore_errors=True)
    return ruta


def construir_todos(destino_dir: str = None) -> list:
    """Genera el .deb y, si se puede, el .rpm. Devuelve las rutas generadas."""
    destino_dir = destino_dir or os.path.join(RAIZ, "build")
    rutas = [construir_deb(destino_dir)]
    try:
        rutas.append(construir_rpm(destino_dir))
    except Exception as e:
        print(f"Aviso: no se generó el paquete .rpm ({e}). Hace falta rpmbuild (en Windows, en el WSL "
              "Debian: sudo apt install rpm).")
    return rutas


if __name__ == "__main__":
    for r in construir_todos():
        print(f"Generado: {r} ({os.path.getsize(r) / (1024 * 1024):.1f} MB)")
