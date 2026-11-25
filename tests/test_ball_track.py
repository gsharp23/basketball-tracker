"""The ball track on made-up paths: gaps are filled along a straight line, long gaps split the track, an elbow
seen once is thrown out, a frame with the ball and an elbow keeps the ball, smoothing takes the jitter out, and
a ball dropping through a hoop box becomes one shot proposal (made when it comes out at the bottom).
Run:  python -m pytest -q tests     or     python -m unittest discover tests"""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import ball_track  # noqa: E402


def straight(frames, start=(100.0, 500.0), speed=(20.0, -5.0), conf=0.8):
    """Detections of a ball moving in a straight line at a constant speed, at the given frames."""
    return [(frame, start[0] + speed[0] * frame, start[1] + speed[1] * frame, conf) for frame in frames]


def by_frame(track):
    return {point["frame"]: point for point in track}


class FillTests(unittest.TestCase):
    def test_every_third_frame_is_filled_to_every_frame_on_the_line(self):
        track = ball_track.fill_track(straight(range(0, 31, 3)), smooth=False)
        self.assertEqual([point["frame"] for point in track], list(range(0, 31)))
        for point in track:
            self.assertAlmostEqual(point["x"], 100 + 20 * point["frame"], delta=0.11)
            self.assertAlmostEqual(point["y"], 500 - 5 * point["frame"], delta=0.11)
        self.assertEqual([point["seen"] for point in track[:4]], [True, False, False, True])
        self.assertEqual(track[1]["conf"], 0.0)
        self.assertTrue(all(point["segment"] == 0 for point in track))

    def test_step_keeps_the_output_on_the_frames_looked_at(self):
        detections = straight([0, 3, 6, 15, 18])                 # the ball missed on frames 9 and 12
        track = ball_track.fill_track(detections, step=3, smooth=False)
        self.assertEqual([point["frame"] for point in track], [0, 3, 6, 9, 12, 15, 18])
        self.assertEqual([point["seen"] for point in track], [True, True, True, False, False, True, True])

    def test_a_gap_longer_than_max_gap_splits_the_track(self):
        detections = straight([0, 3, 6]) + straight([40, 43, 46])
        track = ball_track.fill_track(detections, max_gap=15, smooth=False)
        frames = [point["frame"] for point in track]
        self.assertEqual(frames, list(range(0, 7)) + list(range(40, 47)))
        self.assertEqual({point["segment"] for point in track if point["frame"] < 10}, {0})
        self.assertEqual({point["segment"] for point in track if point["frame"] >= 40}, {1})

    def test_smoothing_keeps_the_line_and_takes_out_jitter(self):
        frames = list(range(0, 90, 3))
        clean = straight(frames)
        spin = np.random.default_rng(7)
        noisy = [(frame, x + spin.normal(0, 6), y + spin.normal(0, 6), conf) for frame, x, y, conf in clean]
        raw = by_frame(ball_track.fill_track(noisy, smooth=False))
        smooth = by_frame(ball_track.fill_track(noisy, smooth=True))
        truth = {frame: (x, y) for frame, x, y, _ in clean}

        def error(track):
            return math.sqrt(np.mean([(track[f]["x"] - truth[f][0]) ** 2 + (track[f]["y"] - truth[f][1]) ** 2 for f in frames]))

        self.assertLess(error(smooth), 0.7 * error(raw))
        # a perfectly straight path is left as it is, and the speed is read off it
        exact = ball_track.fill_track(clean, smooth=True)
        for point in exact:
            self.assertAlmostEqual(point["x"], 100 + 20 * point["frame"], delta=0.5)
            self.assertAlmostEqual(point["vx"], 20.0, delta=0.5)
            self.assertAlmostEqual(point["vy"], -5.0, delta=0.5)

    def test_nothing_in_nothing_out(self):
        self.assertEqual(ball_track.fill_track([]), [])
        # a thing seen only once is not a track (an elbow, usually)
        self.assertEqual(ball_track.fill_track([(10, 300.0, 300.0, 0.9)]), [])

    def test_dicts_are_accepted_too(self):
        detections = [{"frame": f, "x": x, "y": y, "conf": c} for f, x, y, c in straight([0, 3])]
        self.assertEqual(len(ball_track.fill_track(detections, smooth=False)), 4)


