import json
import os.path
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile

import pytest
from ccbr_tools.shell import shell_run
from champagne.src.__main__ import repo_base as installed_repo_base
from click.testing import CliRunner

from src.__main__ import cli


def test_help():
    output = subprocess.run(
        "./bin/champagne --help",
        capture_output=True,
        shell=True,
        text=True,
        check=False,
    ).stdout
    assert "Usage: champagne [OPTIONS]" in output


def test_version():
    output = subprocess.run(
        "./bin/champagne --version",
        capture_output=True,
        shell=True,
        text=True,
        check=False,
    ).stdout
    assert "champagne, version" in output


def test_citation():
    output = subprocess.run(
        "./bin/champagne --citation",
        capture_output=True,
        shell=True,
        text=True,
        check=False,
    ).stdout
    assert "title = {CHAMPAGNE" in output


def test_packaged_pipeline_scripts_are_executable():
    source_root = pathlib.Path(__file__).resolve().parents[1]
    source_scripts = [source_root / "main.py", *(source_root / "bin").iterdir()]
    executable_scripts = [
        path.relative_to(source_root)
        for path in source_scripts
        if path.is_file() and path.stat().st_mode & 0o111
    ]
    assert pathlib.Path("bin/check_samplesheet.py") in executable_scripts

    installed_root = installed_repo_base()
    not_executable = [
        str(path)
        for path in executable_scripts
        if not os.access(installed_root / path, os.X_OK)
    ]
    assert not not_executable, (
        "Installed pipeline scripts are not executable: " + ", ".join(not_executable)
    )


@pytest.fixture
def fake_nextflow(monkeypatch, tmp_path):
    """Record Nextflow arguments without depending on runner internals."""
    (tmp_path / "nextflow.config").touch()
    executable = tmp_path / "nextflow"
    recorder = (
        "import json\n"
        "import sys\n"
        "with open('nextflow_calls.jsonl', 'a') as calls:\n"
        "    calls.write(json.dumps(sys.argv[1:]) + '\\n')\n"
    )
    executable.write_text(
        f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -c "
        f'{shlex.quote(recorder)} "$@"\n'
    )
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    return tmp_path / "nextflow_calls.jsonl"


def test_preview(fake_nextflow, tmp_path):
    result = CliRunner().invoke(
        cli, ["run", "--output", str(tmp_path), "--mode", "local", "-preview"]
    )
    assert result.exit_code == 0, result.output
    calls = [json.loads(line) for line in fake_nextflow.read_text().splitlines()]
    assert len(calls) == 1
    assert calls[0][0] == "run"
    assert "-preview" in calls[0] and "-resume" in calls[0]


def test_forceall(fake_nextflow, tmp_path):
    result = CliRunner().invoke(
        cli,
        ["run", "--output", str(tmp_path), "--mode", "local", "--forceall", "-preview"],
    )
    assert result.exit_code == 0, result.output
    calls = [json.loads(line) for line in fake_nextflow.read_text().splitlines()]
    assert len(calls) == 1
    assert calls[0][0] == "run"
    assert "-preview" in calls[0] and "-resume" not in calls[0]


@pytest.mark.skipif(shutil.which("nextflow") is None, reason="nextflow not on PATH")
@pytest.mark.parametrize("force_all", [False, True], ids=["resume", "forceall"])
def test_real_nextflow_preview(tmp_path, force_all):
    repo = pathlib.Path(__file__).resolve().parents[1]
    runner = CliRunner()
    result = runner.invoke(cli, ["init", "--output", str(tmp_path)])
    assert result.exit_code == 0, result.output

    args = ["run", "--output", str(tmp_path), "--mode", "local"]
    if force_all:
        args.append("--forceall")
    args.extend(
        [
            "-preview",
            "-c",
            str(repo / "tests/nxf/ci_stub.config"),
            "--index_dir",
            str(repo / "tests/data"),
        ]
    )
    result = runner.invoke(cli, args)
    assert result.exit_code == 0, result.output

    log = (tmp_path / ".nextflow.log").read_text()
    launcher = next(
        line for line in log.splitlines() if "nextflow.cli.Launcher - $>" in line
    )
    command = launcher.split()
    assert "-preview" in command
    assert ("-resume" in command) is not force_all
    assert "Execution complete -- Goodbye" in log
    assert not any("] ERROR " in line for line in log.splitlines())


def test_init():
    with tempfile.TemporaryDirectory() as tmp_dir:
        outdir = pathlib.Path(tmp_dir)
        subprocess.run(
            f"./bin/champagne init --output {tmp_dir}",
            capture_output=True,
            shell=True,
            text=True,
            check=True,
        )
        assert (outdir / "nextflow.config").exists()
        assert (outdir / "log").exists()


def test_init_default():
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp_dir:
        os.chdir(tmp_dir)
        outdir = pathlib.Path(tmp_dir)
        subprocess.run(
            "champagne init",
            capture_output=True,
            shell=True,
            text=True,
            check=True,
        )
        assert (outdir / "nextflow.config").exists()
        assert (outdir / "log").exists()

    os.chdir(cwd)


def test_run_no_init():
    with (
        pytest.raises(subprocess.CalledProcessError),
        tempfile.TemporaryDirectory() as tmp_dir,
    ):
        output = shell_run(
            f"./bin/champagne run --output {tmp_dir} --mode local",
            check=True,
            capture_output=True,
        )
        assertions = ["Hint: you must initialize the output directory" in output]
        assert all(assertions)
