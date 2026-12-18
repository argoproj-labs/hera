import sys
from copy import deepcopy
from typing import Iterator, List, Optional, Tuple, Type, Union, cast

if sys.version_info >= (3, 11):
    from typing import Self
else:
    from typing_extensions import Self

from pydantic import BaseModel as V2BaseModel
from pydantic.v1 import BaseModel as V1BaseModel

from hera.shared._pydantic import (
    FieldInfo,
    field_has_default,
    get_field_annotations,
    get_field_name,
    get_fields,
    model_dump,
)
from hera.shared._type_util import construct_io_from_annotation, get_workflow_annotation
from hera.shared.serialization import MISSING, serialize
from hera.workflows.artifact import Artifact
from hera.workflows.models import (
    Arguments as ModelArguments,
    Artifact as ModelArtifact,
    Parameter as ModelParameter,
    ValueFrom,
)
from hera.workflows.parameter import Parameter


def _construct_io_from_fields(
    cls: Type[V1BaseModel] | Type[V2BaseModel],
) -> Iterator[Tuple[str, FieldInfo, Union[Parameter, Artifact]]]:
    """Constructs a Parameter or Artifact object for all Pydantic fields based on their annotations.

    If a field has a Parameter or Artifact annotation, a copy will be returned, with missing
    fields filled out based on other metadata. Otherwise, a Parameter object will be constructed.
    """
    annotations = get_field_annotations(cls)
    for field, field_info in get_fields(cls).items():
        yield field, field_info, construct_io_from_annotation(get_field_name(field, field_info), annotations[field])


class InputMixin:
    @classmethod
    def _get_parameters(cls, object_override: Optional[Self] = None) -> List[Parameter]:
        parameters = []

        for field, field_info, param in _construct_io_from_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], cls)):
            if isinstance(param, Parameter):
                if param.default is not None:
                    raise ValueError(
                        "default cannot be set via the Parameter's default, use a Python default value instead."
                    )
                if object_override:
                    param.default = serialize(getattr(object_override, field))
                elif field_has_default(field_info):
                    # Serialize the value (usually done in Parameter's validator)
                    param.default = serialize(field_info.default)  # type: ignore
                parameters.append(param)

        return parameters

    @classmethod
    def _get_artifacts(cls, add_missing_path: bool = False) -> List[Artifact]:
        artifacts = []

        for _, _, artifact in _construct_io_from_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], cls)):
            if isinstance(artifact, Artifact):
                if add_missing_path and artifact.path is None:
                    artifact.path = artifact._get_default_inputs_path()
                artifacts.append(artifact)
        return artifacts

    @classmethod
    def _get_inputs(cls, add_missing_path: bool = False) -> List[Union[Artifact, Parameter]]:
        return cls._get_artifacts(add_missing_path) + cls._get_parameters()

    @classmethod
    def _get_as_templated_arguments(cls) -> Self:
        """Returns the Input with templated values to propagate through a DAG/Steps function."""
        object_dict = {}

        for field, _, annotation in _construct_io_from_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], cls)):
            input_type = "parameters" if isinstance(annotation, Parameter) else "artifacts"
            object_dict[field] = "{{" + f"inputs.{input_type}.{annotation.name}" + "}}"

        if issubclass(cls, V1BaseModel):
            return cast(Self, cls.construct(None, **object_dict))

        assert issubclass(cls, V2BaseModel)
        return cast(Self, cls.model_construct(None, **object_dict))

    def _get_as_arguments(self) -> ModelArguments:
        params = []
        artifacts = []

        self_dict = model_dump(cast(V2BaseModel, self))

        for field, _, annotation in _construct_io_from_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], type(self))):
            # The value may be a static value (of any time) if it has a default value, so we need to serialize it
            # If it is a templated string, it will be unaffected as `"{{mystr}}" == serialize("{{mystr}}")``
            templated_value = serialize(self_dict[field])
            name = annotation.name
            assert name is not None  # guaranteed by _get_workflow_annotations

            if isinstance(annotation, Parameter):
                params.append(ModelParameter(name=name, value=templated_value))
            else:
                artifacts.append(ModelArtifact(name=name, from_=templated_value))

        return ModelArguments(parameters=params or None, artifacts=artifacts or None)


class OutputMixin:
    @classmethod
    def _get_outputs(cls, add_missing_path: bool = False) -> List[Union[Artifact, Parameter]]:
        outputs: List[Union[Artifact, Parameter]] = []

        for field, field_info, annotation in _construct_io_from_fields(
            cast(Type[V1BaseModel] | Type[V2BaseModel], cls)
        ):
            if field in {"exit_code", "result"}:
                continue
            if isinstance(annotation, Parameter):
                if annotation.default is None and field_has_default(field_info):
                    annotation.default = serialize(field_info.default)

                if add_missing_path and annotation.value_from is None:
                    annotation.value_from = ValueFrom(path=f"/tmp/hera-outputs/parameters/{annotation.name}")
            else:
                if add_missing_path and annotation.path is None:
                    annotation.path = f"/tmp/hera-outputs/artifacts/{annotation.name}"
            outputs.append(annotation)
        return outputs

    @classmethod
    def _get_output(cls, field_name: str) -> Union[Artifact, Parameter]:
        annotations = get_field_annotations(cast(Type[V1BaseModel] | Type[V2BaseModel], cls))
        annotation = annotations[field_name]
        field_info = get_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], cls))[field_name]
        output_name = get_field_name(field_name, field_info)
        if output := get_workflow_annotation(annotation):
            output = deepcopy(output)
            if not output.name:
                output.name = output_name
            return output

        # Create a Parameter from basic type annotations
        default = field_info.default if field_has_default(field_info) else MISSING
        return Parameter(name=output_name, default=default)

    def _get_as_invocator_output(self) -> List[Union[Artifact, Parameter]]:
        """Get the Output model as the output of a dag/steps template.

        This lets dags and steps hoist task/step outputs into its own outputs.
        """
        outputs: List[Union[Artifact, Parameter]] = []

        self_dict = model_dump(cast(V2BaseModel, self))

        for field, _, annotation in _construct_io_from_fields(cast(Type[V1BaseModel] | Type[V2BaseModel], type(self))):
            if field in {"exit_code", "result"}:
                continue

            templated_value = self_dict[field]  # a string such as `"{{tasks.task_a.outputs.parameter.my_param}}"`

            if isinstance(annotation, Parameter):
                annotation.value_from = ValueFrom(parameter=templated_value)
            else:
                annotation.from_ = templated_value

            outputs.append(annotation)

        return outputs
