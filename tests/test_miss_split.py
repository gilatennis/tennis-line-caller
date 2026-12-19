from linecaller.tools.miss_split import bucket


def s(**kw):
    base = {"full": False, "track": [], "seed": [], "seeds_all": [], "others": False}
    return {**base, **kw}


def test_buckets_follow_what_was_searched():
    assert bucket(s(full=True), 100, 100, 384) == "full, not detected"
    assert bucket(s(track=[(110, 110)]), 100, 100, 384) == "track crop, not detected"
    assert bucket(s(seed=[(110, 110)], seeds_all=[(110, 110, "tri")]), 100, 100, 384) == "seed crop, not detected"
    assert bucket(s(track=[(400, 100)]), 100, 100, 384) == "tracking, crop near ball"
    assert bucket(s(track=[(1000, 600)]), 100, 100, 384) == "tracking another object"
    assert bucket(s(seed=[(1000, 600)], seeds_all=[(1000, 600, "ray")]), 100, 100, 384) == "seeds off the ball (ray)"
    assert bucket(s(seeds_all=[(1000, 600, "tri")]), 100, 100, 384) == "seeds over budget"
    assert bucket(s(others=True), 100, 100, 384) == "others tracking, no seed"
    assert bucket(s(), 100, 100, 384) == "no camera tracking"
