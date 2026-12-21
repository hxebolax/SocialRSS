# Uso de SocialRSS con Nix SIN flakes. Evalúa el mismo flake.nix del repositorio con flake-compat,
# así que usa las mismas versiones fijadas en flake.lock (no necesita <nixpkgs>).
#
#   nix-build packaging/nix            construye el paquete (queda en ./result)
#   nix-env -if packaging/nix          lo instala en tu perfil
#   nix-shell packaging/nix/shell.nix  entorno de desarrollo
#
# Dentro de un configuration.nix sin flakes, lo mejor es importar packaging/nix/module.nix y poner
#   programs.socialrss.enable = true;
# o, a mano: environment.systemPackages = [ (import /ruta/a/SocialRSS/packaging/nix { inherit pkgs; }) ];
{
  pkgs ? null,
  system ? if pkgs != null then pkgs.stdenv.hostPlatform.system else builtins.currentSystem,
}:
(import ./compat.nix).packages.${system}.default
