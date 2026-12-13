import os
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest
from cappa.testing import CommandRunner

from hera._cli.base import Hera
from hera.workflows.cluster_workflow_template import ClusterWorkflowTemplate
from hera.workflows.cron_workflow import CronWorkflow
from hera.workflows.workflow import Workflow
from hera.workflows.workflow_template import WorkflowTemplate
from tests.cli.test_generate_yaml import get_stdout
from tests.test_remaining_examples import UPSTREAM_EXAMPLES_FOLDER

runner = CommandRunner(Hera, base_args=["generate", "python"])

SKIP_FILES = [
    "cluster-workflow-template--clustertemplates.upstream.yaml",  # multiple workflows in one file, generates correctly
    "cron-backfill.upstream.yaml",  # multiple workflows in one file, generates correctly
    "workflow-template--templates.upstream.yaml",  # multiple workflows in one file, generates correctly
    "workflow-event-binding--github-path-filter-workflowtemplate.upstream.yaml",  # value is a list (invalid?)
    "testvolume.upstream.yaml",  # not a workflow
    "configmaps--simple-parameters-configmap.upstream.yaml",  # not a workflow
    "workflow-event-binding--github-path-filter-workfloweventbinding.upstream.yaml",  # not a workflow
    "workflow-event-binding--event-consumer-workfloweventbinding.upstream.yaml",  # not a workflow
    "workflow-count-resourcequota.upstream.yaml",  # not a workflow
    "dag-disable-failFast.upstream.yaml",  # fail fast is duplicated by the Argo spec itself, so we duplicate it in the roundtrip. This example otherwise generates correctly.
    "loops-param-argument.upstream.yaml",  # This example added a "display-name" feature by adding another `annotations` field under Template, but it doesn't seem to be in the actual spec.
]


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param(
            f,
            marks=(
                pytest.mark.xfail(
                    reason="Multiple workflows in one yaml file not yet supported by the test harness.\nYAML round trip issues for certain types.",
                    strict=True,
                )
                if f in SKIP_FILES
                else ()
            ),
        )
        for f in os.listdir(UPSTREAM_EXAMPLES_FOLDER)
        if os.path.isfile(UPSTREAM_EXAMPLES_FOLDER / f) and f.endswith(".upstream.yaml")
    ],
)
def test_yaml_converter(file_name: str, tmp_path: Path):
    yaml_file = UPSTREAM_EXAMPLES_FOLDER / file_name

    output_path = tmp_path / "workflow_output.py"
    runner.invoke(str(yaml_file), "--to", str(output_path))

    loader = SourceFileLoader("workflow_output", str(output_path))
    workflow_module = ModuleType(loader.name)
    loader.exec_module(workflow_module)
    assert hasattr(workflow_module, "w") and isinstance(workflow_module.w, Workflow)
    workflow = workflow_module.w

    if isinstance(workflow, ClusterWorkflowTemplate):
        workflow_from_yaml = cast(ClusterWorkflowTemplate, ClusterWorkflowTemplate.from_file(yaml_file))
    elif isinstance(workflow, WorkflowTemplate):
        workflow_from_yaml = cast(WorkflowTemplate, WorkflowTemplate.from_file(yaml_file))
    elif isinstance(workflow, CronWorkflow):
        workflow_from_yaml = cast(CronWorkflow, CronWorkflow.from_file(yaml_file))
    else:
        workflow_from_yaml = cast(Workflow, Workflow.from_file(yaml_file))

    assert workflow.to_dict() == workflow_from_yaml.to_dict()


single_workflow_output = """\
from hera.workflows import Workflow

with Workflow(name="single") as w:
    pass
"""

workflow_template_output = """\
from hera.workflows import WorkflowTemplate

with WorkflowTemplate(name="workflow-template") as w:
    pass
"""

cluster_workflow_template_output = """\
from hera.workflows import ClusterWorkflowTemplate

with ClusterWorkflowTemplate(name="cluster-workflow-template") as w:
    pass
"""

