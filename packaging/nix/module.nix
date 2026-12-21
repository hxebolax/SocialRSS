# Módulo de NixOS de SocialRSS Accessible Suite.
#
#   programs.socialrss.enable = true;
#
# Solo añade el paquete al sistema. No activa ni configura Orca, AT-SPI ni speech-dispatcher: la
# aplicación usa los que ya tengas en tu sesión.
#
# Con flakes: imports = [ socialrss.nixosModules.default ];
# Sin flakes: imports = [ /ruta/a/SocialRSS/packaging/nix/module.nix ];
{ config, lib, pkgs, ... }:
let
  cfg = config.programs.socialrss;
in
{
  options.programs.socialrss = {
    enable = lib.mkEnableOption "SocialRSS Accessible Suite, redes sociales, chats y noticias en una ventana accesible";

    package = lib.mkOption {
      type = lib.types.package;
      # Con flakes, flake.nix lo sustituye (mkDefault) por el paquete del propio flake.
      defaultText = lib.literalMD "el paquete de `packaging/nix/default.nix`";
      default = import ./default.nix { inherit pkgs; };
      description = "Paquete de SocialRSS que se instala.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ cfg.package ];
  };
}
