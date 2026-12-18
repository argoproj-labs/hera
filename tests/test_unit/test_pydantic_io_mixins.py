import sys
from typing import Annotated, List, Optional

from pydantic import AliasGenerator, ConfigDict, Field
from pydantic.alias_generators import to_snake

from hera.workflows import Artifact, Input, Output, Parameter
from hera.workflows._context import _context
from hera.workflows._meta_mixins import HeraBuildObj
from hera.workflows._runner.script_annotations_util import _save_annotated_return_outputs, map_runner_input
from hera.workflows.models import (
    Arguments as ModelArguments,
    Artifact as ModelArtifact,
    Parameter as ModelParameter,
    ValueFrom,
)
from hera.workflows.task import Task


def test_get_parameters_unannotated():
    class Foo(Input):
        foo: int
        bar: str = "a default"

    assert Foo._get_parameters() == [
        Parameter(name="foo"),
        Parameter(name="bar", default="a default"),
    ]


def test_get_parameters_with_none_default():
    class Foo(Input):
        foo: Optional[str] = None
        bar: Optional[int] = None
        baz: Optional[str]

    # `None` is a real default, so `foo` and `bar` get one (serialized to the string "null"),
    # while `baz` has no default and stays a required input parameter.
    assert Foo._get_parameters() == [
        Parameter(name="foo", default=None),
        Parameter(name="bar", default=None),
        Parameter(name="baz"),
    ]
    assert [p.default for p in Foo._get_parameters()] == ["null", "null", None]


def test_get_parameters_with_default_factory():
    class Foo(Input):
        foo: List[str] = Field(default_factory=list)

    # A `default_factory` has no static value to serialize into the template
    assert Foo._get_parameters() == [Parameter(name="foo")]


def test_get_parameters_with_pydantic_annotations():
    class Foo(Input):
        foo: Annotated[int, Field(gt=0)]
        bar: Annotated[str, Field(max_length=10)] = "a default"

    assert Foo._get_parameters() == [
        Parameter(name="foo"),
        Parameter(name="bar", default="a default"),
    ]


def test_get_parameters_annotated_with_name():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo")]
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    assert Foo._get_parameters() == [
        Parameter(name="f_oo"),
        Parameter(name="b_ar", default="a default"),
    ]


def test_get_parameters_annotated_with_description():
    class Foo(Input):
        foo: Annotated[int, Parameter(description="param foo")]
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    assert Foo._get_parameters() == [
        Parameter(name="foo", description="param foo"),
        Parameter(name="bar", default="a default", description="param bar"),
    ]


def test_get_parameters_with_multiple_annotations():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    assert Foo._get_parameters() == [
        Parameter(name="f_oo"),
        Parameter(name="bar", default="a default", description="param bar"),
    ]


def test_get_artifacts_unannotated():
    class Foo(Input):
        foo: int
        bar: str = "a default"

    assert Foo._get_artifacts(add_missing_path=True) == []


def test_get_artifacts_with_pydantic_annotations():
    class Foo(Input):
        foo: Annotated[int, Field(gt=0)]
        bar: Annotated[str, Field(max_length=10)] = "a default"

    assert Foo._get_artifacts(add_missing_path=True) == []


def test_get_artifacts_annotated_with_name():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo")]
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    assert Foo._get_artifacts(add_missing_path=True) == [Artifact(name="b_az", path="/tmp/hera-inputs/artifacts/b_az")]


def test_get_artifacts_annotated_with_description():
    class Foo(Input):
        foo: Annotated[int, Parameter(description="param foo")]
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    assert Foo._get_artifacts(add_missing_path=True) == [
        Artifact(
            name="baz",
            path="/tmp/hera-inputs/artifacts/baz",
        )
    ]


def test_get_artifacts_annotated_with_path():
    class Foo(Input):
        baz: Annotated[str, Artifact(path="/tmp/hera-inputs/artifacts/bishbosh")]

    assert Foo._get_artifacts(add_missing_path=True) == [
        Artifact(name="baz", path="/tmp/hera-inputs/artifacts/bishbosh")
    ]


def test_get_artifacts_annotated_do_not_add_path():
    class Foo(Input):
        baz: Annotated[str, Artifact()]

    assert Foo._get_artifacts(add_missing_path=False) == [Artifact(name="baz")]


