import queue
import threading

import pytest

from llm_commander_web.hub import LOG_LENGTH, QUEUE_SIZE, Hub

PLACES = [{"name": "kitchen", "x": 1.6, "y": 0.55, "aliases": []}]


def drain(sub):
    """Everything queued for ``sub``; ends with ``None`` if its stream has ended."""
    events = []
    while True:
        try:
            event = sub.get(timeout=0)
        except queue.Empty:
            return events
        events.append(event)
        if event is None:
            return events


class TestSnapshot:
    def test_starts_empty_with_the_places(self):
        snap = Hub(PLACES).snapshot()
        assert snap == {"map": None, "places": PLACES, "pose": None, "path": [], "ready": False, "log": []}

    def test_reflects_updates(self):
        hub = Hub(PLACES)
        hub.set_map(4, 3, 0.05, (-1.0, -2.0), b"png", crop=[0, 0, 2, 2])
        hub.set_pose(1.0, 2.0, 0.5)
        hub.set_path([[0, 0], [1, 1]])
        hub.set_ready(True)
        hub.log("command", id=1, text="go to the kitchen")
        snap = hub.snapshot()
        assert snap["map"] == {"width": 4, "height": 3, "resolution": 0.05, "origin": [-1.0, -2.0],
                               "version": 1, "crop": [0, 0, 2, 2]}
        assert snap["pose"] == {"x": 1.0, "y": 2.0, "yaw": 0.5}
        assert snap["path"] == [[0, 0], [1, 1]]
        assert snap["ready"] is True
        assert snap["log"] == [{"kind": "command", "id": 1, "text": "go to the kitchen"}]

    def test_snapshot_is_a_copy(self):
        hub = Hub(PLACES)
        hub.set_pose(1.0, 2.0, 0.0)
        hub.snapshot()["pose"]["x"] = 99
        hub.snapshot()["places"][0]["name"] = "changed"
        assert hub.snapshot()["pose"]["x"] == 1.0
        assert hub.snapshot()["places"][0]["name"] == "kitchen"

    def test_map_version_counts_up_and_crop_defaults_to_whole_map(self):
        hub = Hub()
        hub.set_map(4, 3, 0.05, (0, 0), b"a")
        hub.set_map(4, 3, 0.05, (0, 0), b"b")
        assert hub.map_png() == (b"b", 2)
        assert hub.snapshot()["map"]["crop"] == [0, 0, 4, 3]

    def test_log_keeps_only_the_latest(self):
        hub = Hub()
        for i in range(LOG_LENGTH + 5):
            hub.log("say", text=str(i))
        log = hub.snapshot()["log"]
        assert len(log) == LOG_LENGTH
        assert log[-1]["text"] == str(LOG_LENGTH + 4)

    def test_unknown_log_kind_is_a_bug(self):
        with pytest.raises(ValueError):
            Hub().log("pose", x=1)


class TestSubscriptions:
    def test_first_event_is_a_snapshot_then_live_events(self):
        hub = Hub(PLACES)
        hub.set_ready(True)
        sub = hub.subscribe()
        hub.set_pose(1.0, 2.0, 0.0)
        hub.log("say", text="hello")
        kinds = [(e.kind, e.data) for e in drain(sub)]
        assert kinds[0][0] == "snapshot" and kinds[0][1]["ready"] is True
        assert kinds[1:] == [("pose", {"x": 1.0, "y": 2.0, "yaw": 0.0}), ("say", {"text": "hello"})]

    def test_ready_is_only_sent_when_it_changes(self):
        hub = Hub()
        sub = hub.subscribe()
        hub.set_ready(False)
        hub.set_ready(True)
        hub.set_ready(True)
        assert [e.kind for e in drain(sub)] == ["snapshot", "ready"]

    def test_every_subscriber_gets_every_event(self):
        hub = Hub()
        a, b = hub.subscribe(), hub.subscribe()
        hub.log("say", text="hi")
        assert [e.kind for e in drain(a)] == [e.kind for e in drain(b)] == ["snapshot", "say"]

    def test_closed_subscription_stops_receiving(self):
        hub = Hub()
        sub = hub.subscribe()
        sub.close()
        hub.log("say", text="hi")
        assert hub.subscriber_count == 0
        events = drain(sub)
        assert events[0].kind == "snapshot" and events[1:] == [None]

    def test_a_slow_subscriber_is_dropped_not_waited_for(self):
        hub = Hub()
        slow, fast = hub.subscribe(), hub.subscribe()
        for i in range(QUEUE_SIZE + 10):
            hub.set_pose(float(i), 0.0, 0.0)
            drain(fast)
        assert slow.closed and not fast.closed
        assert hub.subscriber_count == 1
        events = drain(slow)
        assert events[-1] is None  # end of stream, so its HTTP handler finishes
        # nothing it had received is lost or reordered: the snapshot, then poses 0, 1, 2...
        poses = [e.data["x"] for e in events[1:-1]]
        assert events[0].kind == "snapshot" and poses == [float(i) for i in range(len(poses))]
        assert len(poses) == QUEUE_SIZE - 1

    def test_close_ends_every_stream(self):
        hub = Hub()
        sub = hub.subscribe()
        hub.close()
        assert drain(sub)[-1] is None
        assert hub.subscriber_count == 0

    def test_snapshot_and_subscription_are_atomic(self):
        """No event may be lost between the snapshot and the first live event."""
        hub = Hub()
        stop = threading.Event()

        def writer():
            i = 0
            while not stop.is_set():
                i += 1
                hub.log("say", text=str(i))

        thread = threading.Thread(target=writer)
        thread.start()
        try:
            for _ in range(50):
                sub = hub.subscribe()
                events = []
                while len(events) < 5:
                    events.append(sub.get(timeout=2))
                sub.close()
                snap_log = events[0].data["log"]
                if snap_log:
                    last = int(snap_log[-1]["text"])
                    assert int(events[1].data["text"]) == last + 1
        finally:
            stop.set()
            thread.join()
