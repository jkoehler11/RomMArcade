"""The Jukebox's Linux webview audio check.

WebKitGTK plays audio through host GStreamer plugins and wedges the window
when `autoaudiosink` is missing.  These tests pin the element-to-package
mapping and the probe's parsing without needing GStreamer installed.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rommarcade import audio_requirements  # noqa: E402
from rommarcade.server import App  # noqa: E402


def all_present() -> dict[str, bool]:
    elements = [name for name, _family in audio_requirements.ELEMENT_REQUIREMENTS]
    elements += [option for _label, options, _family in audio_requirements.DECODER_GROUPS for option in options]
    return {element: True for element in elements}


class EvaluateTests(unittest.TestCase):
    def test_the_laptops_missing_good_plugins_name_one_package(self) -> None:
        present = all_present()
        for element in ("autoaudiosink", "mpegaudioparse", "id3demux", "flacparse", "wavparse", "qtdemux"):
            present[element] = False
        result = audio_requirements.evaluate(present, "pacman")
        self.assertFalse(result["ready"])
        self.assertEqual(result["missing_packages"], ["gst-plugins-good"])
        self.assertEqual(result["install_command"], "sudo pacman -S --needed gst-plugins-good")
        self.assertIn("autoaudiosink", result["missing_elements"])
        self.assertIn("flacparse", result["missing_elements"])

    def test_everything_present_is_ready_with_nothing_to_install(self) -> None:
        result = audio_requirements.evaluate(all_present(), "pacman")
        self.assertTrue(result["ready"])
        self.assertEqual(result["missing_elements"], [])
        self.assertEqual(result["missing_packages"], [])
        self.assertEqual(result["install_command"], "")

    def test_missing_core_elements_ask_for_base(self) -> None:
        present = all_present()
        present["playbin"] = False
        result = audio_requirements.evaluate(present, "apt-get")
        self.assertEqual(result["missing_packages"], ["gstreamer1.0-plugins-base"])
        self.assertEqual(result["install_command"],
                         "sudo apt install gstreamer1.0-plugins-base")

    def test_missing_mp3_decoder_asks_for_libav(self) -> None:
        present = all_present()
        for option in ("avdec_mp3", "mpg123audiodec", "mad"):
            present[option] = False
        result = audio_requirements.evaluate(present, "pacman")
        self.assertIn("gst-libav", result["missing_packages"])
        self.assertIn("MP3 decoder", result["missing_elements"])

    def test_an_unknown_distro_lists_generic_names_without_a_command(self) -> None:
        present = all_present()
        present["autoaudiosink"] = False
        result = audio_requirements.evaluate(present, "")
        self.assertEqual(result["missing_packages"], ["GStreamer good plugins"])
        self.assertEqual(result["install_command"], "")

    def test_package_names_follow_each_manager(self) -> None:
        self.assertEqual(audio_requirements.package_name("good", "dnf"), "gstreamer1-plugins-good")
        self.assertEqual(audio_requirements.package_name("good", "zypper"), "gstreamer-plugins-good")
        self.assertEqual(audio_requirements.package_name("good", "apk"), "gst-plugins-good")


class ProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        audio_requirements._cached = None
        audio_requirements._cached_at = 0.0

    def test_listing_parses_plugin_and_element_lines(self) -> None:
        listing = (
            "playback:  playbin: Playbin\n"
            "playback:  decodebin: Decodebin\n"
            "app:  appsink: Appsink\n"
            "typefindfunctions: audio/x-spc: spc\n"
            "autodetect:  autoaudiosink: Auto audio sink\n"
        )
        found = audio_requirements._elements_from_listing(listing)
        self.assertIn("playbin", found)
        self.assertIn("autoaudiosink", found)
        self.assertNotIn("audio/x-spc", found)

    def test_probe_reads_one_listing_and_reports_the_missing_package(self) -> None:
        listing = "\n".join(
            f"plugin:  {element}: {element}"
            for element, _family in audio_requirements.ELEMENT_REQUIREMENTS
            if element != "autoaudiosink"
        ) + "\n"
        listing += "libav:  avdec_mp3: mp3\nlibav:  avdec_aac: aac\nlibav:  avdec_flac: flac\n"
        completed = mock.Mock(returncode=0, stdout=listing)
        with mock.patch.object(audio_requirements.shutil, "which",
                               side_effect=lambda name: "/usr/bin/pacman" if name == "pacman"
                               else "/usr/bin/gst-inspect-1.0" if name == "gst-inspect-1.0" else None), \
                mock.patch.object(audio_requirements.subprocess, "run", return_value=completed) as run:
            result = audio_requirements.check(fresh=True)
        self.assertFalse(result["ready"])
        self.assertEqual(result["missing_packages"], ["gst-plugins-good"])
        self.assertEqual(run.call_count, 1, "the probe uses one gst-inspect listing")
        env = run.call_args.kwargs.get("env") or {}
        self.assertNotIn("LD_LIBRARY_PATH", env)

    def test_fresh_recheck_clears_the_cached_failure(self) -> None:
        missing = mock.Mock(returncode=0, stdout="playback:  playbin: p\n")
        fixed = mock.Mock(returncode=0, stdout="\n".join(
            f"plugin:  {element}: {element}"
            for element, _family in audio_requirements.ELEMENT_REQUIREMENTS
        ) + "\nlibav:  avdec_mp3: mp3\nlibav:  avdec_aac: aac\nlibav:  avdec_flac: flac\n")
        with mock.patch.object(audio_requirements.shutil, "which",
                               side_effect=lambda name: "/usr/bin/pacman" if name == "pacman"
                               else "/usr/bin/gst-inspect-1.0" if name == "gst-inspect-1.0" else None), \
                mock.patch.object(audio_requirements.subprocess, "run", side_effect=[missing, fixed]):
            first = audio_requirements.check(fresh=True)
            self.assertFalse(first["ready"])
            second = audio_requirements.check(fresh=True)
        self.assertTrue(second["ready"])
        self.assertEqual(second["missing_packages"], [])


class WebviewEnvironmentTests(unittest.TestCase):
    """The check reports the plugin world the webview will actually load (#506)."""

    def setUp(self) -> None:
        audio_requirements._cached = None
        audio_requirements._cached_at = 0.0

    def test_plugin_roots_follow_the_webview_environment(self) -> None:
        with mock.patch.dict(os.environ, {"GST_PLUGIN_SYSTEM_PATH_1_0": "/a:/b",
                                          "GST_PLUGIN_SYSTEM_PATH": "/c"}, clear=False):
            self.assertEqual(audio_requirements._plugin_roots(), ("/a", "/b"))
        with mock.patch.dict(os.environ, {"GST_PLUGIN_SYSTEM_PATH": "/c"}, clear=False):
            os.environ.pop("GST_PLUGIN_SYSTEM_PATH_1_0", None)
            self.assertEqual(audio_requirements._plugin_roots(), ("/c",))

    def test_a_bundled_gstreamer_without_plugins_is_not_ready_even_with_a_clean_host_probe(self) -> None:
        # 0.21.17 shipped libgstreamer in the AppImage and no plugin directory;
        # the host's gst-inspect was clean and said ready:true, then Play
        # crashed WebKitWebProcess.  With the bundled library on the loader
        # path the host probe must not be asked and the answer is false.
        with tempfile.TemporaryDirectory() as tmp:
            libdir = os.path.join(tmp, "usr", "lib")
            os.makedirs(libdir)
            open(os.path.join(libdir, "libgstreamer-1.0.so.0"), "wb").close()
            env = {
                "APPDIR": tmp,
                "LD_LIBRARY_PATH": libdir,
                "GST_PLUGIN_SYSTEM_PATH_1_0": os.path.join(tmp, "usr", "lib", "gstreamer-1.0") + ":",
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(audio_requirements, "_detect_manager", return_value="pacman"), \
                    mock.patch.object(audio_requirements.subprocess, "run") as probe:
                os.environ.pop("GST_PLUGIN_SYSTEM_PATH", None)
                result = audio_requirements.check(fresh=True)
        self.assertFalse(result["ready"])
        self.assertIn("autoaudiosink", result["missing_elements"])
        self.assertIn("gst-plugins-good", result["missing_packages"])
        probe.assert_not_called()

    def test_a_bundled_gstreamer_with_plugins_in_its_search_path_is_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            libdir = os.path.join(tmp, "usr", "lib")
            plugins = os.path.join(libdir, "gstreamer-1.0")
            os.makedirs(plugins)
            open(os.path.join(libdir, "libgstreamer-1.0.so.0"), "wb").close()
            for name in ("libgstplayback.so", "libgstapp.so", "libgstautodetect.so", "libgstlibav.so"):
                open(os.path.join(plugins, name), "wb").close()
            env = {"APPDIR": tmp, "LD_LIBRARY_PATH": libdir,
                   "GST_PLUGIN_SYSTEM_PATH_1_0": plugins}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(audio_requirements, "_detect_manager", return_value="pacman"), \
                    mock.patch.object(audio_requirements.subprocess, "run") as probe:
                os.environ.pop("GST_PLUGIN_SYSTEM_PATH", None)
                result = audio_requirements.check(fresh=True)
        self.assertTrue(result["ready"])
        probe.assert_not_called()

    def test_no_bundled_library_asks_the_host_inspector(self) -> None:
        listing = "\n".join(
            f"plugin:  {element}: {element}"
            for element, _family in audio_requirements.ELEMENT_REQUIREMENTS
        ) + "\nlibav:  avdec_mp3: mp3\nlibav:  avdec_aac: aac\nlibav:  avdec_flac: flac\n"
        completed = mock.Mock(returncode=0, stdout=listing)
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(audio_requirements, "_detect_manager", return_value="pacman"), \
                mock.patch.object(audio_requirements.shutil, "which",
                                  side_effect=lambda name: "/usr/bin/gst-inspect-1.0" if name == "gst-inspect-1.0" else None), \
                mock.patch.object(audio_requirements.subprocess, "run", return_value=completed) as probe:
            for name in ("LD_LIBRARY_PATH", "APPDIR", "GST_PLUGIN_SYSTEM_PATH", "GST_PLUGIN_SYSTEM_PATH_1_0"):
                os.environ.pop(name, None)
            result = audio_requirements.check(fresh=True)
        self.assertTrue(result["ready"])
        self.assertEqual(probe.call_count, 1)


class AppImageWiringTests(unittest.TestCase):
    def test_the_build_keeps_gstreamer_out_of_the_appimage(self) -> None:
        with open(os.path.join(ROOT, ".github", "workflows", "desktop.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        for pattern in ("libgstreamer-1.0.so*", "libgst*-1.0.so*", "libglib-2.0.so*",
                        "libgobject-2.0.so*", "libgio-2.0.so*", "libgmodule-2.0.so*",
                        "libpcre2-8.so*", "libmount.so*"):
            self.assertIn(pattern, workflow, pattern)
        build = workflow.split("- name: Build Tauri bundle", 1)[1].split("- name:", 1)[0]
        self.assertIn("LINUXDEPLOY_EXCLUDED_LIBRARIES", build, "the env applies to the build step")
        self.assertIn("still bundles GStreamer", workflow)
        self.assertIn("still bundles glib or a host-ABI partner", workflow)
        self.assertIn('PATH="$PWD/packaging/ci/bin:$PATH"', build)

    def test_the_gtk_plugin_cannot_force_copy_glib_into_the_appimage(self) -> None:
        path = os.path.join(ROOT, "packaging", "ci", "bin", "pkgconf")
        self.assertTrue(os.access(path, os.X_OK), "the pkgconf wrapper must be executable")
        with open(path, encoding="utf-8") as handle:
            wrapper = handle.read()
        self.assertIn('"--variable=libdir gobject-2.0" | "--variable=libdir gio-2.0"', wrapper)
        self.assertIn('exec pkg-config "$@"', wrapper)

    def test_the_shell_drops_appruns_stale_gstreamer_paths(self) -> None:
        source = open(os.path.join(ROOT, "src-tauri", "src", "lib.rs"), encoding="utf-8").read()
        self.assertIn("gst_env::clear_apprun_gstreamer_paths();", source)
        self.assertLess(source.index("clear_apprun_gstreamer_paths();"), source.index("Builder::default"))


class AppStatusTests(unittest.TestCase):
    def test_browser_mode_never_probes_the_host(self) -> None:
        app = App.__new__(App)
        app.jukebox_audio_check = False
        with mock.patch.object(audio_requirements, "check") as probe:
            self.assertEqual(app.jukebox_status(), {"ready": True})
        probe.assert_not_called()

    def test_linux_shell_reports_and_logs_the_missing_package(self) -> None:
        app = App.__new__(App)
        app.jukebox_audio_check = True
        logged: list[str] = []

        def log(message: str) -> None:
            logged.append(message)

        app.log = log
        info = {
            "ready": False,
            "missing_elements": ["autoaudiosink"],
            "missing_packages": ["gst-plugins-good"],
            "install_command": "sudo pacman -S --needed gst-plugins-good",
            "manager": "pacman",
        }
        with mock.patch.object(audio_requirements, "check", return_value=info) as probe:
            result = app.jukebox_status(fresh=True)
            app.jukebox_status(fresh=True)
        self.assertEqual(result["missing_packages"], ["gst-plugins-good"])
        self.assertEqual(probe.call_args.kwargs.get("fresh"), True)
        self.assertEqual(len(logged), 1, "the missing-plugin line is logged once")
        self.assertIn("gst-plugins-good", logged[0])


if __name__ == "__main__":
    unittest.main()
