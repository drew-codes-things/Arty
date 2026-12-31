from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

LOOK = {"background": ["#101820", "#203040"], "pattern": "plain", "accent": "#88c0d0"}


@pytest.fixture
def style(tmp_path, monkeypatch):
    loader = SourceFileLoader("arty_style", str(Path(__file__).with_name("arty-style")))
    module = module_from_spec(spec_from_loader("arty_style", loader))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    loader.exec_module(module)
    monkeypatch.setattr(module, "WALLPAPERS", tmp_path / "pictures")
    monkeypatch.setattr(module, "screen_size", lambda: (64, 48))
    return module


@pytest.mark.parametrize(("there", "started"), [(("magick", "convert"), "magick"), (("magick",), "magick"), (("convert",), "convert")])
def test_the_wallpaper_is_drawn_with_the_picture_command_that_is_there(style, tmp_path, monkeypatch, there, started):
    programs = tmp_path / "programs"
    programs.mkdir()
    for name in there:
        (programs / name).write_text(f'#!/bin/sh\necho {name} > "{tmp_path}/started"\nfor last; do :; done\necho drawn > "$last"\n')
        (programs / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(programs))
    assert style.wallpaper(LOOK, 7).read_text() == "drawn\n"
    assert (tmp_path / "started").read_text() == f"{started}\n"


def test_without_the_program_the_newer_name_is_in_the_error(style, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(FileNotFoundError, match="magick"):
        style.wallpaper(LOOK, 7)
