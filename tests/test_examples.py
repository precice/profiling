import json
import pathlib
import pytest
import tempfile
import polars as pl

from preciceprofiling.merge import mergeCommand
from preciceprofiling.analyze import analyzeCommand
from preciceprofiling.export import exportCommand
from preciceprofiling.trace import traceCommand
from preciceprofiling.pftrace import pftraceCommand


def get_cases():
    casesdir = pathlib.Path(__file__).parent / "cases"
    return [e for e in casesdir.iterdir() if e.is_dir()]


def get_json_cases():
    return [case for case in get_cases() if case.name.endswith("-json")]


def run_case(case: pathlib.Path, cwd: pathlib.Path, useDir: bool):
    profiling = cwd / "profiling.db"
    export = cwd / "profiling.csv"
    trace = cwd / "trace.json"
    pftrace = cwd / "profiling.pftrace"
    unit = "us"

    mergeInputs = (
        [case]
        if useDir
        else list(case.glob("*-*-*.json")) + list(case.glob("*-*-*.txt"))
    )

    print("--- Merge")
    assert mergeCommand(mergeInputs, profiling, True) == 0
    assert profiling.exists()

    print("--- Export")
    assert exportCommand(profiling, export, unit) == 0
    assert export.exists()

    print("--- Trace")
    assert traceCommand(profiling, trace, None, None, False) == 0
    assert trace.exists()

    print("--- Perfetto trace")
    assert pftraceCommand(profiling, pftrace) == 0
    assert pftrace.exists()

    participants = (
        pl.read_csv(cwd / "profiling.csv").get_column("participant").unique().to_list()
    )
    for i, part in enumerate(participants):
        print(f"--- Analyze {part}")
        out = cwd / f"analyze-{i}.csv"
        assert analyzeCommand(profiling, part, "advance", out, unit) == 0
        assert out.exists()


def truncate_case_files(case: pathlib.Path, tmp: pathlib.Path):
    for file in case.glob("*-*-*.json"):
        print(f"Truncating {file}")
        content = file.read_text()
        truncated = content.removesuffix("\n").removesuffix("]}")
        with open(tmp / file.name, "w") as f:
            f.write(truncated)


@pytest.mark.parametrize("case", get_cases())
@pytest.mark.parametrize("useDir", [True, False])
def test_case(case: pathlib.Path, useDir: bool):
    print(f"Testing case: {case}")

    with tempfile.TemporaryDirectory() as tmp:
        cwd = pathlib.Path(tmp)
        run_case(case, cwd, useDir)


@pytest.mark.parametrize("case", get_json_cases())
@pytest.mark.parametrize("useDir", [True, False])
def test_truncated_case(case: pathlib.Path, useDir: bool):
    print(f'Testing case: {case} {"dir" if useDir else "files"}')

    with tempfile.TemporaryDirectory() as tmp:
        cwd = pathlib.Path(tmp)
        truncate_case_files(case, cwd)
        run_case(cwd, cwd, useDir)


def test_analyze_all_participants():
    """analyze with no participant should analyze all participants"""
    case = pathlib.Path(__file__).parent / "cases" / "fiveparticipants-json"
    with tempfile.TemporaryDirectory() as tmp:
        cwd = pathlib.Path(tmp)
        profiling = cwd / "profiling.db"
        assert mergeCommand([case], profiling, True) == 0
        assert analyzeCommand(profiling, None, "advance", None, "us") == 0


def test_analyze_no_participant_with_outfile_errors():
    """analyze with no participant but --output should return error"""
    case = pathlib.Path(__file__).parent / "cases" / "fiveparticipants-json"
    with tempfile.TemporaryDirectory() as tmp:
        cwd = pathlib.Path(tmp)
        profiling = cwd / "profiling.db"
        assert mergeCommand([case], profiling, True) == 0
        result = analyzeCommand(profiling, None, "advance", cwd / "out.csv", "us")
        assert result == 1


@pytest.mark.parametrize("ranks", [None, [0], [1]])
def test_trace_rank_tracks(tmp_path, ranks):
    case = pathlib.Path(__file__).parent / "cases" / "parallel-json"
    profiling = tmp_path / "profiling.db"
    trace = tmp_path / "trace.json"
    assert mergeCommand([case], profiling, True) == 0
    assert traceCommand(profiling, trace, ranks, None, False) == 0

    events = json.loads(trace.read_bytes())["traceEvents"]
    participants = {e["pid"] for e in events if e["name"] == "process_name"}
    threads = {
        (e["pid"], e["tid"]): e["args"]["name"]
        for e in events
        if e["name"] == "thread_name"
    }
    labels = ["Primary (0)", "Secondary (1)"]
    assert len(participants) == 2
    assert threads == {
        (pid, rank + 1): labels[rank]
        for pid in participants
        for rank in (ranks or [0, 1])
    }
    assert {(e["pid"], e["tid"]) for e in events if e["ph"] == "X"} == set(threads)
