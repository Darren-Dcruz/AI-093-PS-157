from scheduler.models import Event, EventType
from scheduler.timeline import Timeline


def test_timeline_append_extend_and_render():
    timeline = Timeline()
    timeline.append(Event(5, EventType.START, "J01", 1, "pool=ETL"))
    timeline.extend([Event(1445, EventType.FINISH, "J01", 1, "SUCCESS")])
    assert timeline.render() == (
        "TICK | ACTION | JOB | ATTEMPT | REASON\n"
        "00:05 | START | J01 | 1 | pool=ETL\n"
        "24:05 | FINISH | J01 | 1 | SUCCESS\n"
    )
