"""Declarative option schema.

Add an option with one Option(...) line in the right section.
The form and the Nix generator pick it up without any UI code changes.

Option types:
  bool    - switch
  str     - text field
  int     - number box (min / max optional)
  choice  - drop-down list (choices)
  list    - list editor (item: "str" | "int" | "pkg")
  path    - file path field with a "Browse..." button

For item == "pkg", Nix output uses pkgs.<name>, e.g. pkgs.git.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    type: str
    default: Any
    description: str = ""
    choices: Sequence[str] = ()
    min: Optional[int] = None
    max: Optional[int] = None
    item: str = "str"
    placeholder: str = ""


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    icon: str
    desc: str
    options: Sequence[Option] = field(default_factory=tuple)


SECTIONS: list[Section] = [
    Section(
        id="system",
        title="System & Boot",
        icon="⚙",
        desc="Host name, bootloader, locale and basic system settings.",
        options=(
            Option(
                key="networking.hostName", label="Host name", type="str", default="nixos",
                description="Machine name on the network. Letters, digits and hyphens.",
                placeholder="nixos",
            ),
            Option(
                key="time.timeZone", label="Time zone", type="str", default="Europe/Moscow",
                description="IANA time zone identifier, e.g. Europe/Berlin.",
                placeholder="Europe/Moscow",
            ),
            Option(
                key="i18n.defaultLocale", label="System locale", type="choice",
                default="en_US.UTF-8", choices=("en_US.UTF-8", "ru_RU.UTF-8", "de_DE.UTF-8"),
                description="Language of system messages and date/number formats.",
            ),
            Option(
                key="boot.loader.systemd-boot.enable", label="systemd-boot", type="bool",
                default=False,
                description="systemd-boot bootloader for UEFI systems.",
            ),
            Option(
                key="boot.loader.grub.enable", label="GRUB", type="bool", default=True,
                description="GRUB bootloader. Disable systemd-boot if you enable this.",
            ),
            Option(
                key="boot.loader.grub.efiSupport", label="GRUB for UEFI", type="bool", default=True,
                description="Install GRUB in UEFI mode.",
            ),
            Option(
                key="boot.loader.grub.device", label="GRUB device", type="str", default="nodev",
                description="Use nodev for UEFI; for BIOS set a disk, e.g. /dev/sda.",
                placeholder="nodev",
            ),
            Option(
                key="boot.loader.grub.useOSProber", label="Detect other OSes", type="bool", default=False,
                description="Add other installed operating systems to the boot menu.",
            ),
            Option(
                key="boot.loader.grub.configurationLimit", label="GRUB menu entries", type="int",
                default=10, min=1, max=100,
                description="How many system generations to keep in the boot menu.",
            ),
            Option(
                key="boot.loader.efi.canTouchEfiVariables", label="Modify EFI variables",
                type="bool", default=True,
                description="Allows the installer to modify UEFI NVRAM entries.",
            ),
            Option(
                key="boot.loader.timeout", label="Bootloader timeout (sec.)", type="int",
                default=3, min=0, max=60,
                description="Seconds to show the boot menu before starting the system.",
            ),
            Option(
                key="boot.kernelParams", label="Kernel parameters", type="list", default=[],
                item="str",
                description="Extra Linux kernel command-line arguments.",
            ),
            Option(
                key="boot.tmp.cleanOnBoot", label="Clean /tmp on boot", type="bool",
                default=True,
                description="Delete the contents of /tmp on every boot.",
            ),
            Option(
                key="nix.settings.experimental-features", label="Nix experimental features",
                type="list", default=["nix-command", "flakes"], item="str",
                description="Required for flakes and the new nix commands. Usually left as is.",
            ),
            Option(
                key="system.stateVersion", label="stateVersion", type="str", default="24.11",
                description="NixOS release the installation started with. Do not change without a reason.",
                placeholder="24.11",
            ),
        ),
    ),
    Section(
        id="packages",
        title="Packages & Programs",
        icon="📦",
        desc="System packages and programs to install and configure.",
        options=(
            Option(
                key="environment.systemPackages", label="System packages", type="list",
                default=["git", "vim", "wget", "curl", "htop", "btop", "tmux", "ripgrep", "fd", "jq", "unzip", "file", "pciutils", "usbutils", "bat", "fzf"], item="pkg",
                description="Packages from nixpkgs available to all users.",
            ),
            Option(
                key="programs.git.enable", label="Git", type="bool", default=True,
                description="Install and set up basic Git configuration.",
            ),
            Option(
                key="programs.fish.enable", label="Fish", type="bool", default=False,
                description="Friendly fish shell with autocompletion.",
            ),
            Option(
                key="programs.tmux.enable", label="tmux", type="bool", default=False,
                description="tmux terminal multiplexer.",
            ),
            Option(
                key="programs.direnv.enable", label="direnv", type="bool", default=False,
                description="Load the environment from .envrc automatically when entering a directory.",
            ),
            Option(
                key="programs.zsh.enable", label="Zsh", type="bool", default=False,
                description="Enable the Zsh shell with a basic configuration.",
            ),
            Option(
                key="programs.neovim.enable", label="Neovim", type="bool", default=False,
                description="Install Neovim and make it the default vi/vim editor.",
            ),
            Option(
                key="programs.seahorse.enable", label="Seahorse (keyring UI)", type="bool", default=False,
                description="Seahorse also sets programs.ssh.askPassword, which conflicts with KDE Plasma. Keep it off with Plasma.",
            ),
            Option(
                key="programs.firefox.enable", label="Firefox", type="bool", default=False,
                description="Install the Firefox browser.",
            ),
            Option(
                key="nixpkgs.config.allowUnfree", label="Allow unfree packages", type="bool",
                default=False,
                description="Allow packages with unfree licenses, e.g. NVIDIA drivers.",
            ),
            Option(
                key="nix.gc.automatic", label="Automatic store cleanup", type="bool", default=True,
                description="Periodically remove unused packages from /nix/store.",
            ),
            Option(
                key="nix.gc.options", label="Cleanup rule", type="str",
                default="--delete-older-than 14d",
                description="Arguments for nix-collect-garbage during automatic cleanup.",
                placeholder="--delete-older-than 14d",
            ),
        ),
    ),
    Section(
        id="desktop",
        title="Desktop & Theme",
        icon="🎨",
        desc="Graphical environment, login screen, sound, fonts and appearance.",
        options=(
            Option(
                key="services.xserver.enable", label="X11 server", type="bool", default=False,
                description="Xorg. Enable only if you need X11; usually not needed for Wayland.",
            ),
            Option(
                key="services.xserver.xkb.layout", label="Keyboard layout", type="str",
                default="us,ru",
                description="Comma-separated layouts, e.g. us,ru.",
                placeholder="us,ru",
            ),
            Option(
                key="services.displayManager.sddm.enable", label="SDDM", type="bool",
                default=False,
                description="SDDM login screen.",
            ),
            Option(
                key="services.displayManager.sddm.background", label="Login screen background",
                type="path", default="",
                description="Path to an image. Absolute paths are written as Nix paths, anything else as a string.",
                placeholder="/home/user/wallpaper.png",
            ),
            Option(
                key="services.desktopManager.plasma6.enable", label="KDE Plasma 6", type="bool",
                default=False,
                description="KDE Plasma 6 desktop environment.",
            ),
            Option(
                key="services.pipewire.enable", label="PipeWire", type="bool", default=True,
                description="Modern audio and video server, replaces PulseAudio.",
            ),
            Option(
                key="services.printing.enable", label="Printing (CUPS)", type="bool", default=False,
                description="CUPS printing service.",
            ),
            Option(
                key="services.flatpak.enable", label="Flatpak", type="bool", default=False,
                description="Support for Flatpak applications.",
            ),
            Option(
                key="hardware.bluetooth.enable", label="Bluetooth", type="bool", default=False,
                description="Bluetooth adapter support.",
            ),
            Option(
                key="fonts.packages", label="Fonts", type="list",
                default=["noto-fonts", "jetbrains-mono"], item="pkg",
                description="Font packages from nixpkgs.",
            ),
        ),
    ),
    Section(
        id="services",
        title="Services & Network",
        icon="🌐",
        desc="Networking, firewall, SSH and network services.",
        options=(
            Option(
                key="networking.networkmanager.enable", label="NetworkManager", type="bool",
                default=True,
                description="Manage network connections, including Wi-Fi.",
            ),
            Option(
                key="networking.nameservers", label="DNS servers", type="list",
                default=["1.1.1.1", "9.9.9.9"], item="str",
                description="IP addresses of name servers.",
            ),
            Option(
                key="networking.firewall.enable", label="Firewall", type="bool", default=True,
                description="Enable the NixOS firewall.",
            ),
            Option(
                key="networking.firewall.allowedTCPPorts", label="Open TCP ports",
                type="list", default=[22, 80, 443], item="int",
                description="Ports reachable from outside through the firewall.",
            ),
            Option(
                key="networking.firewall.logRefusedConnections", label="Log refused connections",
                type="bool", default=False,
                description="Write connections rejected by the firewall to the journal.",
            ),
            Option(
                key="services.openssh.enable", label="OpenSSH", type="bool", default=False,
                description="SSH server for remote access to this machine.",
            ),
            Option(
                key="services.openssh.settings.PermitRootLogin", label="Root login over SSH",
                type="choice", default="no", choices=("no", "prohibit-password", "yes"),
                description="Whether root may log in over SSH. \"no\" is recommended.",
            ),
            Option(
                key="services.openssh.settings.PasswordAuthentication",
                label="SSH password login", type="bool", default=False,
                description="Allow password authentication. Keys are safer.",
            ),
            Option(
                key="services.nginx.enable", label="Nginx", type="bool", default=False,
                description="Web server and reverse proxy.",
            ),
            Option(
                key="services.tailscale.enable", label="Tailscale", type="bool", default=False,
                description="Tailscale VPN network for connecting your devices.",
            ),
            Option(
                key="virtualisation.docker.enable", label="Docker", type="bool", default=False,
                description="Docker containers.",
            ),
        ),
    ),
]


def all_options() -> list[Option]:
    return [opt for section in SECTIONS for opt in section.options]


OPTIONS_BY_KEY: dict[str, Option] = {opt.key: opt for opt in all_options()}
SECTION_BY_KEY: dict[str, Section] = {
    opt.key: section for section in SECTIONS for opt in section.options
}

if len(OPTIONS_BY_KEY) != len(all_options()):
    raise RuntimeError("Duplicate option keys in the schema")


def section_of(key: str) -> Section:
    return SECTION_BY_KEY[key]


def default_values() -> dict[str, Any]:
    """Flat {key: default value} dict. Lists are copied."""
    return {opt.key: copy.deepcopy(opt.default) for opt in all_options()}
