"""Isolated entry point for numerical passes and offline review generation."""
import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("solve", "report"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("step", type=int)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()

    # -I excludes the working directory and environment from the module path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from live.nyirusu.naac.jobs import load, save
    from live.nyirusu.naac.worker import run

    folder = args.folder.resolve()
    config = load(folder / "Run.json")
    if not 0 <= args.step <= config["iterations"]:
        raise ValueError("迭代轮次超出任务范围")
    if args.task == "solve":
        run(folder, args.step, stream=args.stream)
        return
    from live.nyirusu.naac.review import publish

    def progress(phase, done, total):
        save(folder / "Worker.json",
             dict(step=args.step, phase=phase, done=done, total=total))

    publish(folder, args.step, progress=progress)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="replace")
    main()
