# SocialRSS Accessible Suite para Nix (interfaz GTK 4, accesible con Orca).
#
# El entorno de Python sale de packaging/nix/uv.lock (uv2nix), que se genera con generar-lock.sh a
# partir de requirements-linux.txt: las versiones son las mismas que prueba el proyecto. PyGObject y
# GTK 4 vienen de nixpkgs.
#
# Se usa a través de flake.nix (nix build / nix run) o de packaging/nix/default.nix (sin flakes).
{
  lib,
  stdenv,
  callPackage,
  python313,
  makeWrapper,
  wrapGAppsHook4,
  gobject-introspection,
  gtk4,
  glib,
  gdk-pixbuf,
  librsvg,
  at-spi2-core,
  gst_all_1,
  libsecret,
  speechd,
  ffmpeg,
  pyproject-nix,
  uv2nix,
  pyproject-build-systems,
  # Cifrado de extremo a extremo de Matrix. python-olm está marcado como inseguro en nixpkgs:
  # activarlo exige permitirlo (nixpkgs.config.permittedInsecurePackages = [ "python3.13-python-olm-3.2.16" ]).
  withOlm ? false,
}:
let
  python = python313;

  # La versión sale de app/core/version.py: no hay que tocar nada al publicar una versión nueva.
  version =
    let
      lineas = lib.splitString "\n" (builtins.readFile ../../app/core/version.py);
      coincidencias = builtins.filter (m: m != null) (map (builtins.match ''APP_VERSION *= *"([^"]+)".*'') lineas);
    in
    builtins.head (builtins.head coincidencias);

  workspace = uv2nix.lib.workspace.loadWorkspace { workspaceRoot = ./.; };

  overlay = workspace.mkPyprojectOverlay {
    # Wheels ya compiladas de PyPI siempre que existan (cryptography, lxml, pillow...): evita
    # compilar Rust y C. Solo se construyen desde el código fuente las que no publican wheel.
    sourcePreference = "wheel";
  };

  # Paquetes sin wheel: necesitan setuptools para construirse.
  sinWheel =
    final: prev:
    lib.genAttrs [ "atomicwrites" "pure-sasl" "pyaes" "pyjsparser" "tgcrypto" ] (
      nombre:
      prev.${nombre}.overrideAttrs (old: {
        nativeBuildInputs = old.nativeBuildInputs ++ final.resolveBuildSystem { setuptools = [ ]; };
      })
    );

  pythonSet =
    (callPackage pyproject-nix.build.packages { inherit python; }).overrideScope (
      lib.composeManyExtensions [
        pyproject-build-systems.overlays.default
        overlay
        sinWheel
      ]
    );

  entorno = pythonSet.mkVirtualEnv "socialrss-entorno" workspace.deps.default;

  # PyGObject y pycairo: de nixpkgs, con el mismo Python que el entorno.
  rutaPython = python.pkgs.makePythonPath (
    [ python.pkgs.pygobject3 python.pkgs.pycairo ] ++ lib.optional withOlm python.pkgs.python-olm
  );

  # (Sin «with»: dentro de un let, «gstreamer» se referiría a sí mismo.)
  gstreamer = [
    gst_all_1.gstreamer
    gst_all_1.gst-plugins-base
    gst_all_1.gst-plugins-good
    gst_all_1.gst-plugins-bad
    gst_all_1.gst-plugins-ugly
    gst_all_1.gst-libav
  ];
in
stdenv.mkDerivation {
  pname = "socialrss";
  inherit version;

  src = lib.fileset.toSource {
    root = ../..;
    fileset = lib.fileset.unions [
      ../../app
      ../../main.py
      ../../data/docs
      ../../data/locales
      ../../data/plugins
      ../../data/sounds
      ../../socialrss.desktop
      ../../LICENSE
      ../../README.md
      ../../MANUAL.md
      ../../TECLAS.md
    ];
  };

  nativeBuildInputs = [
    makeWrapper
    wrapGAppsHook4
    gobject-introspection
  ];

  buildInputs = [
    gtk4
    glib
    gdk-pixbuf
    librsvg
    at-spi2-core
    libsecret
  ] ++ gstreamer;

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall

    app=$out/share/socialrss
    mkdir -p $app/data $out/bin
    cp -r app main.py $app/
    cp -r data/docs data/locales data/plugins data/sounds $app/data/
    find $app -name '__pycache__' -prune -exec rm -rf {} +
    # Precompilado: la carpeta es de solo lectura y no se puede escribir .pyc al arrancar.
    ${entorno}/bin/python -m compileall -q $app || true

    install -Dm755 ${./socialrss.sh} $out/bin/socialrss
    substituteInPlace $out/bin/socialrss \
      --replace-fail '@out@' "$out" \
      --replace-fail '@python@' '${entorno}/bin/python'

    install -Dm644 socialrss.desktop $out/share/applications/socialrss.desktop
    sed -i -e 's#^Exec=.*#Exec=socialrss#' -e 's#^Icon=.*#Icon=internet-news-reader#' \
      $out/share/applications/socialrss.desktop
    install -Dm644 LICENSE $out/share/licenses/socialrss/LICENSE
    install -Dm644 -t $out/share/doc/socialrss README.md MANUAL.md TECLAS.md

    runHook postInstall
  '';

  preFixup = ''
    gappsWrapperArgs+=(
      --prefix PYTHONPATH : "${rutaPython}"
      # Al final del PATH: si el sistema ya tiene estas herramientas (por ejemplo el speech-dispatcher
      # que usa tu Orca), se usan las del sistema.
      --suffix PATH : "${lib.makeBinPath [ ffmpeg libsecret speechd ]}"
    )
  '';

  passthru = {
    # Para shell.nix: el Python con todas las dependencias.
    inherit entorno rutaPython;
  };

  meta = {
    description = "Redes sociales, chats y noticias en una sola ventana accesible (Mastodon, Bluesky, Telegram, RSS...)";
    homepage = "https://github.com/hxebolax/SocialRSS";
    license = lib.licenses.gpl3Plus;
    mainProgram = "socialrss";
    platforms = lib.platforms.linux;
  };
}
