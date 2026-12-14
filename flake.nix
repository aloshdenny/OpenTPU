# SPDX-License-Identifier: Apache-2.0
#
# The whole OpenTPU toolchain, pinned. `nix develop` gives you:
#   simulation  : Icarus Verilog, Verilator, sv2v, cocotb, GTKWave
#   implementation: LibreLane with Yosys, OpenROAD, OpenSTA, Magic, Netgen, KLayout
#   course      : Python (numpy, pytest), Marp for the slides, mdBook for the book
# The sky130 PDK is fetched on first use by ciel (bundled with LibreLane).
{
  description = "OpenTPU: build an AI accelerator from zero";

  nixConfig = {
    extra-substituters = [ "https://nix-cache.fossi-foundation.org" ];
    extra-trusted-public-keys = [
      "nix-cache.fossi-foundation.org:3+K59iFwXqKsL7BNu6Guy0v+uTlwsxYQxjspXzqLYQs="
    ];
  };

  inputs.librelane.url = "github:librelane/librelane/3.0.5";

  outputs =
    { librelane, ... }:
    let
      nix-eda = librelane.inputs.nix-eda;
    in
    {
      devShells = nix-eda.forAllSystems (
        system:
        let
          pkgs = librelane.legacyPackages.${system};
        in
        {
          default = pkgs.librelane-shell.override {
            extra-packages = with pkgs; [
              gnumake
              haskellPackages.sv2v
              marp-cli
              mdbook
              perl # Verilator's scripts need it; not every Linux has it
            ]
            # Verilator compiles C++. macOS gets a compiler from Xcode; a bare Linux
            # machine has none, so bring one.
            ++ pkgs.lib.optionals pkgs.stdenv.isLinux [ gcc ];
            extra-python-packages =
              ps: with ps; [
                cocotb
                numpy
                pytest
              ];
          };
        }
      );
    };
}
