"""Run against the local demo host: python -m examples.workflows.verify."""

import json
from urllib.request import Request, urlopen


def run(path):
    request = Request("http://127.0.0.1:8011/api/workflows/" + path, data=b"{}",
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=16) as response:
        events = [json.loads(line) for line in response]
    assert events[-1]["kind"] == "complete", events
    sent = [e for e in events if e["kind"] == "send"]
    replies = [e for e in events if e["kind"] == "reply"]
    assert sorted(e["requestId"] for e in sent) == sorted(e["requestId"] for e in replies)
    return events, [e["target"] for e in sent]


def main():
    events, targets = run("sequential")
    assert targets == ["intake", "editor", "publisher"]
    assert events[-1]["text"] == "Release note: Improve setup guide."
    for topic in ("fuel", "pace"):
        _, targets = run("coordinator?topic=" + topic)
        assert targets == ["race-engineer", topic + "-analyst"]
    events, targets = run("parallel")
    assert set(targets) == {"race-desk", "fuel-analyst", "pace-analyst"}
    calls = [e for e in events if e.get("sender") == "race-desk"]
    assert [e["kind"] for e in calls] == ["send", "send", "reply", "reply"]
    assert "4 full laps" in events[-1]["text"] and "102.8 seconds" in events[-1]["text"]
    print("Verified sequential handoff, both coordinator routes, and parallel fan-out/join.")


if __name__ == "__main__":
    main()
