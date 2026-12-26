"""Failure recovery: the TMS applies a write and the response never arrives."""
import pytest


def confirm_ready(env):
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow morning")
    return cid


@pytest.mark.parametrize("kind", ["lost", "lost500"])
def test_lost_response_is_reconciled_without_second_post(env, kind):
    cid = confirm_ready(env)
    env.tms.faults = [("POST", kind)]
    assert "Done" in env.say(cid, "yes")[0]
    assert len(env.tms.writes) == 1 and len(env.tms.posts) == 1


def test_lost_response_and_failed_read_retries_same_key(env):
    cid = confirm_ready(env)
    env.tms.faults = [("GET", "none"), ("POST", "lost")] + [("GET", "500")] * 5
    env.say(cid, "yes")
    assert len(env.tms.writes) == 1
    assert len({key for _, key in env.tms.posts}) == 1


def test_500_before_apply_then_success(env):
    cid = confirm_ready(env)
    env.tms.faults = [("POST", "500"), ("POST", "429")]
    assert "Done" in env.say(cid, "yes")[0]
    assert len(env.tms.writes) == 1 and len({k for _, k in env.tms.posts}) == 1


def test_unresolvable_write_goes_to_a_human_and_is_never_repeated(env):
    cid = confirm_ready(env)
    env.tms.faults = [("POST", "500")] * 5
    reply = env.say(cid, "yes")[0]
    assert "could not confirm" in reply and env.state(cid) == "human"
    env.say(cid, "yes")
    env.say(cid, "deliver today evening")
    assert len(env.tms.posts) == 5 and env.tms.writes == []


def test_second_slot_for_same_attempt_is_refused(env):
    from app import service
    from app.tms import TMSClient, TMSUncertain
    env.tms.add("AWB300001")

    async def two():
        async with TMSClient("k" * 12, service.store()) as t:
            body = {"date": "2026-12-29", "slot": "morning"}
            assert await t.write("AWB300001", "reattempt", body, scope="n1") == "written"
            assert await t.write("AWB300001", "reattempt", body, scope="n1") == "duplicate"
            with pytest.raises(TMSUncertain):
                await t.write("AWB300001", "reattempt", {**body, "slot": "evening"}, scope="n1")

    env.client.portal.call(two)
    assert len(env.tms.writes) == 1


def test_concurrent_confirmations_write_once(env):
    import asyncio
    from app import service
    cid = confirm_ready(env)

    async def both():
        return await asyncio.gather(service.customer_message(cid, "yes"), service.customer_message(cid, "yes"))

    env.client.portal.call(both)
    assert len(env.tms.writes) == 1


def test_reads_retry(env):
    env.tms.add("AWB400001")
    env.tms.faults = [("GET", "500"), ("GET", "429"), ("GET", "lost")]
    assert env.start("AWB400001")["messages"]


def test_rate_limiter_is_shared_per_tenant(env):
    from app import service
    s = service.store()
    assert all(s.take_slot("t1", 28, 60) == 0 for _ in range(28))
    assert s.take_slot("t1", 28, 60) > 0 and s.take_slot("t2", 28, 60) == 0
