from truedate.contracts import Scenario
from truedate.sim.validate import problems

def test_template_and_demo_are_valid():
    for p in ["scenarios/templates/minimal.yaml", "scenarios/demo.yaml", "scenarios/example_dh2_swgr_optimist.yaml"]:
        errors, _ = problems(Scenario.load(p))
        assert not errors, (p, errors)

def test_real_vendor_names_rejected():
    sc = Scenario.load("scenarios/templates/minimal.yaml")
    sc.items[0].vendor.name = "Schneider Switchgear"
    errors, _ = problems(sc)
    assert any("real company" in e for e in errors)

def test_generated_scenarios_are_valid():
    from truedate.contracts import Split
    from truedate.sim.scenario_gen import make_scenario
    for seed in range(30):
        errors, _ = problems(make_scenario(seed, Split.TEST))
        assert not errors, errors
