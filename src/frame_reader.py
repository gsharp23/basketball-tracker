"""Read chosen frames of a video in a background thread, so the reading does not hold up the work on them.

    for index, picture in frame_reader.read(path, wanted, last):
        ...

The top-down video walks through the whole game video and uses every 3rd frame. Unpacking the frames used to
happen in between the drawing, on the same CPU core. Here a second thread unpacks the frames ahead (OpenCV lets
other Python code run while it works), so on Colab's two cores the reading and the drawing go on at the same time.
The frames come out in order, exactly the ones asked for.

What is read is the same as before: the video is stepped through from its first frame with grab(), which only
steps; retrieve() makes the picture, only for the frames in `wanted`. Reading stops at the first frame that cannot
be stepped to, whatever the file claims its length is. A wanted frame that was stepped to but could not be made
into a picture comes out as (index, None).
"""
import queue
import threading

import cv2

AHEAD = 12          # how many pictures may wait to be used (1080p: about 6 MB each)
_END = object()


def read(path, wanted, last=None, ahead=AHEAD):
    """Yield (frame number, picture or None) for each frame number in `wanted` (a set), in order, up to `last`
    (default: the biggest wanted number)."""
    wanted = set(wanted)
    if not wanted:
        return
    last = max(wanted) if last is None else last
    waiting = queue.Queue(maxsize=max(1, ahead))
    stop = threading.Event()

    def put(item):
        while not stop.is_set():
            try:
                waiting.put(item, timeout=0.2)
                return True
            except queue.Full:
                continue
        return False

    def work():
        capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
        try:
            index = -1
            while index < last and not stop.is_set() and capture.grab():
                index += 1
                if index in wanted:
                    ok, picture = capture.retrieve()
                    if not put((index, picture if ok else None)):
                        return
        except BaseException as error:      # noqa: BLE001  handed to the reader, who raises it
            put(error)
        finally:
            capture.release()
            put(_END)

    thread = threading.Thread(target=work, daemon=True, name="frame-reader")
    thread.start()
    try:
        while True:
            item = waiting.get()
            if item is _END:
                return
            if isinstance(item, BaseException):
                raise item
            yield item
    finally:
        stop.set()
        thread.join(timeout=5)
