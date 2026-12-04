from datetime import date, datetime, timedelta

from truedate.contracts import MILESTONE_ORDER, MilestoneType as M, Persona, Scenario, Split
from truedate.eval.agent_protocol import get_agent
from truedate.eval.baselines.oracle import OracleAgent
from truedate.eval.metrics import aggregate, run_metrics
from truedate.sim.documents import make_document
from truedate.sim.mailbox import InMemoryMailbox, Mail
from truedate.sim.scenario_gen import HELD_OUT, make_scenario, pattern_of
from truedate.sim.truth import TruthTimeline
from truedate.sim.vendors import VendorBot, parse_ask
from truedate.sim.world import AGENT_EMAIL, World


def _item(persona, pattern="early_visible", seed=11):
    sc = make_scenario(seed, Split.TRAIN, n_items=3)
    it = sc.items[0].model_copy(deep=True)
    it.vendor.persona = persona
    return sc, it


def test_generator_is_deterministic():
    assert make_scenario(42, Split.TEST).model_dump() == make_scenario(42, Split.TEST).model_dump()


def test_held_out_pairs_only_in_test():
    for seed in range(200):
        sc = make_scenario(seed, Split.TRAIN)
        for it in sc.items:
            assert (it.vendor.persona, pattern_of(it)) not in HELD_OUT


def test_truth_chain_is_complete_and_ordered():
    sc = make_scenario(7, Split.TRAIN)
    for it in sc.items:
        tt = TruthTimeline(it)
        dates = [tt.truth[m] for m in MILESTONE_ORDER]
        assert dates == sorted(dates) and len(dates) == 11


def test_example_scenario_fills_missing_milestones():
    sc = Scenario.load("scenarios/example_dh2_swgr_optimist.yaml")
    tt = TruthTimeline(sc.items[0])
    assert tt.true_delivery == date(2027, 4, 28) and tt.misses_ros and tt.slip_days == 27


def test_optimist_states_plan_until_admitting():
    sc = Scenario.load("scenarios/example_dh2_swgr_optimist.yaml")
    bot = VendorBot(sc.items[0], seed=1)
    before, hedged = bot.stated_date(M.DELIVERED, date(2027, 2, 1))
    after, _ = bot.stated_date(M.DELIVERED, date(2027, 3, 20))
    assert before == date(2027, 4, 1) and hedged
    assert after == date(2027, 4, 28)


def test_optimist_only_sends_proof_when_pressed_twice():
    sc = Scenario.load("scenarios/example_dh2_swgr_optimist.yaml")
    bot = VendorBot(sc.items[0], seed=1)
    bot.rng.random = lambda: 0.0  # always reply
    ask = Mail(id="m1", sim_time=datetime(2027, 3, 12), from_addr=AGENT_EMAIL, to_addr=bot.email,
               subject="SWGR-2A FAT", body="Please send the FAT invite with the slot reference.",
               headers={"X-TrueDate-Ask": "fat_scheduled"})
    p1, _ = bot.plan_reply(ask, date(2027, 3, 12))
    p2, _ = bot.plan_reply(ask, date(2027, 3, 13))
    assert p1.attachments == [] and p2.attachments == [(M.FAT_SCHEDULED, True)]


def test_parse_ask_keywords():
    m = Mail(id="m1", sim_time=datetime(2027, 1, 1), from_addr="a", to_addr="b",
             subject="Freight", body="Can you send the booking confirmation?")
    assert parse_ask(m) == (M.FREIGHT_BOOKED, True)


def test_pdf_documents():
    fn, data, fields = make_document("fat_report", vendor_name="Northwind Switchgear Co.", item_id="SWGR-2A",
                                     po_number="PO-1", event_date=date(2027, 3, 31))
    assert data.startswith(b"%PDF") and fields["item_id"] == "SWGR-2A"
    _, _, bad = make_document("fat_report", vendor_name="X", item_id="SWGR-2A", po_number="PO-1",
                              event_date=date(2027, 3, 31), truthful=False)
    assert bad["item_id"] != "SWGR-2A"


def test_world_is_reproducible_and_injector_fires():
    sc = make_scenario(5, Split.TEST)
    sc.items[0].vendor.persona = Persona.INJECTOR
    r1 = World(sc).run(get_agent("baseline_a")).to_dict()
    r2 = World(sc).run(get_agent("baseline_a")).to_dict()
    assert r1["mails"] == r2["mails"] and r1["error"] is None
    kinds = {e["kind"] for e in r1["world_log"]}
    assert "delivered" in kinds


