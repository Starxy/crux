"""Create the small, fixed-corpus two-arm protocol. No network or third-party packages."""
import argparse
import json
from pathlib import Path


def prepare_example():
    data = json.loads(Path(__file__).with_name("evaluator.json").read_bytes())
    data["initial_methods"] = ["literature", "debate"]
    data["evolution"] = ["out_of_box"]
    data["limits"].update(initial=2, max_ideas=3, max_matches=3, max_assumptions=1,
                          max_calls=48, max_tokens=320000, max_seconds=950,
                          max_matches_per_idea=3, max_sources=4, meta_every=2)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    path = parser.parse_args().destination
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(prepare_example(), f, ensure_ascii=False, indent=2)
        f.write("\n")
