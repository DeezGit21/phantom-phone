"""Tests for protocol models: Action constructors and UiTree round-trip."""
from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, Element, PhoneEvent, UiTree


def test_action_constructors():
    assert Action.tap(5, 6) == Action("tap", {"x": 5, "y": 6})
    assert Action.swipe(1, 2, 3, 4) == Action("swipe", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "ms": 300})
    assert Action.text("hi") == Action("text", {"text": "hi"})
    assert Action.key("BACK") == Action("key", {"code": "BACK"})
    assert Action.launch("com.yt") == Action("launch", {"package": "com.yt"})


def test_action_roundtrip():
    a = Action.swipe(1, 2, 3, 4, ms=120)
    assert Action.from_dict(a.to_dict()) == a


def test_provider_is_abstract():
    try:
        PhoneProvider()  # type: ignore[abstract]
        raised = False
    except TypeError:
        raised = True
    assert raised, "PhoneProvider must not be instantiable"


def test_uitree_roundtrip():
    tree = UiTree(
        activity="com.x/.MainActivity",
        elements=[Element(id=1, text="OK", bounds=(0, 0, 10, 10), clickable=True)],
    )
    clone = UiTree.from_dict(tree.to_dict())
    assert clone == tree


def test_element_helpers():
    e = Element(id=1, bounds=(0, 0, 100, 50), clickable=True)
    assert e.contains(50, 25)
    assert not e.contains(101, 25)
    assert e.center() == (50, 25)


def test_phone_event_defaults_and_roundtrip():
    ev = PhoneEvent(type="notification", package="com.a", text="hi")
    assert PhoneEvent.from_dict(ev.to_dict()) == ev