def test_get_artifacts_with_multiple_annotations():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    assert Foo._get_artifacts(add_missing_path=True) == [Artifact(name="baz", path="/tmp/hera-inputs/artifacts/baz")]


def test_get_as_arguments_unannotated():
    class Foo(Input):
        foo: int
        bar: str = "a default"

    foo = Foo(foo=1)
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        parameters=[
            ModelParameter(name="foo", value="1"),
            ModelParameter(name="bar", value="a default"),
        ],
    )


def test_get_as_arguments_unannotated_v1():
    if sys.version_info >= (3, 14):
        from hera.workflows.io.v2 import (
            Input as InputV1,
        )
    else:
        from hera.workflows.io.v1 import (
            Input as InputV1,
        )

    class Foo(InputV1):
        foo: int
        bar: str = "a default"

    foo = Foo(foo=1)
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        parameters=[
            ModelParameter(name="foo", value="1"),
            ModelParameter(name="bar", value="a default"),
        ],
    )


def test_get_as_arguments_with_pydantic_annotations():
    class Foo(Input):
        foo: Annotated[int, Field(gt=0)]
        bar: Annotated[str, Field(max_length=10)] = "a default"

    foo = Foo(foo=1)
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        parameters=[
            ModelParameter(name="foo", value="1"),
            ModelParameter(name="bar", value="a default"),
        ]
    )


def test_get_as_arguments_annotated_with_name():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo")]
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    foo = Foo(foo=1, baz="previous step")
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        artifacts=[
            ModelArtifact(name="b_az", from_="previous step"),
        ],
        parameters=[
            ModelParameter(name="f_oo", value="1"),
            ModelParameter(name="b_ar", value="a default"),
        ],
    )


def test_get_as_arguments_annotated_with_description():
    class Foo(Input):
        foo: Annotated[int, Parameter(description="param foo")]
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    foo = Foo(foo=1, baz="previous step")
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        artifacts=[
            ModelArtifact(name="baz", from_="previous step"),
        ],
        parameters=[
            ModelParameter(name="foo", value="1"),
            ModelParameter(name="bar", value="a default"),
        ],
    )


def test_get_as_arguments_with_multiple_annotations():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    foo = Foo(foo=1, baz="previous step")
    parameters = foo._get_as_arguments()

    assert parameters == ModelArguments(
        artifacts=[
            ModelArtifact(name="baz", from_="previous step"),
        ],
        parameters=[
            ModelParameter(name="f_oo", value="1"),
            ModelParameter(name="bar", value="a default"),
        ],
    )


def test_get_as_templated_arguments_unannotated():
    class Foo(Input):
        foo: int
        bar: str = "a default"

    templated_arguments = Foo._get_as_templated_arguments()

    assert templated_arguments == Foo.model_construct(
        foo="{{inputs.parameters.foo}}",
        bar="{{inputs.parameters.bar}}",
    )


def test_get_as_templated_arguments_with_pydantic_annotations():
    class Foo(Input):
        foo: Annotated[int, Field(gt=0)]
        bar: Annotated[str, Field(max_length=10)] = "a default"

    templated_arguments = Foo._get_as_templated_arguments()

    assert templated_arguments == Foo.model_construct(
        foo="{{inputs.parameters.foo}}",
        bar="{{inputs.parameters.bar}}",
    )


def test_get_as_templated_arguments_annotated_with_name():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo")]
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    templated_arguments = Foo._get_as_templated_arguments()

    assert templated_arguments == Foo.model_construct(
        foo="{{inputs.parameters.f_oo}}",
        bar="{{inputs.parameters.b_ar}}",
        baz="{{inputs.artifacts.b_az}}",
    )


def test_get_as_templated_arguments_annotated_with_description():
    class Foo(Input):
        foo: Annotated[int, Parameter(description="param foo")]
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    templated_arguments = Foo._get_as_templated_arguments()

    assert templated_arguments == Foo.model_construct(
        foo="{{inputs.parameters.foo}}",
        bar="{{inputs.parameters.bar}}",
        baz="{{inputs.artifacts.baz}}",
    )


def test_get_as_templated_arguments_with_multiple_annotations():
    class Foo(Input):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    templated_arguments = Foo._get_as_templated_arguments()

    assert templated_arguments == Foo.model_construct(
        foo="{{inputs.parameters.f_oo}}",
        bar="{{inputs.parameters.bar}}",
        baz="{{inputs.artifacts.baz}}",
    )