multiple_workflow_output = """\
from hera.workflows import Workflow

with Workflow(name="one") as w:
    pass

from hera.workflows import Workflow

with Workflow(name="two") as w:
    pass
"""

whole_folder_output = "\n".join(
    [
        cluster_workflow_template_output,
        multiple_workflow_output,
        single_workflow_output,
        workflow_template_output,
    ]
)


@pytest.mark.cli
def test_single_workflow(capsys):
    runner.invoke("tests/cli/examples/single_workflow.yaml")

    output = get_stdout(capsys)
    assert output == single_workflow_output


@pytest.mark.cli
def test_non_default_api_version_is_preserved(capsys, tmp_path: Path):
    yaml_path = tmp_path / "workflow.yaml"
    yaml_path.write_text(
        """\
apiVersion: argoproj.io/v1beta1
kind: Workflow
metadata:
  name: single
spec: {}
"""
    )

    runner.invoke(str(yaml_path))

    output = get_stdout(capsys)
    assert output == (
        "from hera.workflows import Workflow\n\n"
        'with Workflow(name="single", api_version="argoproj.io/v1beta1") as w:\n'
        "    pass\n"
    )


@pytest.mark.cli
def test_generated_kwargs_keep_name_and_scalars_before_nested_structures(capsys, tmp_path: Path):
    yaml_path = tmp_path / "workflow.yaml"
    yaml_path.write_text(
        """\
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: http-template-condition-
spec:
  entrypoint: main
  templates:
    - name: http-status-is-201
      inputs:
        parameters:
          - name: url
      http:
        successCondition: "response.statusCode == 201"
        url: "{{inputs.parameters.url}}"
"""
    )

    runner.invoke(str(yaml_path))

    output = get_stdout(capsys)
    assert (
        "HTTP(\n"
        '        name="http-status-is-201",\n'
        '        success_condition="response.statusCode == 201",\n'
        '        url="{{inputs.parameters.url}}",\n'
        '        inputs=Inputs(parameters=[Parameter(name="url")]),\n'
        "    )\n"
    ) in output


@pytest.mark.cli
def test_name_value_arguments_are_generated_as_a_dict(capsys, tmp_path: Path):
    yaml_path = tmp_path / "workflow.yaml"
    yaml_path.write_text(
        """\
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: ci-example-
spec:
  entrypoint: main
  arguments:
    parameters:
      - name: revision
        value: cfe12d6
  templates:
    - name: main
      steps:
        - - name: build
            template: echo
            arguments:
              parameters:
                - name: revision
                  value: "{{workflow.parameters.revision}}"
    - name: fan-out
      dag:
        tasks:
          - name: test
            template: echo
            arguments:
              parameters:
                - name: revision
                  value: "{{workflow.parameters.revision}}"
                - name: verbose
                  value: "true"
    - name: echo
      container:
        image: alpine:latest
"""
    )

    runner.invoke(str(yaml_path))

    output = get_stdout(capsys)
    assert 'arguments={"revision": "cfe12d6"}' in output
    assert 'arguments={"revision": "{{workflow.parameters.revision}}"}' in output
    assert (
        "            arguments={\n"
        '                "revision": "{{workflow.parameters.revision}}",\n'
        '                "verbose": "true",\n'
        "            },\n"
    ) in output
    # The `Arguments` model class is no longer needed, so it should not be imported.
    assert "Arguments" not in output


@pytest.mark.cli
def test_long_parameter_value_is_split_without_changing_its_value(capsys, tmp_path: Path):
    value = (
        "This is a very long workflow parameter value that should remain readable in generated "
        "Python while preserving the exact value and the surrounding syntax."
    )
    yaml_path = tmp_path / "workflow.yaml"
    yaml_path.write_text(
        "apiVersion: argoproj.io/v1alpha1\n"
        "kind: Workflow\n"
        "metadata:\n"
        "  name: long-argument\n"
        "spec:\n"
        "  arguments:\n"
        "    parameters:\n"
        "      - name: message\n"
        f"        value: {value}\n"
    )

    runner.invoke(str(yaml_path))

    output = get_stdout(capsys)
    assert max(map(len, output.splitlines())) <= 88
    namespace = {}
    exec(output, namespace)
    assert namespace["w"].to_dict()["spec"]["arguments"]["parameters"][0]["value"] == value


