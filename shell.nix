# shell.nix — environment for NixConfig Studio
# Enter:  nix-shell          Run:  python main.py   (or: make run)
{ pkgs ? import <nixpkgs> { } }:

let
  py = pkgs.python3;

  # tkinter (the GUI toolkit) is a separate package in recent nixpkgs.
  # Include it only if this nixpkgs has it, so the shell still evaluates.
  tkinterPkgs = if py.pkgs ? tkinter then [ py.pkgs.tkinter ] else [ ];

  pythonEnv = py.withPackages (ps: [
    ps.customtkinter
    ps.pyyaml
  ] ++ tkinterPkgs);
in
pkgs.mkShell {
  name = "nixconfig-studio";

  packages = [
    pythonEnv
    pkgs.nix    # nix-instantiate (syntax check) and nix-env (package catalog)
    pkgs.cmake
    py.pkgs.pyinstaller   # make binary: single-file executable
    pkgs.zip
    pkgs.unzip
  ];

  shellHook = ''
    if ! python3 -c "import tkinter" 2>/dev/null; then
      echo "WARNING: tkinter is missing from this Python. The GUI will not start."
      echo "Find the package name with:"
      echo "  nix-instantiate --eval -E 'with import <nixpkgs> {}; builtins.attrNames python3.pkgs' | tr ' ' '\n' | grep -i tk"
    fi
    echo "NixConfig Studio: run  python main.py  (or make run)"
  '';
}
