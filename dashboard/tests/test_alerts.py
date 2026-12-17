from dg import alerts, allocation, effects


class S:
    def __init__(self, payload=None, code=200):
        self.calls, self.payload, self.code = [], payload or {}, code

    def get(self, url, timeout):
        self.calls.append(("get", url)); return R(self.payload, self.code)

    def post(self, url, data, timeout):
        self.calls.append(("post", url, data)); return R({"ok": True}, self.code)


class R:
    def __init__(self, j, code):
        self._j, self.status_code, self.content = j, code, b"x"

    def json(self):
        return self._j

    def raise_for_status(self):
        pass


def test_find_chat_and_send():
    s = S({"result": [{"message": {"chat": {"id": 42}}}]})
    assert alerts.find_chat_id("T", session=s) == "42"
    assert alerts.find_chat_id("T", session=S({"result": []})) is None
    alerts.send("T", "42", "hi", session=s)
    assert s.calls[-1][0] == "post" and "sendMessage" in s.calls[-1][1] and s.calls[-1][2]["chat_id"] == "42"


def test_message_and_storage(tmp_path):
    steps, ch = allocation.run(allocation.scenario("deterioration"))
    info = effects.replay_point(steps, ch[0]["trade"])
    m = alerts.health_message(info, ch[0]["trade"], "SIMULATED replay")
    assert "Watch" in m and "70%" in m and "never trades" in m
    p = tmp_path / "t.json"; alerts.save(str(p), "tok", 5)
    assert alerts.load(str(p)) == ("tok", "5")