@pytest.mark.cli
@pytest.mark.parametrize(
    "arguments_yaml",
    [
        pytest.param(
            """\
    parameters:
      - name: revision
        valueFrom:
          configMapKeyRef:
            name: revision-config
            key: revision
""",
            id="value-from",
        ),
        pytest.param(
            """\
    parameters:
      - name: revision
        value: cfe12d6
        default: HEAD
""",
            id="default",
        ),
        pytest.param(
            """\
    parameters:
      - name: revision
        value: cfe12d6
    artifacts:
      - name: source
        path: /src
""",
            id="artifacts",
        ),
    ],
)
def test_arguments_that_would_not_round_trip_keep_the_arguments_class(capsys, tmp_path: Path, arguments_yaml: str):
    yaml_path = tmp_path / "workflow.yaml"
    yaml_path.write_text(
        """\
apiVersion: argoproj.io/v1alpha1
kind: Workflow
metadata:
  generateName: ci-example-
spec:
  entrypoint: main
  arguments:
"""
        + arguments_yaml
        + """\
  templates:
    - name: main
      container:
        image: alpine:latest
"""
    )

    runner.invoke(str(yaml_path))

    output = get_stdout(capsys)
    assert "arguments=Arguments(" in output


@pytest.mark.cli
def test_workflow_template(capsys):
    runner.invoke("tests/cli/examples/workflow_template.yaml")

    output = get_stdout(capsys)
    assert output == workflow_template_output


@pytest.mark.cli
def test_cluster_workflow_template(capsys):
    runner.invoke("tests/cli/examples/cluster_workflow_template.yaml")

    output = get_stdout(capsys)
    assert output == cluster_workflow_template_output


@pytest.mark.cli
def test_multiple_workflow(capsys):
    runner.invoke("tests/cli/examples/multiple_workflow.yaml")

    output = get_stdout(capsys)
    assert output == multiple_workflow_output


@pytest.mark.cli
def test_scan_folder(capsys):
    runner.invoke("tests/cli/examples")

    output = get_stdout(capsys)
    assert output == whole_folder_output


@pytest.mark.cli
def test_source_file_to_single_file(
    tmp_path: Path,
):
    output_file = tmp_path / "my_dir/foo.py"
    assert not output_file.parent.exists()  # ensure folder created

    runner.invoke("tests/cli/examples/single_workflow.yaml", "--to", str(output_file))

    assert output_file.parent.exists()
    assert output_file.exists()
    assert output_file.read_text() == single_workflow_output


@pytest.mark.cli
def test_source_folder_to_single_file(
    tmp_path: Path,
):
    output_file = tmp_path / "my_dir/foo.py"
    assert not output_file.parent.exists()

    runner.invoke("tests/cli/examples", "--to", str(output_file))

    assert output_file.exists()
    assert output_file.read_text() == whole_folder_output


@pytest.mark.cli
def test_source_file_to_output_folder(
    tmp_path: Path,
):
    runner.invoke("tests/cli/examples/single_workflow.yaml", "--to", str(tmp_path))

    assert (tmp_path / "single_workflow.py").exists()
    assert (tmp_path / "single_workflow.py").read_text() == single_workflow_output


@pytest.mark.cli
@pytest.mark.parametrize("recursive", [True, False])  # Should be the same in this case
def test_source_folder_to_output_folder(
    recursive: bool,
    tmp_path: Path,
):
    if recursive:
        runner.invoke("tests/cli/examples", "--recursive", "--to", str(tmp_path))
    else:
        runner.invoke("tests/cli/examples", "--to", str(tmp_path))

    assert (tmp_path / "cluster_workflow_template.py").exists()
    assert (tmp_path / "cluster_workflow_template.py").read_text() == cluster_workflow_template_output
    assert (tmp_path / "multiple_workflow.py").exists()
    assert (tmp_path / "multiple_workflow.py").read_text() == multiple_workflow_output
    assert (tmp_path / "single_workflow.py").exists()
    assert (tmp_path / "single_workflow.py").read_text() == single_workflow_output
    assert (tmp_path / "workflow_template.py").exists()
    assert (tmp_path / "workflow_template.py").read_text() == workflow_template_output


