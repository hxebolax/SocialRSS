# Entorno para desarrollar SocialRSS: ejecutar desde el código con `python main.py`.
#
#   nix develop                          (con flakes)
#   nix-shell packaging/nix/shell.nix    (sin flakes)
#
# Si no tienes <nixpkgs> en NIX_PATH, nix-shell avisa de que no la encuentra al buscar su propio bash
# y usa el del entorno: no afecta a nada. (Se evita con -I nixpkgs=<ruta>.)
#
# Trae el mismo Python y las mismas bibliotecas que el paquete (GTK 4, GStreamer, PyGObject...).
{
  system ? builtins.currentSystem,
  flake ? import ./compat.nix,
  pkgs ? flake.inputs.nixpkgs.legacyPackages.${system},
  socialrss ? flake.packages.${system}.default,
}:
pkgs.mkShell {
  inputsFrom = [ socialrss ];
  packages = [
    socialrss.entorno
    pkgs.ffmpeg
    pkgs.libsecret
    pkgs.speechd
  ];
  shellHook = ''
    export PYTHONPATH="${socialrss.rutaPython}''${PYTHONPATH:+:$PYTHONPATH}"
    export SOCIALRSS_UI=gtk
    export GTK_A11Y=atspi
    export SOCIALRSS_DATA_DIR="''${SOCIALRSS_DATA_DIR:-$PWD/data}"
  '';
}
