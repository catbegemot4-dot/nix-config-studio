"""Tests for the parts that do not need a display: parser, generator, library, catalog."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catalog import parse_nix_env_json, search  # noqa: E402
from rebuild import TARGET, build_command  # noqa: E402
from library import Library  # noqa: E402
from nix_generator import NixRaw, fix_syntax, generate_nix, parse_nix  # noqa: E402
from schema import default_values  # noqa: E402
from serializers import dump_text, flatten, coerce_flat  # noqa: E402

REAL_CONFIG = '''
{ config, lib, pkgs, ... }:
let
  host = "tux";
in
{
  imports = [ ./hardware-configuration.nix ];
  networking.hostName = host;
  boot.loader.grub.enable = lib.mkDefault true;
  boot.initrd.availableKernelModules = [ "xhci_pci" "ahci" ];
  boot.loader.efi.efiSysMountPoint = "/boot";
  environment.systemPackages = with pkgs; [ git vim ];
  virtualisation.docker.enable = true;
  i18n.extraLocaleSettings = { LC_TIME = "ru_UA.UTF-8"; };
  system.stateVersion = "26.05";
}
'''


def load_real():
    raw = flatten(parse_nix(REAL_CONFIG))
    values, unknown, errors = coerce_flat(raw)
    extras = {key: raw[key] for key in unknown}
    for error in errors:
        key = error.partition(":")[0]
        extras[key] = raw[key]
    defaults = default_values()
    defaults.update(values)
    return defaults, extras, values, unknown, errors


class ParserTests(unittest.TestCase):
    def test_let_variable_is_substituted(self):
        values, _, _, _, _ = load_real()
        self.assertEqual(values["networking.hostName"], "tux")

    def test_with_pkgs_list_is_read(self):
        values, _, _, _, _ = load_real()
        self.assertEqual(values["environment.systemPackages"], ["git", "vim"])

    def test_unknown_and_failed_settings_are_kept(self):
        _, extras, _, unknown, errors = load_real()
        self.assertIn("imports", unknown)
        self.assertIn("boot.initrd.availableKernelModules", unknown)
        self.assertIn("boot.loader.grub.enable", extras)  # lib.mkDefault could not be converted
        self.assertIsInstance(extras["imports"][0], NixRaw)
        self.assertEqual(str(extras["imports"][0]), "./hardware-configuration.nix")

    def test_round_trip_of_plain_values(self):
        values = default_values()
        values["networking.hostName"] = 'a "b" $c'
        values["environment.systemPackages"] = ["git", "htop"]
        values["networking.firewall.allowedTCPPorts"] = [22, 8080]
        values["boot.loader.timeout"] = 7
        back, unknown, errors = coerce_flat(flatten(parse_nix(generate_nix(values))))
        self.assertEqual((unknown, errors), ([], []))
        defaults = default_values()
        for key, value in values.items():
            self.assertEqual(back.get(key, defaults[key]), value, key)


class GeneratorTests(unittest.TestCase):
    def test_no_attribute_is_written_twice(self):
        defaults, extras, _, _, _ = load_real()
        text = generate_nix(defaults, extras)
        keys = re.findall(r"^  ([\w.\-]+) = ", text, flags=re.M)
        self.assertEqual({k for k in keys if keys.count(k) > 1}, set())

    def test_expression_is_emitted_verbatim(self):
        defaults, extras, _, _, _ = load_real()
        text = generate_nix(defaults, extras)
        self.assertIn("boot.loader.grub.enable = lib.mkDefault true;", text)
        self.assertIn("imports = [ ./hardware-configuration.nix ];", text)
        self.assertNotIn("boot.loader.grub.enable = true;", text)

    def test_generated_file_reopens_with_same_extras(self):
        defaults, extras, _, _, _ = load_real()
        text = generate_nix(defaults, extras)
        _, unknown, _ = coerce_flat(flatten(parse_nix(text)))
        self.assertTrue({"imports", "boot.initrd.availableKernelModules"} <= set(unknown))

    def test_other_formats_are_produced(self):
        defaults, extras, _, _, _ = load_real()
        for fmt in ("json", "toml", "yaml"):
            self.assertTrue(dump_text(defaults, fmt, extras).strip(), fmt)


class QuotedNameTests(unittest.TestCase):
    def test_quoted_attribute_names_stay_quoted(self):
        source = (
            '{ programs.dconf.profiles.user.databases = [ { settings = '
            '{ "org/gnome/shell" = { disable-user-extensions = false; }; }; } ]; }'
        )
        raw = flatten(parse_nix(source))
        _, unknown, _ = coerce_flat(raw)
        text = generate_nix(default_values(), {k: raw[k] for k in unknown})
        self.assertIn('"org/gnome/shell" = {', text)
        reparsed = flatten(parse_nix(text))
        key = "programs.dconf.profiles.user.databases"
        self.assertEqual(reparsed[key], raw[key])


class FixSyntaxTests(unittest.TestCase):
    @staticmethod
    def checker(text):
        if "BROKEN" in text:
            return False, "unexpected token"
        return True, "ok"

    def test_broken_setting_is_removed_others_kept(self):
        extras = {"good.setting": True, "bad.setting": NixRaw("BROKEN")}
        result = fix_syntax(default_values(), extras, checker=self.checker)
        self.assertTrue(result.valid)
        self.assertEqual([key for key, _ in result.disabled], ["bad.setting"])
        self.assertIn("good.setting", result.extras)
        self.assertNotIn("bad.setting", result.extras)
        self.assertNotIn("BROKEN", result.text)

    def test_valid_input_is_untouched(self):
        result = fix_syntax(default_values(), {"a.b": True}, checker=lambda t: (True, "ok"))
        self.assertEqual(result.disabled, [])
        self.assertEqual(result.extras, {"a.b": True})

    def test_problem_in_generated_part_is_reported(self):
        result = fix_syntax(default_values(), {}, checker=lambda t: (False, "schema part broken"))
        self.assertFalse(result.valid)


class ExpressionListTests(unittest.TestCase):
    SOURCE = (
        "{ environment.systemPackages = [ pkgs.git "
        "(pkgs.python3.withPackages (ps: with ps; [ telethon numpy ])) pkgs.vim ]; }"
    )

    def test_expression_is_one_list_element(self):
        raw = flatten(parse_nix(self.SOURCE))
        items = raw["environment.systemPackages"]
        self.assertEqual(len(items), 3)
        self.assertIn("withPackages", str(items[1]))

    def test_expression_is_not_turned_into_a_package_name(self):
        raw = flatten(parse_nix(self.SOURCE))
        _, _, errors = coerce_flat(raw)
        self.assertTrue(any(e.startswith("environment.systemPackages:") for e in errors))

    def test_kept_list_is_written_without_quoting(self):
        raw = flatten(parse_nix(self.SOURCE))
        _, unknown, errors = coerce_flat(raw)
        extras = {k: raw[k] for k in unknown}
        for error in errors:
            key = error.partition(":")[0]
            extras[key] = raw[key]
        text = generate_nix(default_values(), extras)
        self.assertNotIn('"python3', text)
        reparsed = flatten(parse_nix(text))
        self.assertEqual(len(reparsed["environment.systemPackages"]), 3)


class RebuildTests(unittest.TestCase):
    def test_command_uses_pkexec_and_writes_the_target(self):
        command = build_command(pathlib.Path("/tmp/configuration.nix"))
        self.assertEqual(command[0], "pkexec")
        self.assertEqual(command[-1], "/tmp/configuration.nix")
        self.assertIn(TARGET, command[3])
        self.assertIn("nixos-rebuild switch", command[3])


class StoredExpressionTests(unittest.TestCase):
    def test_stored_expression_is_written_as_valid_term(self):
        values = default_values()
        values["environment.systemPackages"] = [
            "python3.withPackages ( ps : with ps ; [ telethon numpy ] )", "git",
        ]
        text = generate_nix(values)
        self.assertIn("(pkgs.python3.withPackages ( ps : with ps ; [ telethon numpy ] ))", text)
        self.assertNotIn('"python3', text)
        self.assertEqual(len(flatten(parse_nix(text))["environment.systemPackages"]), 2)


class RebuildScriptTests(unittest.TestCase):
    def test_failed_rebuild_restores_previous_file(self):
        from rebuild import SCRIPT
        self.assertIn("if ! ", SCRIPT)
        self.assertIn(f"cp -f {TARGET}.bak {TARGET}", SCRIPT)


class SeahorseOptionTests(unittest.TestCase):
    def test_seahorse_option_is_in_the_schema(self):
        from schema import OPTIONS_BY_KEY
        self.assertIn("programs.seahorse.enable", OPTIONS_BY_KEY)


class LibraryTests(unittest.TestCase):
    def test_create_get_duplicate_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(pathlib.Path(tmp))
            defaults, extras, _, _, _ = load_real()
            note = lib.create("real", defaults, extras=extras, source_text="{ }\n")
            again = lib.get(note.id)
            self.assertIsInstance(again.extras["imports"][0], NixRaw)
            self.assertEqual(generate_nix(again.values, again.extras), generate_nix(defaults, extras))
            copy = lib.duplicate(again)
            self.assertEqual(copy.source_text, "{ }\n")
            self.assertEqual(len(lib.list()), 2)
            lib.delete(copy.id)
            self.assertEqual(len(lib.list()), 1)


class CatalogTests(unittest.TestCase):
    def test_parse_and_search(self):
        data = {
            "git": {"version": "2.45.0", "meta": {"description": "Distributed version control"}},
            "python3Packages.requests": {"version": "2.32", "meta": {"description": "HTTP for humans"}},
            "legacyPackages.x86_64-linux.htop": {"version": "3.3", "meta": {}},
            "broken": "not a dict",
        }
        packages = parse_nix_env_json(data)
        self.assertEqual([p["name"] for p in packages], ["git", "htop", "python3Packages.requests"])
        self.assertEqual([p["name"] for p in search(packages, "req")], ["python3Packages.requests"])
        self.assertEqual([p["name"] for p in search(packages, "version")], ["git"])


if __name__ == "__main__":
    unittest.main()
