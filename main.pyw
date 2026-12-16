if __name__ == "__main__":
    import multiprocessing
    import sys
    from pathlib import Path

    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["--kokoro-worker"]:
        from voice_claw.kokoro_worker import run

        raise SystemExit(run(Path(sys.argv[2])))
    from voice_claw.app import run

    raise SystemExit(run())