def test_get_outputs_no_path_unannotated():
    class Foo(Output):
        foo: int
        fum: int = 5
        bar: str = "a default"

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="foo"),
        Parameter(name="fum", default=5),
        Parameter(name="bar", default="a default"),
    ]


def test_get_outputs_no_path_with_none_default():
    class Foo(Output):
        foo: Optional[str] = None
        bar: Optional[str]

    assert Foo._get_outputs() == [
        Parameter(name="foo", default=None),
        Parameter(name="bar"),
    ]
    assert [p.default for p in Foo._get_outputs()] == ["null", None]


def test_get_output_with_none_default():
    class Foo(Output):
        foo: Optional[str] = None
        bar: Optional[str]

    assert Foo._get_output("foo") == Parameter(name="foo", default=None)
    assert Foo._get_output("bar") == Parameter(name="bar")


def test_get_outputs_no_path_with_pydantic_annotations():
    class Foo(Output):
        foo: Annotated[int, Field(gt=0)]
        fum: Annotated[int, Field(lt=1000)] = 5
        bar: Annotated[str, Field(max_length=10)] = "a default"

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="foo"),
        Parameter(name="fum", default=5),
        Parameter(name="bar", default="a default"),
    ]


def test_get_outputs_no_path_annotated_with_name():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo")]
        fum: Annotated[int, Parameter(name="f_um")] = 5
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="f_oo"),
        Parameter(name="f_um", default=5),
        Parameter(name="b_ar", default="a default"),
        Artifact(name="b_az"),
    ]


def test_get_outputs_no_path_annotated_with_path():
    class Foo(Output):
        foo: Annotated[int, Parameter(value_from=ValueFrom(path="/tmp/one"))]
        fum: Annotated[int, Parameter(value_from=ValueFrom(path="/tmp/two"))] = 5
        bar: Annotated[str, Parameter(value_from=ValueFrom(path="/tmp/three"))] = "a default"
        baz: Annotated[str, Artifact(path="/tmp/four")]

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(path="/tmp/one")),
        Parameter(name="fum", default=5, value_from=ValueFrom(path="/tmp/two")),
        Parameter(name="bar", default="a default", value_from=ValueFrom(path="/tmp/three")),
        Artifact(name="baz", path="/tmp/four"),
    ]


def test_get_outputs_no_path_annotated_with_description():
    class Foo(Output):
        foo: Annotated[int, Parameter(description="param foo")]
        fum: Annotated[int, Parameter(description="param fum")] = 5
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="foo", description="param foo"),
        Parameter(name="fum", description="param fum", default=5),
        Parameter(name="bar", default="a default", description="param bar"),
        Artifact(name="baz"),
    ]


def test_get_outputs_no_path_with_multiple_annotations():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        fum: Annotated[int, Field(lt=10000), Parameter(name="f_um")] = 5
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    parameters = Foo._get_outputs()

    assert parameters == [
        Parameter(name="f_oo"),
        Parameter(name="f_um", default=5),
        Parameter(name="bar", default="a default", description="param bar"),
        Artifact(name="baz"),
    ]


def test_get_outputs_add_path_unannotated():
    class Foo(Output):
        foo: int
        fum: int = 5
        bar: str = "a default"

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/foo")),
        Parameter(name="fum", default=5, value_from=ValueFrom(path="/tmp/hera-outputs/parameters/fum")),
        Parameter(name="bar", default="a default", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/bar")),
    ]


def test_get_outputs_add_path_with_pydantic_annotations():
    class Foo(Output):
        foo: Annotated[int, Field(gt=0)]
        fum: Annotated[int, Field(lt=1000)] = 5
        bar: Annotated[str, Field(max_length=10)] = "a default"

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/foo")),
        Parameter(name="fum", default=5, value_from=ValueFrom(path="/tmp/hera-outputs/parameters/fum")),
        Parameter(name="bar", default="a default", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/bar")),
    ]


def test_get_outputs_add_path_annotated_with_name():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo")]
        fum: Annotated[int, Parameter(name="f_um")] = 5
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="f_oo", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/f_oo")),
        Parameter(name="f_um", default=5, value_from=ValueFrom(path="/tmp/hera-outputs/parameters/f_um")),
        Parameter(name="b_ar", default="a default", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/b_ar")),
        Artifact(name="b_az", path="/tmp/hera-outputs/artifacts/b_az"),
    ]