class OutlierTests(unittest.TestCase):
    def test_an_elbow_seen_once_is_thrown_out(self):
        detections = straight(range(0, 31, 3))
        detections.insert(5, (13, 900.0, 900.0, 0.95))          # far from the line, surer than the ball
        track = by_frame(ball_track.fill_track(detections, smooth=False))
        self.assertAlmostEqual(track[13]["x"], 100 + 20 * 13, delta=0.11)
        self.assertEqual(ball_track.rejected_detections(detections), [(13, 900.0, 900.0, 0.95)])

    def test_the_ball_wins_over_an_elbow_in_the_same_frame(self):
        detections = straight(range(0, 31, 3), conf=0.4)
        for frame in (12, 15, 18):                              # an elbow three times, surer than the ball, but elsewhere
            detections.append((frame, 1500.0, 200.0 + frame, 0.9))
        track = by_frame(ball_track.fill_track(detections, smooth=False))
        for frame in (12, 15, 18):
            self.assertAlmostEqual(track[frame]["x"], 100 + 20 * frame, delta=0.11)
        rejected = ball_track.rejected_detections(detections)
        self.assertEqual(sorted(frame for frame, *_ in rejected), [12, 15, 18])

    def test_a_jump_faster_than_the_ball_can_move_starts_no_link(self):
        # the ball at one speed, then a detection 600 px away on the very next frame: not the same thing
        detections = straight([0, 3, 6]) + [(7, 2000.0, 100.0, 0.9)]
        self.assertEqual(ball_track.rejected_detections(detections), [(7, 2000.0, 100.0, 0.9)])


class TracksFileTests(unittest.TestCase):
    def test_ball_boxes_become_detections(self):
        tracks = {"frames": [{"frame": 0, "ball": [{"bbox": [10.0, 20.0, 30.0, 40.0], "conf": 0.5}]},
                             {"frame": 3, "ball": []},
                             {"frame": 6, "ball": [{"bbox": [50.0, 60.0, 70.0, 80.0], "conf": 0.7},
                                                   {"bbox": [0.0, 0.0, 10.0, 10.0], "conf": 0.3}]}]}
        self.assertEqual(ball_track.detections_from_tracks(tracks),
                         [(0, 20.0, 30.0, 0.5), (6, 60.0, 70.0, 0.7), (6, 5.0, 5.0, 0.3)])


def arc(frames, start, end, top=120.0):
    """Detections of a ball thrown from start to end (pixels), reaching `top` pixels above the straight line halfway.
    Picture y grows downward, so the arc's top is the smallest y."""
    first, last = frames[0], frames[-1]
    found = []
    for frame in frames:
        share = (frame - first) / (last - first)
        x = start[0] + share * (end[0] - start[0])
        y = start[1] + share * (end[1] - start[1]) - top * 4 * share * (1 - share)
        found.append((frame, x, y, 0.7))
    return found


