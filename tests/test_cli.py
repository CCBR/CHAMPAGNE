import json
import os.path
import pathlib
import shlex
import shutil
import subprocess
import tempfile

import pytest
from ccbr_tools.shell import shell_run
from champagne.src.__main__ import repo_base as installed_repo_base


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


@pytest.mark.skipif(shutil.which("nextflow") is None, reason="nextflow not on PATH")
@pytest.mark.parametrize("parser", ["v1", "v2"])
def test_nextflow_config_parses(tmp_path, parser):
    repo = pathlib.Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["nextflow", "-q", "config", "-o", "json", str(repo)],
        cwd=tmp_path,
        env={**os.environ, "NXF_SYNTAX_PARSER": parser},
        check=True,
        capture_output=True,
        text=True,
    )
    config = json.loads(result.stdout)
    params = config["params"]
    assert params["deeptools_normalize_samples"] == params["deeptools_normalize_using"]
    assert config["outputDir"] == params["outputDir"]
    assert params["tracedir"] == f"{params['outputDir']}/pipeline_info"
    assert "withName:.*POOL_INPUTS:CONCAT_INPUTS.*" in config["process"]


@pytest.mark.skipif(shutil.which("nextflow") is None, reason="nextflow not on PATH")
@pytest.mark.parametrize("parser", ["v1", "v2"])
def test_nextflow_config_overrides(tmp_path, parser):
    repo = pathlib.Path(__file__).resolve().parents[1]
    probe = tmp_path / "probe.nf"
    probe.write_text(
        """\
process CONCAT_INPUTS_PROBE {
    input:
    val meta

    output:
    stdout

    script:
    def pooling = task.ext.prefix != null
    "echo 'pooling=$pooling'"
}

workflow POOL_INPUTS {
    CONCAT_INPUTS_PROBE([id: 'probe']).view()
}

workflow {
    println "normalization=${params.deeptools_normalize_samples}"
    POOL_INPUTS()
}
"""
    )
    result = subprocess.run(
        [
            "nextflow",
            "-q",
            "-C",
            str(repo / "nextflow.config"),
            "run",
            str(probe),
            "--deeptools_normalize_using",
            "CPM",
            "--build_reference",
            "true",
        ],
        cwd=tmp_path,
        env={**os.environ, "NXF_SYNTAX_PARSER": parser},
        check=True,
        capture_output=True,
        text=True,
    )
    output = result.stdout.splitlines()
    assert "normalization=CPM" in output
    assert "pooling=false" in output


@pytest.mark.skipif(shutil.which("nextflow") is None, reason="nextflow not on PATH")
@pytest.mark.parametrize("force_all", [False, True], ids=["resume", "forceall"])
def test_real_nextflow_preview(tmp_path, force_all):
    repo = pathlib.Path(__file__).resolve().parents[1]
    champagne = str(repo / "bin/champagne")
    shell_run(
        shlex.join([champagne, "init", "--output", str(tmp_path)]),
        capture_output=False,
    )

    args = [champagne, "run", "--output", str(tmp_path), "--mode", "local"]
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
    shell_run(shlex.join(args), capture_output=False)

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