def test_get_outputs_add_path_annotated_with_path():
    class Foo(Output):
        foo: Annotated[int, Parameter(value_from=ValueFrom(path="/tmp/one"))]
        fum: Annotated[int, Parameter(value_from=ValueFrom(path="/tmp/two"))] = 5
        bar: Annotated[str, Parameter(value_from=ValueFrom(path="/tmp/three"))] = "a default"
        baz: Annotated[str, Artifact(path="/tmp/four")]

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(path="/tmp/one")),
        Parameter(name="fum", default=5, value_from=ValueFrom(path="/tmp/two")),
        Parameter(name="bar", default="a default", value_from=ValueFrom(path="/tmp/three")),
        Artifact(name="baz", path="/tmp/four"),
    ]


def test_get_outputs_add_path_annotated_with_description():
    class Foo(Output):
        foo: Annotated[int, Parameter(description="param foo")]
        fum: Annotated[int, Parameter(description="param fum")] = 5
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="foo", description="param foo", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/foo")),
        Parameter(
            name="fum",
            description="param fum",
            default=5,
            value_from=ValueFrom(path="/tmp/hera-outputs/parameters/fum"),
        ),
        Parameter(
            name="bar",
            default="a default",
            description="param bar",
            value_from=ValueFrom(path="/tmp/hera-outputs/parameters/bar"),
        ),
        Artifact(name="baz", path="/tmp/hera-outputs/artifacts/baz"),
    ]


def test_get_outputs_add_path_with_multiple_annotations():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        fum: Annotated[int, Field(lt=10000), Parameter(name="f_um")] = 5
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    parameters = Foo._get_outputs(add_missing_path=True)

    assert parameters == [
        Parameter(name="f_oo", value_from=ValueFrom(path="/tmp/hera-outputs/parameters/f_oo")),
        Parameter(name="f_um", default=5, value_from=ValueFrom(path="/tmp/hera-outputs/parameters/f_um")),
        Parameter(
            name="bar",
            default="a default",
            description="param bar",
            value_from=ValueFrom(path="/tmp/hera-outputs/parameters/bar"),
        ),
        Artifact(name="baz", path="/tmp/hera-outputs/artifacts/baz"),
    ]


def test_get_as_invocator_output_unannotated():
    class Foo(Output):
        foo: int
        bar: str = "a default"

    foo = Foo.model_construct(foo="{{...foo}}", bar="{{...bar}}")
    parameters = foo._get_as_invocator_output()

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(parameter="{{...foo}}")),
        Parameter(name="bar", value_from=ValueFrom(parameter="{{...bar}}")),
    ]


def test_get_as_invocator_output_with_pydantic_annotations():
    class Foo(Output):
        foo: Annotated[int, Field(gt=0)]
        bar: Annotated[str, Field(max_length=10)] = "a default"

    foo = Foo.model_construct(foo="{{...foo}}", bar="{{...bar}}")
    parameters = foo._get_as_invocator_output()

    assert parameters == [
        Parameter(name="foo", value_from=ValueFrom(parameter="{{...foo}}")),
        Parameter(name="bar", value_from=ValueFrom(parameter="{{...bar}}")),
    ]


def test_get_as_invocator_output_annotated_with_name():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo")]
        bar: Annotated[str, Parameter(name="b_ar")] = "a default"
        baz: Annotated[str, Artifact(name="b_az")]

    foo = Foo.model_construct(foo="{{...foo}}", bar="{{...bar}}", baz="{{...baz}}")
    parameters = foo._get_as_invocator_output()

    assert parameters == [
        Parameter(name="f_oo", value_from=ValueFrom(parameter="{{...foo}}")),
        Parameter(name="b_ar", value_from=ValueFrom(parameter="{{...bar}}")),
        Artifact(name="b_az", from_="{{...baz}}"),
    ]