class ShotTests(unittest.TestCase):
    # a rim 60 px wide: the box reaches 15 px past each end, 36 px above the rim and 72 px below it
    RIM = [[1000.0, 300.0], [1060.0, 300.0]]
    HOOPS = ball_track.hoop_boxes_from_rims({"left": RIM, "right": None})

    def test_hoop_box_from_the_rim(self):
        self.assertEqual(self.HOOPS["left"], (985.0, 264.0, 1075.0, 372.0))
        self.assertNotIn("right", self.HOOPS)
        self.assertIsNone(ball_track.hoop_box_from_rim(None))

    def test_a_made_shot_is_proposed_once_with_the_arc_start(self):
        # thrown from (600, 700) on frame 0, through the rim's middle on frame 30, then down through the net
        flight = arc(range(0, 31, 3), (600.0, 700.0), (1030.0, 300.0), top=250.0)
        through_net = [(33, 1030.0, 340.0, 0.7), (36, 1030.0, 400.0, 0.7), (39, 1030.0, 460.0, 0.7)]
        track = ball_track.fill_track(flight + through_net, smooth=False)
        proposals = ball_track.propose_shots(track, self.HOOPS)
        self.assertEqual(len(proposals), 1)
        shot = proposals[0]
        self.assertEqual(shot["end"], "left")
        self.assertIs(shot["made"], True)
        self.assertLess(shot["frame"], shot["through_frame"])
        self.assertTrue(260 <= shot["y"] <= 372 and 985 <= shot["x"] <= 1075)
        # the frame to jump to is the top of the arc (the ball started coming down), not the release
        tops = min(track, key=lambda point: point["y"])
        self.assertEqual(shot["frame"], tops["frame"])
        self.assertGreater(shot["confidence"], 0.3)

    def test_a_rim_out_is_proposed_as_missed(self):
        flight = arc(range(0, 31, 3), (600.0, 700.0), (1030.0, 300.0), top=250.0)
        back_up = [(33, 1040.0, 270.0, 0.7), (36, 1055.0, 230.0, 0.7), (39, 1070.0, 200.0, 0.7)]
        proposals = ball_track.propose_shots(ball_track.fill_track(flight + back_up, smooth=False), self.HOOPS)
        self.assertEqual(len(proposals), 1)
        self.assertIs(proposals[0]["made"], False)

    def test_losing_the_ball_in_the_hoop_is_unknown(self):
        flight = arc(range(0, 31, 3), (600.0, 700.0), (1030.0, 300.0), top=250.0)
        proposals = ball_track.propose_shots(ball_track.fill_track(flight, smooth=False), self.HOOPS)
        self.assertEqual(len(proposals), 1)
        self.assertIsNone(proposals[0]["made"])

    def test_a_pass_beside_the_hoop_is_not_a_shot(self):
        # the ball flies past 200 px left of the rim, at rim height: never inside the hoop box
        flight = arc(range(0, 31, 3), (600.0, 700.0), (800.0, 300.0), top=250.0)
        self.assertEqual(ball_track.propose_shots(ball_track.fill_track(flight, smooth=False), self.HOOPS), [])

    def test_a_ball_coming_up_through_the_box_is_not_a_shot(self):
        # a rebound tapped straight up from under the rim
        up = [(frame, 1030.0, 420.0 - 10 * frame, 0.7) for frame in range(0, 31, 3)]
        self.assertEqual(ball_track.propose_shots(ball_track.fill_track(up, smooth=False), self.HOOPS), [])

    def test_hoops_may_move_with_the_camera(self):
        # the picture pans 5 px a frame to the left, so the hoop box moves with it
        def hoops_at(frame):
            shift = -5.0 * frame
            return ball_track.hoop_boxes_from_rims({"left": [[1000.0 + shift, 300.0], [1060.0 + shift, 300.0]]})

        flight = arc(range(0, 31, 3), (600.0, 700.0), (1030.0 - 150.0, 300.0), top=250.0)     # the rim is at x 880 on frame 30
        net = [(33, 1030.0 - 165.0, 340.0, 0.7), (36, 1030.0 - 180.0, 400.0, 0.7)]
        proposals = ball_track.propose_shots(ball_track.fill_track(flight + net, smooth=False), hoops_at)
        self.assertEqual(len(proposals), 1)
        self.assertIs(proposals[0]["made"], True)

    def test_two_entries_close_together_are_one_shot(self):
        # the ball drops in on frame 30, then (an impossible second entry 15 frames on, from a wobble) must not count twice
        flight = arc(range(0, 31, 3), (600.0, 700.0), (1030.0, 300.0), top=250.0)
        wobble = [(33, 1030.0, 400.0, 0.7), (36, 1030.0, 250.0, 0.7), (39, 1030.0, 200.0, 0.7), (42, 1030.0, 280.0, 0.7),
                  (45, 1030.0, 400.0, 0.7)]
        proposals = ball_track.propose_shots(ball_track.fill_track(flight + wobble, smooth=False), self.HOOPS)
        self.assertEqual(len(proposals), 1)


if __name__ == "__main__":
    unittest.main()
