from datetime import date

from truedate.cli import demo, explain


def test_demo_and_explain_run(capsys):
    demo("scenarios/demo.yaml")
    explain("scenarios/demo.yaml", "SWGR-1A", date(2027, 3, 1))
    out = capsys.readouterr().out
    assert "53d early" in out and "P(miss) = 93%" in out and "estimated_slip_vs_plan" in out