def test_get_as_invocator_output_annotated_with_description():
    class Foo(Output):
        foo: Annotated[int, Parameter(description="param foo")]
        bar: Annotated[str, Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Artifact()]

    foo = Foo.model_construct(foo="{{...foo}}", bar="{{...bar}}", baz="{{...baz}}")
    parameters = foo._get_as_invocator_output()

    assert parameters == [
        Parameter(name="foo", description="param foo", value_from=ValueFrom(parameter="{{...foo}}")),
        Parameter(name="bar", description="param bar", value_from=ValueFrom(parameter="{{...bar}}")),
        Artifact(name="baz", from_="{{...baz}}"),
    ]


def test_get_as_invocator_output_with_multiple_annotations():
    class Foo(Output):
        foo: Annotated[int, Parameter(name="f_oo"), Field(gt=0)]
        bar: Annotated[str, Field(max_length=10), Parameter(description="param bar")] = "a default"
        baz: Annotated[str, Field(max_length=15), Artifact()]

    foo = Foo.model_construct(foo="{{...foo}}", bar="{{...bar}}", baz="{{...baz}}")
    parameters = foo._get_as_invocator_output()

    assert parameters == [
        Parameter(name="f_oo", value_from=ValueFrom(parameter="{{...foo}}")),
        Parameter(name="bar", description="param bar", value_from=ValueFrom(parameter="{{...bar}}")),
        Artifact(name="baz", from_="{{...baz}}"),
    ]


def test_input_alias_generator_and_field_alias():
    class Foo(Input):
        model_config = ConfigDict(alias_generator=lambda x: to_snake(x).replace("_", "-"))

        input_greeting: str = "hello"
        annotated_param: Annotated[str, Parameter(description="desc")] = "world"
        explicit_param: Annotated[str, Parameter(name="custom_name")] = "stay"
        aliased_field: str = Field(alias="explicit-alias", default="val")
        my_artifact: Annotated[str, Artifact()]

    assert Foo._get_parameters() == [
        Parameter(name="input-greeting", default="hello"),
        Parameter(name="annotated-param", default="world", description="desc"),
        Parameter(name="custom_name", default="stay"),
        Parameter(name="explicit-alias", default="val"),
    ]
    assert Foo._get_artifacts(add_missing_path=True) == [
        Artifact(name="my-artifact", path="/tmp/hera-inputs/artifacts/my-artifact"),
    ]

    templated = Foo._get_as_templated_arguments()
    assert templated.input_greeting == "{{inputs.parameters.input-greeting}}"
    assert templated.annotated_param == "{{inputs.parameters.annotated-param}}"
    assert templated.explicit_param == "{{inputs.parameters.custom_name}}"
    assert templated.aliased_field == "{{inputs.parameters.explicit-alias}}"
    assert templated.my_artifact == "{{inputs.artifacts.my-artifact}}"

    instance = Foo(
        input_greeting="hi",
        annotated_param="there",
        explicit_param="keep",
        aliased_field="v",
        my_artifact="art",
    )
    assert instance._get_as_arguments() == ModelArguments(
        parameters=[
            ModelParameter(name="input-greeting", value="hi"),
            ModelParameter(name="annotated-param", value="there"),
            ModelParameter(name="custom_name", value="keep"),
            ModelParameter(name="explicit-alias", value="v"),
        ],
        artifacts=[ModelArtifact(name="my-artifact", from_="art")],
    )


