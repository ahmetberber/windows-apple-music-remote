"""Locale matching checks. Runs anywhere; the Windows APIs are faked.

    python test_locales.py
"""
import ctypes
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import TestCase, main
from unittest.mock import MagicMock, patch

for module in ("uiautomation", "comtypes", "pycaw", "pycaw.pycaw", "winrt", "winrt.windows",
               "winrt.windows.media", "winrt.windows.media.control", "winrt.windows.storage",
               "winrt.windows.storage.streams"):
    sys.modules[module] = MagicMock()
ctypes.windll = MagicMock()
ctypes.WINFUNCTYPE = lambda *types: lambda fn: fn

spec = importlib.util.spec_from_file_location(
    "remote", Path(__file__).with_name("apple-music-remote.py"))
remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote)
TYPE = remote._TYPE


class FakeWindows:
    """Stands in for user32 with [(title, window class), ...]; hwnd = index + 1."""

    def __init__(self, *windows):
        self.windows = windows

    def IsWindowVisible(self, hwnd):
        return True

    def GetWindowTextW(self, hwnd, buffer, size):
        buffer.value = self.windows[hwnd - 1][0]

    def GetClassNameW(self, hwnd, buffer, size):
        buffer.value = self.windows[hwnd - 1][1]

    def EnumWindows(self, visit, _):
        for hwnd in range(1, len(self.windows) + 1):
            visit(hwnd, 0)


def node(ctype, name="", *kids, pid=1):
    return Obj(ctype=ctype, CurrentName=name, kids=kids, CurrentProcessId=pid)


def uia(desktop=None):
    """A Uia whose element searches walk node() trees."""
    bridge = remote.Uia()
    bridge._iuia = Obj(GetRootElement=lambda: desktop)

    def find_all(root, scope=remote._DESCENDANTS, ctype=None, name=None, pid=None):
        found = []
        for kid in root.kids:
            if (ctype in (None, kid.ctype) and name in (None, kid.CurrentName)
                    and pid in (None, kid.CurrentProcessId)):
                found.append(kid)
            if scope == remote._DESCENDANTS:
                found += find_all(kid, scope, ctype, name, pid)
        return found

    bridge._find_all = find_all
    bridge._find = lambda root, *args, **kw: next(iter(find_all(root, *args, **kw)), None)
    bridge._control = MagicMock(side_effect=lambda element: element.control)
    return bridge


class WindowTitle(TestCase):
    def find(self, *windows):
        with patch.object(remote, "_user32", FakeWindows(*windows)):
            return remote._find_apple_music_hwnd()

    def test_plain_and_non_breaking_space(self):
        for title in ("Apple Music", "Apple\xa0Music"):
            browser = (title + " - Browser", "Chrome_WidgetWin_1")
            self.assertEqual(self.find(browser, (title, remote.APPLE_MUSIC_WINDOW_CLASS)), 2)
            self.assertEqual(self.find(browser, (title, "SomeOtherClass")), 2)
            self.assertIsNone(self.find(browser))


class SearchSections(TestCase):
    def test_english_and_french(self):
        for content, songs, top in (("Content", "Songs", "Top Results"),
                                    ("Contenu", "Morceaux", "Les plus populaires")):
            top_node = node(TYPE.ListItemControl, top)
            songs_node = node(TYPE.ListItemControl, songs)
            window = node(TYPE.WindowControl, "", node(TYPE.GroupControl, content, top_node, songs_node))
            self.assertIs(uia()._search_section(window, "songs"), songs_node)
            self.assertIs(uia()._search_section(window, "top"), top_node)

    def test_section_missing(self):
        window = node(TYPE.WindowControl, "", node(TYPE.GroupControl, "Contenu"))
        self.assertIsNone(uia()._search_section(window, "songs"))
        self.assertIsNone(uia()._search_section(node(TYPE.WindowControl), "songs"))


class RepeatState(TestCase):
    def test_english_and_french(self):
        for names in (("Do Not Repeat", "Repeat All", "Repeat One"),
                      ("Ne pas répéter", "Tout répéter", "Répéter un élément")):
            for name, state in zip(names, ("none", "all", "one")):
                bridge = uia()
                bridge._window = lambda: None
                bridge._button = lambda window, aid: Obj(CurrentName=name, control=MagicMock())
                self.assertEqual(bridge.refresh_modes()["repeat"], state)


class PlayMenu(TestCase):
    def play(self, label, title, in_window):
        """Play a row whose menu opens inside the window or as its own popup."""
        button = node(TYPE.ButtonControl, "More")
        row = node(TYPE.ListItemControl, "row", node(TYPE.TextControl, title), button)
        wanted = node(TYPE.MenuItemControl, label)
        # Another app's menu item that matches the title must never be touched.
        foreign = node(TYPE.MenuItemControl, title)
        for item in (row, button, wanted, foreign):
            item.control = MagicMock()
        menu = node(TYPE.MenuControl, "", wanted)
        window = node(TYPE.WindowControl, "Apple Music", row, *([menu] if in_window else []))
        other_app = node(TYPE.WindowControl, "Editor", foreign, pid=2)
        desktop = node(TYPE.PaneControl, "", other_app, window, *([] if in_window else [menu]))
        uia(desktop)._invoke_row_play(window, row)
        wanted.control.GetInvokePattern().Invoke.assert_called_once_with(waitTime=0)
        foreign.control.GetInvokePattern().Invoke.assert_not_called()

    def test_menu_in_window_or_popup(self):
        for in_window in (True, False):
            self.play("Play “Help!”", "Help!", in_window)
            self.play("Lire «\xa0Help!\xa0»", "Help!", in_window)


if __name__ == "__main__":
    main()
