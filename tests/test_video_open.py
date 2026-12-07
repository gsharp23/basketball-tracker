"""Videos are opened with FFMPEG only. Without it, OpenCV tries a video it cannot open (on Windows: one still being
copied to the clips folder) as a picture too, and prints a "cv::findDecoder imread_(...)" warning each time.
Run:  python -m pytest -q tests/test_video_open.py
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def test_every_video_is_opened_with_ffmpeg_only():
    loose = []
    for path in sorted(SRC.glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"cv2\.VideoCapture\(", line) and "cv2.CAP_FFMPEG" not in line:
                loose.append(f"{path.name}:{number}")
    assert not loose, "open these videos with cv2.CAP_FFMPEG: " + ", ".join(loose)


def test_the_picture_job_lets_the_heavy_lock_go_with_release():
    # locks.Held has release(), not close(): close() ended the picture-taking job with an AttributeError
    assert "lock.close()" not in (SRC / "training_data.py").read_text(encoding="utf-8")
