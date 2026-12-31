import importlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from hera.shared import global_config
from hera.workflows.async_service import AsyncWorkflowsService
from hera.workflows.container import Container
from hera.workflows.exceptions import InvalidTemplateCall
from hera.workflows.models import (
    ImagePullPolicy,
    LocalObjectReference,
    ObjectMeta,
    Parameter as ModelParameter,
    PersistentVolumeClaim,
    WorkflowCreateRequest,
)
from hera.workflows.parameter import Parameter
from hera.workflows.script import script
from hera.workflows.service import WorkflowsService
from hera.workflows.workflow import NAME_LIMIT, Workflow
from hera.workflows.workflow_status import WorkflowStatus


def test_workflow_name_validators():
    with pytest.raises(ValueError) as e:
        Workflow(name=("a" * NAME_LIMIT) + "a")

    assert f"name must be no more than {NAME_LIMIT} characters" in str(e.value)

    with pytest.raises(ValueError) as e:
        Workflow(generate_name=("a" * NAME_LIMIT) + "a")

    assert f"name must be no more than {NAME_LIMIT} characters" in str(e.value)


def test_workflow_create():
    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()

    # Note we set the name to None here, otherwise the workflow will take the name from the returned object
    ws.create_workflow.return_value.metadata.name = None

    # GIVEN
    with Workflow(
        generate_name="w",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    # WHEN
    w.create()

    # THEN
    built_workflow = w.build()
    w.workflows_service.create_workflow.assert_called_once_with(
        WorkflowCreateRequest(workflow=built_workflow), namespace="my-namespace"
    )


def test_workflow_to_file(tmp_path: Path):
    # GIVEN
    workflow = importlib.import_module("examples.workflows.misc.hello_world").w

    # WHEN
    yaml_path = workflow.to_file(tmp_path)

    # THEN
    assert yaml_path.exists()
    assert workflow == Workflow.from_file(yaml_path)


def test_workflow_from_yaml():
    # GIVEN
    workflow = importlib.import_module("examples.workflows.misc.hello_world").w

    # THEN
    assert workflow == Workflow.from_yaml(workflow.to_yaml())


@script()
def hello():
    print("hello")


def test_workflow_callable_return_is_none():
    # GIVEN
    with Workflow(name="w"):
        returned_from_script = hello()

    # THEN
    assert returned_from_script is None


def test_workflow_callable_container_raises_error():
    with pytest.raises(InvalidTemplateCall) as e:
        # GIVEN
        with Workflow(name="w"):
            whalesay = Container(
                name="whalesay",
                inputs=[Parameter(name="message")],
                image="argoproj/argosay:v2",
                command=["cowsay"],
                args=["{{inputs.parameters.message}}"],
            )

            # WHEN
            whalesay()

    # THEN InvalidTemplateCall raised
    assert "Callable Template 'whalesay' is not callable under a Workflow" in str(e.value)


def test_returns_expected_workflow_link():
    with pytest.raises(AssertionError) as e:
        w = Workflow(name="test")
        w.workflows_service = None
        w.get_workflow_link()
    assert str(e.value) == "Cannot fetch a workflow link without a service"

    with pytest.raises(AssertionError) as e:
        Workflow(workflows_service=WorkflowsService(host="hera.test", namespace="my-namespace")).get_workflow_link()
    assert str(e.value) == "Cannot fetch a workflow link without a workflow name"

    w = Workflow(name="test", workflows_service=WorkflowsService(host="hera.test", namespace="my-namespace"))
    assert w.get_workflow_link() == "hera.test/workflows/my-namespace/test?tab=workflow"

    w = Workflow(
        name="test", workflows_service=WorkflowsService(host="https://localhost:8443/argo/", namespace="my-namespace")
    )
    assert w.get_workflow_link() == "https://localhost:8443/argo/workflows/my-namespace/test?tab=workflow"


def test_builds_successfully_using_containers():
    with Workflow(name="my-workflow", namespace="argo") as w:
        Container(image_pull_policy=ImagePullPolicy.always)

    w.to_yaml()

    with Workflow(name="my-workflow", namespace="argo") as w:
        Container(image_pull_policy="Always")

    w.to_yaml()


def test_reassign_workflow_arguments():
    with Workflow(name="my-workflow", arguments={"a-param": "a-value"}) as w:
        pass

    built_workflow = w.build()

    assert built_workflow.spec.arguments.parameters == [ModelParameter(name="a-param", value="a-value")]

    w.arguments = {"another-param": "another-value"}

    built_workflow = w.build()

    assert built_workflow.spec.arguments.parameters == [ModelParameter(name="another-param", value="another-value")]


def test_workflow_status():
    assert WorkflowStatus.from_argo_status("Pending") == WorkflowStatus.pending
    assert WorkflowStatus.from_argo_status("Running") == WorkflowStatus.running
    assert WorkflowStatus.from_argo_status("Succeeded") == WorkflowStatus.succeeded
    assert WorkflowStatus.from_argo_status("Failed") == WorkflowStatus.failed
    assert WorkflowStatus.from_argo_status("Error") == WorkflowStatus.error
    assert WorkflowStatus.from_argo_status("Terminated") == WorkflowStatus.terminated

    with pytest.raises(KeyError) as e:
        WorkflowStatus.from_argo_status("NotARealStatus")

    assert (
        "Unrecognized status NotARealStatus. Available Argo statuses are: ['Pending', 'Running', 'Succeeded', 'Failed', 'Error', 'Terminated']"
        in str(e.value)
    )


def test_workflow_template_defaults_validation():
    # GIVEN
    workflow_data = {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Workflow",
        "metadata": {"name": "test-workflow"},
        "spec": {
            "templateDefaults": {
                "container": {
                    "name": "my-container-default",
                    "env": [{"name": "FOO", "value": "BAR"}],
                },
                "script": {
                    "name": "my-script-default",
                    "env": [{"name": "BAZ", "value": "QUX"}],
                },
            },
            "templates": [
                {
                    "name": "my-template",
                    "container": {
                        "name": "my-container",
                        "image": "alpine:latest",
                        "command": ["echo"],
                    },
                }
            ],
        },
    }

    # WHEN
    parsed_wf = Workflow.from_dict(workflow_data)

    # THEN
    assert parsed_wf.template_defaults is not None
    assert parsed_wf.template_defaults.container is not None
    assert parsed_wf.template_defaults.container.image is None
    assert parsed_wf.template_defaults.container.env is not None
    assert parsed_wf.template_defaults.container.env[0].name == "FOO"
    assert parsed_wf.template_defaults.container.env[0].value == "BAR"

    assert parsed_wf.template_defaults.script is not None
    assert parsed_wf.template_defaults.script.image is None
    assert parsed_wf.template_defaults.script.source is None
    assert parsed_wf.template_defaults.script.env is not None
    assert parsed_wf.template_defaults.script.env[0].name == "BAZ"
    assert parsed_wf.template_defaults.script.env[0].value == "QUX"


def test_workflow_create_with_attribute_overrides():
    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()
    ws.create_workflow.return_value.metadata.name = "override-wf-12345"

    with Workflow(
        generate_name="original-",
        entrypoint="original-entry",
        arguments={"message": "original"},
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    wf = w.create(
        generate_name="override-",
        entrypoint="override-entry",
        arguments={"message": "overridden"},
        image_pull_secrets="my-secret",
    )

    assert wf.metadata.name == "override-wf-12345"
    ws.create_workflow.assert_called_once()
    call_args, call_kwargs = ws.create_workflow.call_args
    submitted_wf = call_args[0].workflow
    assert submitted_wf.metadata.generate_name == "override-"
    assert submitted_wf.spec.entrypoint == "override-entry"
    assert submitted_wf.spec.arguments.parameters == [ModelParameter(name="message", value="overridden")]
    assert submitted_wf.spec.image_pull_secrets == [LocalObjectReference(name="my-secret")]
    assert call_kwargs == {"namespace": "my-namespace"}

    # Original Workflow instance must not be mutated when overrides are passed
    assert w.name is None
    assert w.generate_name == "original-"
    assert w.entrypoint == "original-entry"
    assert w.arguments == {"message": "original"}
    assert w.image_pull_secrets is None


def test_workflow_create_repeated_calls_with_overrides():
    ws = WorkflowsService(namespace="my-namespace")
    first_result = MagicMock()
    first_result.metadata.name = "run-abcde"
    second_result = MagicMock()
    second_result.metadata.name = "run-fghij"
    ws.create_workflow = MagicMock(side_effect=[first_result, second_result])

    with Workflow(
        generate_name="run-",
        entrypoint="main",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    wf1 = w.create(arguments={"step": "first"})
    wf2 = w.create(arguments={"step": "second"})

    assert wf1 is first_result
    assert wf2 is second_result

    assert ws.create_workflow.call_count == 2
    first_submitted = ws.create_workflow.call_args_list[0].args[0].workflow
    second_submitted = ws.create_workflow.call_args_list[1].args[0].workflow
    assert first_submitted.metadata.name is None
    assert second_submitted.metadata.name is None
    assert first_submitted.spec.arguments.parameters == [ModelParameter(name="step", value="first")]
    assert second_submitted.spec.arguments.parameters == [ModelParameter(name="step", value="second")]
    assert w.name is None


def test_workflow_create_with_namespace_and_wait_override():
    ws = WorkflowsService(namespace="default-ns")
    created_wf = MagicMock()
    created_wf.metadata.name = "custom-wf-1"
    completed_wf = MagicMock()
    completed_wf.metadata.name = "custom-wf-1"
    completed_wf.status.phase = "Succeeded"
    ws.create_workflow = MagicMock(return_value=created_wf)
    ws.get_workflow = MagicMock(return_value=completed_wf)

    with Workflow(
        generate_name="custom-wf-",
        namespace="default-ns",
        workflows_service=ws,
    ) as w:
        pass

    result = w.create(wait=True, poll_interval=0, namespace="override-ns")

    assert result is completed_wf
    ws.create_workflow.assert_called_once()
    assert ws.create_workflow.call_args.kwargs == {"namespace": "override-ns"}
    ws.get_workflow.assert_called_once_with("custom-wf-1", namespace="override-ns")
    assert w.namespace == "default-ns"
    assert w.name is None


def test_workflow_create_with_workflows_service_override():
    default_ws = WorkflowsService(namespace="my-namespace")
    default_ws.create_workflow = MagicMock()
    override_ws = WorkflowsService(namespace="my-namespace")
    override_ws.create_workflow = MagicMock()
    override_ws.create_workflow.return_value.metadata.name = "override-svc-wf"

    with Workflow(
        generate_name="w-",
        namespace="my-namespace",
        workflows_service=default_ws,
    ) as w:
        pass

    w.create(workflows_service=override_ws)

    default_ws.create_workflow.assert_not_called()
    override_ws.create_workflow.assert_called_once()
    assert w.workflows_service is default_ws


def test_workflow_create_invalid_overrides():
    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()

    with Workflow(
        generate_name="w-",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        w.create(nonexistent_field="value")

    with pytest.raises(ValueError, match=f"name must be no more than {NAME_LIMIT} characters"):
        w.create(name="a" * (NAME_LIMIT + 1))

    ws.create_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_workflow_async_create_with_attribute_overrides():
    ws = AsyncWorkflowsService(namespace="default-ns")
    created_wf = MagicMock()
    created_wf.metadata.name = "async-wf-1"
    completed_wf = MagicMock()
    completed_wf.metadata.name = "async-wf-1"
    completed_wf.status.phase = "Succeeded"
    ws.create_workflow = AsyncMock(return_value=created_wf)
    ws.get_workflow = AsyncMock(return_value=completed_wf)

    with Workflow(
        generate_name="orig-",
        entrypoint="orig-entry",
        namespace="default-ns",
        workflows_service=ws,
    ) as w:
        pass

    result = await w.async_create(
        wait=True,
        poll_interval=0,
        namespace="override-ns",
        entrypoint="new-entry",
        arguments={"msg": "hi"},
    )

    assert result is completed_wf
    ws.create_workflow.assert_awaited_once()
    submitted_wf = ws.create_workflow.call_args.args[0].workflow
    assert submitted_wf.spec.entrypoint == "new-entry"
    assert submitted_wf.spec.arguments.parameters == [ModelParameter(name="msg", value="hi")]
    assert ws.create_workflow.call_args.kwargs == {"namespace": "override-ns"}
    ws.get_workflow.assert_awaited_once_with("async-wf-1", namespace="override-ns")
    assert w.namespace == "default-ns"
    assert w.entrypoint == "orig-entry"
    assert w.arguments is None
    assert w.name is None

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        await w.async_create(wait=False, unknown_attr="x")


def test_workflow_create_without_overrides_updates_self_name():
    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()
    ws.create_workflow.return_value.metadata.name = "generated-wf-12345"

    with Workflow(
        generate_name="generated-wf-",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    wf = w.create()

    assert wf.metadata.name == "generated-wf-12345"
    assert w.name == "generated-wf-12345"


def test_workflow_create_explicit_none_overrides_and_global_config_isolation(monkeypatch):
    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()
    ws.create_workflow.return_value.metadata.name = "none-override-wf"

    with Workflow(
        generate_name="w-",
        arguments={"message": "initial"},
        labels={"env": "dev"},
        service_account_name="initial-sa",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    monkeypatch.setattr(global_config, "namespace", "global-ns")
    monkeypatch.setattr(global_config, "service_account_name", "global-sa")
    monkeypatch.setitem(global_config._defaults, Workflow, {"labels": {"default": "yes"}})

    w.create(arguments=None, labels=None, service_account_name=None)

    submitted_wf = ws.create_workflow.call_args.args[0].workflow
    assert submitted_wf.spec.arguments is None
    assert submitted_wf.metadata.labels is None
    assert submitted_wf.spec.service_account_name is None
    assert w.arguments == {"message": "initial"}
    assert w.labels == {"env": "dev"}
    assert w.service_account_name == "initial-sa"

    with pytest.raises(AssertionError, match="workflow namespace not defined"):
        w.create(namespace=None)

    with pytest.raises(AssertionError, match="workflows service not initialized"):
        w.create(workflows_service=None)


def test_workflow_create_with_overrides_does_not_mutate_volume_claim_templates():
    from hera.workflows.volume import Volume

    ws = WorkflowsService(namespace="my-namespace")
    ws.create_workflow = MagicMock()
    ws.create_workflow.return_value.metadata.name = "pvc-wf"

    existing_pvc = PersistentVolumeClaim(metadata=ObjectMeta(name="existing-pvc"))
    with Workflow(
        generate_name="pvc-wf-",
        namespace="my-namespace",
        workflows_service=ws,
        volume_claim_templates=[existing_pvc],
    ) as w:
        Container(
            name="work",
            image="alpine:latest",
            volumes=[Volume(name="new-vol", size="1Gi", mount_path="/mnt/data")],
        )

    w.create(arguments={"x": "1"})

    assert len(w.volume_claim_templates) == 1
    assert w.volume_claim_templates[0].metadata.name == "existing-pvc"
    submitted_wf = ws.create_workflow.call_args.args[0].workflow
    submitted_names = [pvc.metadata.name for pvc in submitted_wf.spec.volume_claim_templates]
    assert submitted_names == ["existing-pvc", "new-vol"]

    caller_pvcs = [PersistentVolumeClaim(metadata=ObjectMeta(name="caller-pvc"))]
    w.create(volume_claim_templates=caller_pvcs)

    assert len(caller_pvcs) == 1
    assert caller_pvcs[0].metadata.name == "caller-pvc"
    submitted_wf = ws.create_workflow.call_args.args[0].workflow
    submitted_names = [pvc.metadata.name for pvc in submitted_wf.spec.volume_claim_templates]
    assert submitted_names == ["caller-pvc", "new-vol"]


@pytest.mark.asyncio
async def test_workflow_async_create_without_overrides_updates_self_name():
    ws = AsyncWorkflowsService(namespace="my-namespace")
    created_wf = MagicMock()
    created_wf.metadata.name = "async-generated-12345"
    ws.create_workflow = AsyncMock(return_value=created_wf)
    ws.get_workflow = AsyncMock()

    with Workflow(
        generate_name="async-generated-",
        namespace="my-namespace",
        workflows_service=ws,
    ) as w:
        pass

    wf = await w.async_create(wait=False)

    assert wf is created_wf
    assert w.name == "async-generated-12345"
    ws.get_workflow.assert_not_awaited()


@pytest.mark.asyncio
async def test_workflow_async_create_wait_false_service_and_validation_overrides():
    default_ws = AsyncWorkflowsService(namespace="my-namespace")
    default_ws.create_workflow = AsyncMock()
    override_ws = AsyncWorkflowsService(namespace="my-namespace")
    created_wf = MagicMock()
    created_wf.metadata.name = "async-override-svc"
    override_ws.create_workflow = AsyncMock(return_value=created_wf)
    override_ws.get_workflow = AsyncMock()

    with Workflow(
        generate_name="w-",
        namespace="my-namespace",
        workflows_service=default_ws,
    ) as w:
        pass

    wf = await w.async_create(wait=False, workflows_service=override_ws, arguments={"k": "v"})

    assert wf is created_wf
    default_ws.create_workflow.assert_not_awaited()
    override_ws.create_workflow.assert_awaited_once()
    override_ws.get_workflow.assert_not_awaited()
    assert w.workflows_service is default_ws
    assert w.name is None

    with pytest.raises(ValueError, match=f"name must be no more than {NAME_LIMIT} characters"):
        await w.async_create(wait=False, name="a" * (NAME_LIMIT + 1))

    with pytest.raises(ValueError, match=f"generate_name must be no more than {NAME_LIMIT} characters"):
        await w.async_create(wait=False, generate_name="a" * (NAME_LIMIT + 1))
