# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The run folder: names and runs.csv."""
from mira.output import Output


def make(tmp_path):
    scenario = tmp_path / "s.mira"
    scenario.write_text("!start_time 2027-01-04 09:00\n")
    return Output(tmp_path / "runs", scenario, None)


def test_names_are_unique_and_index_has_one_header(tmp_path):
    outs = [make(tmp_path) for _ in range(5)]
    for o in outs:
        o.close()
    names = {o.name for o in outs}
    assert len(names) == 5
    lines = (tmp_path / "runs" / "runs.csv").read_text().splitlines()
    assert lines[0] == "started,name,scenario" and len(lines) == 6
