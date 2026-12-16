"""Control the TRYX Panorama SE display over USB."""
import argparse
import logging
import subprocess
import sys
import tempfile
from importlib.resources import files
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__, autostart, media, session, transport
from .display import Display


def parser() -> argparse.ArgumentParser:
    app = argparse.ArgumentParser(prog="panorama-se", description=__doc__)
    app.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    app.add_argument("-v", "--verbose", action="store_true")
    commands = app.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("scan", "count compatible devices without opening them"),
        ("info", "query model and firmware"),
        ("list", "list stored user media"),
        ("hold", "keep the saved selection active until interrupted"),
        ("serve", "keep the display active and yield USB to interactive commands"),
        ("udev-rule", "print the Linux permission rule"),
    ):
        commands.add_parser(name, help=help_text)
    login = commands.add_parser("autostart", help="configure launch at desktop login")
    login.add_argument("setting", choices=["enable", "disable"])
    for name, help_text in (
        ("select", "activate a stored filename"),
        ("show", "upload and activate a PNG or GIF"),
        ("pick", "select a file using Tk"),
        ("preview", "render an MP4 locally without accessing USB"),
    ):
        cmd = commands.add_parser(name, help=help_text)
        if name == "select":
            cmd.add_argument("name")
        else:
            if name != "pick":
                cmd.add_argument("source", type=Path)
            cmd.add_argument("--crop", action="store_true", help="fill and center-crop")
        if name == "preview":
            cmd.add_argument("output", type=Path)
        else:
            cmd.add_argument("--once", action="store_true", help="release USB after confirmation")
    return app


def choose_file():
    try:
        from tkinter import TclError, Tk, filedialog
    except ImportError as error:
        raise OSError("Tk unavailable. Use 'show FILE' or install tkinter.") from error
    try:
        root = Tk()
        root.withdraw()
        try:
            return filedialog.askopenfilename(parent=root, filetypes=[("PNG / GIF", "*.png *.gif")])
        finally:
            root.destroy()
    except TclError as error:
        raise OSError("File picker unavailable. Use 'show FILE'.") from error


def run(args) -> None:
    if args.action == "udev-rule":
        print(files("panorama_se").joinpath("70-panorama-se.rules").read_text(
            encoding="utf-8").strip())
        return
    if args.action == "autostart":
        autostart.configure(args.setting == "enable")
        print("Enabled for next login." if args.setting == "enable" else "Login launch disabled.")
        return
    if args.action == "serve":
        session.serve()
        return
    if args.action == "scan":
        print(f"TRYX 391a:1061: {len(transport.devices())} found")
        return
    if args.action == "pick":
        choice = choose_file()
        if not choice:
            return
        args.source = Path(choice)
        args.action = "show"
    if args.action in ("preview", "show"):
        with tempfile.TemporaryDirectory(prefix="panorama-") as tmp:
            name, path, raw = media.prepare(args.source, Path(tmp), args.crop)
            if args.action == "preview":
                media.preview(raw, args.output)
                return
            with session.foreground(), transport.connect() as io:
                display = Display(io)
                display.begin()
                display.upload(name, path)
                display.apply(name)
                print(f"Selection confirmed: {name.decode()}")
                # Release potentially large temporary files before waiting.
                path.unlink()
                raw.unlink()
                keep_active(display, args.once)
        return
    with session.foreground(), transport.connect() as io:
        display = Display(io)
        if args.action == "info":
            model, firmware = display.info()
            print(f"Model: {model!r}, firmware: {firmware!r}")
            return
        display.begin()
        if args.action == "list":
            for filename, size in display.catalog():
                print(f"{filename.decode(errors='replace')!r} ({size} bytes)")
            return
        if args.action == "select":
            name = args.name.encode()
            if name not in dict(display.catalog()):
                raise ValueError("File not found in device catalog")
            display.apply(name)
            print(f"Selection confirmed: {args.name!r}")
            keep_active(display, args.once)
        elif args.action == "hold":
            display.activate()
            keep_active(display, False)


def keep_active(display: Display, once: bool) -> None:
    if not once:
        print("Display session active. Press Ctrl+C to disconnect.")
        display.hold()


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.action == "serve":
            handler = RotatingFileHandler(
                session.state_dir() / "service.log", maxBytes=128_000, backupCount=1, encoding="utf-8"
            )
            logging.basicConfig(level=logging.INFO, handlers=[handler],
                                format="%(asctime)s %(levelname)s %(message)s")
        else:
            logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
        run(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        logging.error("%s", error)
        return 1
    return 0
