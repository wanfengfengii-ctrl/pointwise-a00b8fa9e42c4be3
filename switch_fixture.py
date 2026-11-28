import json
from pathlib import Path

from tests.support import GuideFixture


SAMPLE_PATH = Path(__file__).with_name("samples") / "switch.json"


def legacy_draft(draft):
    menus = {}
    for menu_id, routes in draft["menus"].items():
        menus[menu_id] = [
            {name: route[name] for name in ("key", "revision_id", "next_menu")}
            for route in routes
        ]
    return {"root": draft["root"], "menus": menus}


def main():
    sample = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    with GuideFixture() as guide:
        guide.install()
        for recording in sample["recordings"]:
            guide.checked("POST", "/recordings", recording, status=201)
        actual = {}
        for label, tick, digits in (("old", 12, "27"), ("new", 12, "2")):
            edition = f"ferry-switch-{label}"
            draft_path = f"/drafts/{edition}"
            guide.checked("POST", draft_path, legacy_draft(sample[label]))
            guide.checked("POST", draft_path + "/publish", {"edition_id": edition}, status=201)
            guide.checked("POST", "/calls", {
                "call_id": label, "edition_id": edition, "tick": 10,
            }, status=201)
            keys_path = f"/calls/{label}/keys"
            pending = guide.checked("POST", keys_path, {
                "request_id": "prefix", "tick": 11, "digits": "1",
            })
            if pending["window"]["deadline"] != 14 or pending["window"]["prefix"] != "1":
                raise AssertionError(pending)
            guide.checked("POST", keys_path, {
                "request_id": "batch", "tick": tick, "digits": digits,
            })
            history = guide.checked("GET", f"/calls/{label}/history")["airings"]
            actual[label] = [
                [row["edition_id"], row["key"], row["revision_id"], row["announced_menu"]]
                for row in history if row["kind"] == "recording"
            ]
        expected = {
            "old": [["ferry-switch-old", "12", "z-boat", "ferry"],
                    ["ferry-switch-old", "7", "a-hall", "root"]],
            "new": [["ferry-switch-new", "12", "hours-guide", "root"]],
        }
        if actual != expected:
            raise AssertionError({"expected": expected, "actual": actual})
        print(json.dumps(actual, ensure_ascii=False))


if __name__ == "__main__":
    main()
