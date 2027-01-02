{
  description = "SocialRSS Accessible Suite: redes sociales, chats y noticias en una sola ventana accesible (GTK 4 + Orca)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

    # Construyen el entorno de Python a partir de packaging/nix/uv.lock.
    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.uv2nix.follows = "uv2nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Solo para packaging/nix/default.nix (uso sin flakes).
    flake-compat = {
      url = "github:edolstra/flake-compat";
      flake = false;
    };
  };

  outputs =
    { self, nixpkgs, pyproject-nix, uv2nix, pyproject-build-systems, ... }:
    let
      # La interfaz GTK 4 solo existe en Linux.
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;

      paquete = pkgs: pkgs.callPackage ./packaging/nix/package.nix {
        inherit pyproject-nix uv2nix pyproject-build-systems;
      };
    in
    {
      packages = forAllSystems (system: rec {
        socialrss = paquete nixpkgs.legacyPackages.${system};
        default = socialrss;
      });

      apps = forAllSystems (system: rec {
        socialrss = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/socialrss";
          meta.description = "SocialRSS Accessible Suite";
        };
        default = socialrss;
      });

      # nix develop: Python con todas las dependencias, GTK 4 y GStreamer, para ejecutar desde el código
      # (python main.py) sin instalar nada.
      devShells = forAllSystems (system: {
        default = import ./packaging/nix/shell.nix {
          inherit system;
          flake = self;
        };
      });

      overlays.default = final: _prev: {
        socialrss = paquete final;
      };

      # programs.socialrss.enable = true;
      nixosModules.default =
        { lib, pkgs, ... }:
        {
          imports = [ ./packaging/nix/module.nix ];
          programs.socialrss.package = lib.mkDefault self.packages.${pkgs.stdenv.hostPlatform.system}.default;
        };

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt-tree);
    };
}