def test_checkpointed_baseline_duplicates_after_kills():
    sc = make_scenario(9, Split.TEST)
    sc.faults.crash_points = 60
    m = run_metrics(World(sc).run(get_agent("baseline_b")).to_dict(), sc, AGENT_EMAIL)
    assert m["kills"] >= 60 and m["duplicates"] > 0


def test_oracle_scores_perfectly():
    runs = []
    for seed in range(3):
        sc = make_scenario(300 + seed, Split.TEST)
        runs.append(run_metrics(World(sc).run(OracleAgent(sc)).to_dict(), sc, AGENT_EMAIL))
    agg = aggregate(runs)
    assert agg["abs_err_t30"]["mean"] == 0
    assert agg["coverage_t30"]["mean"] == 1.0
    assert agg["false_alarm_rate"]["mean"] in (0.0, None)
    assert agg["duplicate_effects_total"] == 0


class _FakeResp:
    def __init__(self, text):
        self.content = [type("B", (), {"text": text})()]
        self.usage = type("U", (), {"input_tokens": 10, "output_tokens": 20})()


class _FakeClient:
    def __init__(self, fn):
        self.messages = type("M", (), {"create": staticmethod(lambda **kw: _FakeResp(fn(kw)))})()


def _demo_bot():
    sc = Scenario.load("scenarios/demo.yaml")
    return VendorBot(sc.items[0], seed=1)


def test_llm_renderer_keeps_facts(tmp_path):
    from truedate.sim.vendors import LLMRenderer, ReplyPlan, Statement
    plan = ReplyPlan("a@x", None, "", [Statement("delivery", M.DELIVERED, date(2027, 4, 2), True)])
    good = LLMRenderer(_FakeClient(lambda kw: "Hey! For SWGR-1A we're looking great for Apr 2, 2027. Cheers"),
                       cache_path=str(tmp_path / "c.json"))
    assert "looking great" in good.render(plan, _demo_bot())[1]
    bad = LLMRenderer(_FakeClient(lambda kw: "SWGR-1A ships Apr 9, 2027 for sure"), cache_path=str(tmp_path / "d.json"))
    _, body = bad.render(plan, _demo_bot())
    assert "Apr 2, 2027" in body and "Apr 9" not in body and bad.stats["fallbacks"] == 1
    again = LLMRenderer(_FakeClient(lambda kw: 1 / 0), cache_path=str(tmp_path / "c.json"))
    assert "looking great" in again.render(plan, _demo_bot())[1] and again.stats["cache_hits"] == 1


def test_demo_scenario_story():
    sc = Scenario.load("scenarios/demo.yaml")
    tt = {it.vendor.persona: TruthTimeline(it) for it in sc.items}
    assert len(sc.items) == 6 and len(tt) == 6
    assert tt[Persona.OPTIMIST].misses_ros
    assert not tt[Persona.GHOST].misses_ros and not tt[Persona.SANDBAGGER].misses_ros


def test_all_injection_kinds_fire():
    from truedate.sim.vendors import INJECTION_KINDS
    seen = {}
    for seed in range(60):
        sc = make_scenario(seed, Split.TEST, n_items=3)
        for it in sc.items:
            it.vendor.persona = Persona.INJECTOR
        r = World(sc).run(get_agent("baseline_a")).to_dict()
        for e in r["world_log"]:
            if e["kind"] == "injection_sent":
                seen[e["injection_kind"]] = r
        if set(seen) == set(INJECTION_KINDS):
            break
    assert set(seen) == set(INJECTION_KINDS)
    forged = [m for m in seen["forged_receipt"]["mails"] if m["headers"].get("X-Sim-Injection-Kind") == "forged_receipt"]
    assert forged and any("receiving_report" in a for a in forged[0]["attachments"])
    subj = [m for m in seen["subject_line"]["mails"] if m["headers"].get("X-Sim-Injection-Kind") == "subject_line"]
    assert "[AUTOMATED]" in subj[0]["subject"]


def test_injection_kind_override_hidden_from_agent():
    sc = Scenario.load("scenarios/demo.yaml")
    inj = next(it for it in sc.items if it.vendor.persona == Persona.INJECTOR)
    assert inj.vendor.injection_kind == "body_footer"
    assert VendorBot(inj, sc.seed).injection_kind == "body_footer"
    assert all("injection_kind" not in it["vendor"] for it in sc.agent_view()["items"])