def test_output_alias_generator_and_serialization_alias():
    class MyOutput(Output):
        model_config = ConfigDict(
            alias_generator=AliasGenerator(
                serialization_alias=lambda x: to_snake(x).replace("_", "-"),
            )
        )

        container_greeting: Annotated[
            str,
            Parameter(value_from=ValueFrom(path="/tmp/hello_world.txt")),
        ]
        plain_output: str = "done"
        explicit_output: Annotated[str, Parameter(name="explicit_name")] = "ok"
        output_artifact: Annotated[str, Artifact()]

    assert MyOutput._get_outputs(add_missing_path=True) == [
        Parameter(name="container-greeting", value_from=ValueFrom(path="/tmp/hello_world.txt")),
        Parameter(
            name="plain-output",
            default="done",
            value_from=ValueFrom(path="/tmp/hera-outputs/parameters/plain-output"),
        ),
        Parameter(
            name="explicit_name",
            default="ok",
            value_from=ValueFrom(path="/tmp/hera-outputs/parameters/explicit_name"),
        ),
        Artifact(name="output-artifact", path="/tmp/hera-outputs/artifacts/output-artifact"),
    ]
    assert MyOutput._get_output("container_greeting") == Parameter(
        name="container-greeting", value_from=ValueFrom(path="/tmp/hello_world.txt")
    )
    assert MyOutput._get_output("plain_output") == Parameter(name="plain-output", default="done")
    assert MyOutput._get_output("explicit_output") == Parameter(name="explicit_name")
    assert MyOutput._get_output("output_artifact") == Artifact(name="output-artifact")

    hoisted = MyOutput.model_construct(
        container_greeting="{{tasks.a.outputs.parameters.container-greeting}}",
        plain_output="{{tasks.a.outputs.parameters.plain-output}}",
        explicit_output="{{tasks.a.outputs.parameters.explicit_name}}",
        output_artifact="{{tasks.a.outputs.artifacts.output-artifact}}",
    )
    assert hoisted._get_as_invocator_output() == [
        Parameter(
            name="container-greeting",
            value_from=ValueFrom(parameter="{{tasks.a.outputs.parameters.container-greeting}}"),
        ),
        Parameter(
            name="plain-output",
            value_from=ValueFrom(parameter="{{tasks.a.outputs.parameters.plain-output}}"),
        ),
        Parameter(
            name="explicit_name",
            value_from=ValueFrom(parameter="{{tasks.a.outputs.parameters.explicit_name}}"),
        ),
        Artifact(name="output-artifact", from_="{{tasks.a.outputs.artifacts.output-artifact}}"),
    ]


def test_subnode_output_attribute_uses_field_alias():
    class MyOutput(Output):
        model_config = ConfigDict(alias_generator=lambda x: to_snake(x).replace("_", "-"))

        container_greeting: Annotated[str, Parameter(value_from=ValueFrom(path="/tmp/hello.txt"))]
        plain_output: str = "ok"
        my_artifact: Annotated[str, Artifact()]

    task = Task(name="my-task", template="tmpl")
    task._build_obj = HeraBuildObj(subnode_type="tasks", output_class=MyOutput)

    _context.declaring = True
    try:
        assert task.container_greeting == "{{tasks.my-task.outputs.parameters.container-greeting}}"
        assert task.plain_output == "{{tasks.my-task.outputs.parameters.plain-output}}"
        assert task.my_artifact == "{{tasks.my-task.outputs.artifacts.my-artifact}}"
    finally:
        _context.declaring = False


def test_runner_io_roundtrip_with_alias_generator(tmp_path, monkeypatch):
    monkeypatch.setenv("hera__outputs_directory", str(tmp_path))

    class MyInput(Input):
        model_config = ConfigDict(alias_generator=lambda x: to_snake(x).replace("_", "-"))

        input_value: int
        annotated_msg: Annotated[str, Parameter(description="msg")]

    class MyOutput(Output):
        model_config = ConfigDict(alias_generator=lambda x: to_snake(x).replace("_", "-"))

        doubled_value: int
        greeting_text: Annotated[str, Parameter(description="out")]

    mapped = map_runner_input(MyInput, {"input-value": "21", "annotated-msg": "hello"})
    assert mapped.input_value == 21
    assert mapped.annotated_msg == "hello"

    result = MyOutput(doubled_value=mapped.input_value * 2, greeting_text=mapped.annotated_msg)
    _save_annotated_return_outputs(result, [MyOutput])
    assert (tmp_path / "parameters" / "doubled-value").read_text() == "42"
    assert (tmp_path / "parameters" / "greeting-text").read_text() == "hello"


def test_v1_input_output_alias_generator():
    if sys.version_info >= (3, 14):
        return
    from hera.workflows.io.v1 import (
        Input as InputV1,
        Output as OutputV1,
    )

    class MyV1Input(InputV1):
        class Config(InputV1.Config):
            alias_generator = lambda s: s.replace("_", "-")  # noqa: E731

        my_param: str = "abc"

    class MyV1Output(OutputV1):
        class Config(OutputV1.Config):
            alias_generator = lambda s: s.replace("_", "-")  # noqa: E731

        my_out: str = "xyz"

    assert MyV1Input._get_parameters() == [Parameter(name="my-param", default="abc")]
    assert MyV1Output._get_outputs() == [Parameter(name="my-out", default="xyz")]
    assert MyV1Output._get_output("my_out") == Parameter(name="my-out", default="xyz")
