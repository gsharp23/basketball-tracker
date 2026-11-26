"""The detection score: how well the model's boxes match the boxes the coach confirmed, on the same pictures.

Pure arithmetic, no files and no model (model_score.py scores a dataset version by running YOLO's own validation
on a zip; this module gives the same numbers for a handful of pictures whose truth the coach just confirmed, and
its answer has the same shape: "map50", "per_class"). Used by detection_check.py for the per-game score.

    score_frames(frames, classes)  ->  {"map50": 0.71, "precision": 0.9, "recall": 0.8, "frames": 40,
                                        "per_class": {"Ball": {"ap50", "precision", "recall", "truth", "predicted", "tp", "fp", "fn"}, ...},
                                        "truth": 312, "predicted": 300, "tp": 280, "fp": 20, "fn": 32}
        frames   [(model boxes, confirmed boxes)], one pair per picture; a box is {"cls", "cx", "cy", "w", "h", "conf"}
                 (the editor's shape; a confirmed box needs no conf)
        classes  the class names, in order

The rules, the usual ones for mAP50:
  - a model box matches a confirmed box of the SAME class when their IoU (overlap over union) is at least 0.5;
  - in each picture the model's boxes are taken most-confident first, and each takes the unmatched confirmed box it
    overlaps most (greedy matching); a box with no match is a false positive, a confirmed box nobody took is a miss;
  - AP50 of a class is the area under its precision-recall curve over every model box of that class, sorted by
    confidence (precision made monotone first, the all-point method);
  - the overall mAP50 is the mean AP50 of the classes that have at least one confirmed box; a class with none is
    reported with ap50 None and left out of the mean (its false positives still count in precision);
  - precision and recall are over every box (tp / predicted, tp / truth), per class and overall.
"""

IOU_MIN = 0.5


def edges(box):
    """(x1, y1, x2, y2) of a centre-and-size box."""
    return (box["cx"] - box["w"] / 2, box["cy"] - box["h"] / 2, box["cx"] + box["w"] / 2, box["cy"] + box["h"] / 2)


def iou(a, b):
    """Overlap over union of two boxes, 0 when they do not touch."""
    ax1, ay1, ax2, ay2 = edges(a)
    bx1, by1, bx2, by2 = edges(b)
    width = min(ax2, bx2) - max(ax1, bx1)
    height = min(ay2, by2) - max(ay1, by1)
    if width <= 0 or height <= 0:
        return 0.0
    inter = width * height
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def conf_of(box):
    conf = box.get("conf")
    return float(conf) if isinstance(conf, (int, float)) else 1.0


def match_frame(predicted, truth, iou_min=IOU_MIN):
    """Match one picture's model boxes to its confirmed boxes, class by class, most confident first.

    Returns [(confidence, class, hit)] for every model box (hit = it matched a confirmed box of its class) and
    {class: number of confirmed boxes}.
    """
    taken = set()
    hits = []
    for index in sorted(range(len(predicted)), key=lambda i: -conf_of(predicted[i])):
        box = predicted[index]
        best, best_overlap = None, 0.0
        for number, other in enumerate(truth):
            if number in taken or other["cls"] != box["cls"]:
                continue
            overlap = iou(box, other)
            if overlap >= iou_min and overlap > best_overlap:
                best, best_overlap = number, overlap
        if best is not None:
            taken.add(best)
        hits.append((conf_of(box), box["cls"], best is not None))
    counts = {}
    for other in truth:
        counts[other["cls"]] = counts.get(other["cls"], 0) + 1
    return hits, counts


def average_precision(hits, truth_count):
    """AP50 of one class from its model boxes [(confidence, hit)] over every picture and the number of confirmed boxes.

    None when there is no confirmed box to find (nothing to be right about); 0.0 when there are some and no
    model box found any.
    """
    if not truth_count:
        return None
    if not hits:
        return 0.0
    ordered = sorted(hits, key=lambda pair: -pair[0])
    precisions, recalls = [], []
    tp = fp = 0
    for _, hit in ordered:
        if hit:
            tp += 1
        else:
            fp += 1
        precisions.append(tp / (tp + fp))
        recalls.append(tp / truth_count)
    # The all-point method: precision at each recall is the best precision at that recall or any higher one.
    for index in range(len(precisions) - 2, -1, -1):
        precisions[index] = max(precisions[index], precisions[index + 1])
    area, last_recall = 0.0, 0.0
    for precision, recall in zip(precisions, recalls):
        area += precision * (recall - last_recall)
        last_recall = recall
    return round(area, 4)


def ratio(part, whole):
    return round(part / whole, 4) if whole else None


def score_frames(frames, classes):
    """The score of the model's boxes against the confirmed boxes over every picture (see the module docstring)."""
    hits_by_class = {name: [] for name in classes}
    truth_by_class = {name: 0 for name in classes}
    for predicted, truth in frames:
        hits, counts = match_frame(predicted, truth)
        for conf, cls, hit in hits:
            if cls in hits_by_class:
                hits_by_class[cls].append((conf, hit))
        for cls, count in counts.items():
            if cls in truth_by_class:
                truth_by_class[cls] += count
    per_class = {}
    for name in classes:
        hits, truth = hits_by_class[name], truth_by_class[name]
        tp = sum(1 for _, hit in hits if hit)
        fp = len(hits) - tp
        per_class[name] = {"ap50": average_precision(hits, truth), "precision": ratio(tp, len(hits)), "recall": ratio(tp, truth),
                           "truth": truth, "predicted": len(hits), "tp": tp, "fp": fp, "fn": truth - tp}
    scored = [row["ap50"] for row in per_class.values() if row["ap50"] is not None]
    tp = sum(row["tp"] for row in per_class.values())
    fp = sum(row["fp"] for row in per_class.values())
    truth = sum(row["truth"] for row in per_class.values())
    return {"map50": round(sum(scored) / len(scored), 4) if scored else None, "per_class": per_class,
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, truth), "frames": len(frames),
            "truth": truth, "predicted": tp + fp, "tp": tp, "fp": fp, "fn": truth - tp}
