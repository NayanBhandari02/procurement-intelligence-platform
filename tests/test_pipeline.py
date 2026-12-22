"""The pipeline, Airflow and CI must run the same steps in the same order."""

import ast
import re
import sys

import pytest
import yaml

from procure import pipeline
from procure.config import ROOT


def test_airflow_runs_the_same_steps():
    tree = ast.parse((ROOT / "orchestration" / "dags" / "procurement_pipeline.py").read_text())
    steps = next(n.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "STEPS")
    assert ast.literal_eval(steps) == list(pipeline.STEPS)


def test_ci_runs_the_same_steps():
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci-cd.yml").read_text())["jobs"]
    commands = "\n".join(step.get("run", "") for step in jobs["test"]["steps"])
    assert re.findall(r"procure\.pipeline (\w+)", commands) == list(pipeline.STEPS)


def test_out_of_date_input_is_refused(monkeypatch):
    monkeypatch.setattr(pipeline, "model_version", lambda: "something newer")
    with pytest.raises(RuntimeError, match="procure.pipeline features"):
        pipeline.run_step("train")


def test_failure_names_the_step_and_file(monkeypatch, caplog):
    def broken(name, full_refresh):
        raise ValueError("bad data")

    monkeypatch.setattr(pipeline, "run_step", broken)
    monkeypatch.setattr(sys, "argv", ["pipeline", "features"])
    with pytest.raises(ValueError, match="bad data"):
        pipeline.main()
    assert "step 'features' FAILED, see src/procure/ml/features.py" in caplog.text
