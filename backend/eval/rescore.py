"""Re-score saved raw runs with the current scoring code: python eval/rescore.py <tag> [<tag2> ...]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_eval import EVAL, markdown, score  # noqa: E402

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    scores = []
    tags = sys.argv[1:]
    for tag in tags:
        for raw_path in sorted((EVAL / "results" / tag).glob("*.raw.json")):
            ds = raw_path.name.replace(".raw.json", "")
            labels = json.loads((EVAL / "datasets" / ds / "labels.json").read_text(encoding="utf-8"))
            scores.append(score(json.loads(raw_path.read_text(encoding="utf-8")), labels))
    scores.sort(key=lambda s: s["dataset"])
    out = EVAL / "results" / tags[0]
    (out / "scores_rescored.json").write_text(json.dumps(scores, indent=1, default=str), encoding="utf-8")
    (out / "report_rescored.md").write_text(markdown(scores, "+".join(tags)), encoding="utf-8")
    print(markdown(scores, "+".join(tags)))
