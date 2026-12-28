"""The command faultline. Each part is a small program of its own, and this only chooses one."""
import importlib
import sys

from faultline import __version__
from faultline.env import load_env

COMMANDS = {        # name -> (module with main(), what it does)
    "new-connector": ("faultline.new_connector", "make a starter connector, its test and a sandbox in this folder"),
    "check": ("faultline.connect", "test the connection, and say which verdicts are possible"),
    "start": ("faultline.api.__main__", "run the watcher and the web page, on this computer only"),
    "investigate": ("faultline.investigate", "look at the newest number once"),
    "fix": ("faultline.fixes", "draft and test fixes for a proven incident"),
    "check-change": ("faultline.check_change", "run a step's new SQL on today's data and on every solved incident, before it goes live"),
    "again": ("faultline.again", "investigate an incident again, with an engineer's note"),
    "open-files": ("faultline.open_files", "investigate an incident that was given as files"),
}


def main() -> None:
    word = sys.argv[1] if len(sys.argv) > 1 else "--help"
    if word in ("-V", "--version"):
        print(f"faultline {__version__}")
    elif word in COMMANDS:
        load_env()          # before the program is loaded, because some of its settings are read then
        sys.argv = [f"faultline {word}", *sys.argv[2:]]
        importlib.import_module(COMMANDS[word][0]).main()
    else:
        print("Usage: faultline COMMAND. More about one: faultline COMMAND --help\n")
        print("\n".join(f"  {name:<14} {what}" for name, (_, what) in COMMANDS.items()))
        sys.exit(0 if word in ("-h", "--help") else f"\nThere is no command {word}")


if __name__ == "__main__":
    main()
