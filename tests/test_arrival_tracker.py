from arrival_tracker import ArrivalTracker, Move


def spots(res):
    return [(r.plate, r.spot) for r in res]


def test_안내대로_세우면_그대로():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0)
    r = t.on_occupied("P1", 5)
    assert spots(r) == [("A", "P1")] and r[0].as_guided and t.pending == {}


def test_한_대가_다른_칸에_세우면_그_칸으로_추정():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0)
    r = t.on_occupied("P3", 5)
    assert spots(r) == [("A", "P3")] and not r[0].as_guided


def test_주차_전인_차가_없으면_추정하지_않는다():
    t = ArrivalTracker()
    assert t.on_occupied("P2", 5) == []
    t.on_enter("A", "P1", 10)
    assert spots(t.on_occupied("P1", 12)) == [("A", "P1")]   # 앞의 P2가 남아 영향을 주지 않음


def test_두_대_중_한_대가_확정되면_남은_한_대도_정해진다():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0); t.on_enter("B", "P2", 1)
    assert t.on_occupied("P3", 5) == []                     # 아직 누구인지 모름
    assert spots(t.on_occupied("P2", 6)) == [("B", "P2"), ("A", "P3")]


def test_두_대가_모두_엉뚱한_칸이면_후보만():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0); t.on_enter("B", "P2", 1)
    t.on_occupied("P3", 5)
    r = t.on_occupied("P4", 6)
    assert spots(r) == [("A", None), ("B", None)] and r[0].candidates == ["P3", "P4"]


def test_잠깐_섰다_떠난_칸은_후보에서_빠진다():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0); t.on_enter("B", "P2", 1)
    t.on_occupied("P3", 5); t.on_vacated("P3", 6)
    assert spots(t.on_occupied("P1", 8)) == [("A", "P1")]
    assert spots(t.on_occupied("P2", 9)) == [("B", "P2")]


def test_오래_주차하지_않은_차와_출차한_차는_대상에서_빠진다():
    t = ArrivalTracker(timeout=180)
    t.on_enter("A", "P1", 0)
    assert t.on_occupied("P3", 500) == []
    t.on_enter("B", "P1", 600); t.on_exit("B")
    assert t.on_occupied("P2", 610) == []


def test_자리_옮김_추정():
    t = ArrivalTracker(move_window=15)
    t.on_vacated("P1", 100)
    assert t.on_occupied("P2", 105) == [Move("P1", "P2")]
    assert t.on_occupied("P3", 106) == []                   # 같은 비움을 두 번 쓰지 않는다


def test_자리_옮김으로_보지_않는_경우():
    t = ArrivalTracker(move_window=15)
    t.on_vacated("P1", 100)
    assert t.on_occupied("P2", 120) == []                   # 너무 늦음
    t.on_vacated("P1", 200)
    assert t.on_occupied("P1", 203) == []                   # 같은 칸에 다시 섬
    assert t.on_occupied("P2", 204) == []
    t.on_vacated("P1", 300); t.on_exit("A", "P1")           # 출차로 설명된 비움
    assert t.on_occupied("P2", 305) == []
    t.on_vacated("P1", 400); t.on_vacated("P3", 401)        # 두 칸이 꺼져 누구인지 모름
    assert t.on_occupied("P2", 405) == []


def test_주차_전인_차가_있으면_새로_온_차로_본다():
    t = ArrivalTracker()
    t.on_enter("A", "P1", 0)
    t.on_vacated("P2", 3)
    assert spots(t.on_occupied("P3", 5)) == [("A", "P3")]