@pytest.mark.cli
def test_recursive_source_folder_to_output_folder_preserves_structure(
    tmp_path: Path,
):
    input_yaml = Path("tests/cli/examples/single_workflow.yaml").read_text()
    input_folder = tmp_path / "inputs"
    folder_1 = input_folder / "folder_1"
    folder_2 = input_folder / "folder_2"
    folder_3 = folder_2 / "folder_3"

    folder_1.mkdir(parents=True)
    folder_2.mkdir(parents=True)
    folder_3.mkdir(parents=True)

    for folder in [folder_1, folder_2, folder_3]:
        with (folder / "single_workflow.yaml").open("w") as file:
            file.write(input_yaml)

    output_folder = tmp_path / "outputs"
    runner.invoke(str(input_folder), "--recursive", "--to", str(output_folder))

    assert (output_folder / "folder_1/single_workflow.py").exists()
    assert (output_folder / "folder_1/single_workflow.py").read_text() == single_workflow_output
    assert (output_folder / "folder_2/single_workflow.py").exists()
    assert (output_folder / "folder_2/single_workflow.py").read_text() == single_workflow_output
    assert (output_folder / "folder_2/folder_3/single_workflow.py").exists()
    assert (output_folder / "folder_2/folder_3/single_workflow.py").read_text() == single_workflow_output


@pytest.mark.cli
def test_recursive_flatten_source_folder_to_output_folder_flattens_structure(
    tmp_path: Path,
):
    input_yaml = Path("tests/cli/examples/single_workflow.yaml").read_text()
    input_folder = tmp_path / "inputs"
    folder_1 = input_folder / "folder_1"
    folder_2 = input_folder / "folder_2"
    folder_3 = folder_2 / "folder_3"

    folder_1.mkdir(parents=True)
    folder_2.mkdir(parents=True)
    folder_3.mkdir(parents=True)

    for i, folder in enumerate([folder_1, folder_2, folder_3], start=1):
        with (folder / f"single_workflow_{i}.yaml").open("w") as file:
            file.write(input_yaml)

    output_folder = tmp_path / "outputs"
    runner.invoke(str(input_folder), "--recursive", "--flatten", "--to", str(output_folder))

    assert (output_folder / "single_workflow_1.py").exists()
    assert (output_folder / "single_workflow_1.py").read_text() == single_workflow_output
    assert (output_folder / "single_workflow_2.py").exists()
    assert (output_folder / "single_workflow_2.py").read_text() == single_workflow_output
    assert (output_folder / "single_workflow_3.py").exists()
    assert (output_folder / "single_workflow_3.py").read_text() == single_workflow_output


@pytest.mark.cli
def test_recursive_flatten_source_folder_to_output_folder_with_name_clash_appends_to_file(
    tmp_path: Path,
):
    input_yaml = Path("tests/cli/examples/single_workflow.yaml").read_text()
    input_folder = tmp_path / "inputs"
    folder_1 = input_folder / "folder_1"
    folder_2 = input_folder / "folder_2"

    folder_1.mkdir(parents=True)
    folder_2.mkdir(parents=True)

    for i, folder in enumerate([folder_1, folder_2], start=1):
        with (folder / "single_workflow.yaml").open("w") as file:
            file.write(input_yaml)

    output_folder = tmp_path / "outputs"
    runner.invoke(str(input_folder), "--recursive", "--flatten", "--to", str(output_folder))

    assert (output_folder / "single_workflow.py").exists()
    assert (output_folder / "single_workflow.py").read_text() == "\n".join([single_workflow_output] * 2)
