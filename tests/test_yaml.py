from textwrap import dedent
from unittest.mock import patch

import pytest
import yaml

from hera import _yaml
from hera.workflows import Container, Step, Steps, WorkflowTemplate


def test_dump_multiline_string():
    result = _yaml.dump({"args": '\'payload={\n    "text": "example"\n}\''})
    assert result == dedent(
        """\
        args: |-
          'payload={
              "text": "example"
          }'
        """
    )


def test_dump_does_not_wrap_long_strings_by_default():
    result = _yaml.dump(
        {"args": "ref={{= sprig.trunc(7, workflow.parameters.gh-ref) }}, push={{ workflow.parameters.push }}"}
    )
    assert (
        result == "args: ref={{= sprig.trunc(7, workflow.parameters.gh-ref) }}, push={{ workflow.parameters.push }}\n"
    )


@pytest.mark.parametrize(
    "value",
    [
        "y",
        "Y",
        "yes",
        "Yes",
        "YES",
        "on",
        "On",
        "ON",
        "n",
        "N",
        "no",
        "No",
        "NO",
        "off",
        "Off",
        "OFF",
    ],
)
def test_dump_quotes_yaml_1_1_bool_aliases(value):
    result = _yaml.dump({"name": value})

    assert f"name: {value}" not in result.splitlines(), f"Argo/kubectl YAML 1.1 parses unquoted {value!r} as a boolean"
    assert f"name: '{value}'" in result.splitlines()


@pytest.mark.parametrize(
    "value",
    [
        "1e3",
        "1E3",
        "1e+3",
        "1e-3",
        "1e-5",
        "1.5e3",
        "1.e3",
        "+1e3",
        "-1e3",
        "1e03",
        "+.5",
        "-.5",
        "0X1F",
        "0o17",
        "0O17",
        "08",
        "1_0e3",
    ],
)
def test_dump_quotes_strings_that_go_yaml_resolves_as_numbers(value):
    result = _yaml.dump({"name": value})

    assert f"name: {value}" not in result.splitlines(), f"Argo/kubectl parses unquoted {value!r} as a number"
    assert f"name: '{value}'" in result.splitlines()


@pytest.mark.parametrize(
    "value",
    [
        "1e",
        "e3",
        ".e3",
        "1e3.5",
        "0x",
        "0o",
        "v1.2.3",
        "1.2.3",
        "3.12-alpine",
        "10.0.0.1",
        "abc",
        "1.2.3-rc1",
    ],
)
def test_dump_leaves_non_numeric_strings_unquoted(value):
    result = _yaml.dump({"name": value})

    assert f"name: {value}" in result.splitlines()


def test_dump_does_not_wrap_expressions_with_an_explicit_width():
    expression = "ref={{= sprig.trunc(7, workflow.parameters.gh-ref) }}, push={{ workflow.parameters.push }}"
    text = "a long plain value with spaces that PyYAML folds at the requested width"

    result = _yaml.dump({"expression": expression, "text": text}, width=40)

    assert f"expression: {expression}" in result.splitlines()
    assert f"text: {text}" not in result.splitlines()
    assert yaml.safe_load(result) == {"expression": expression, "text": text}


@pytest.mark.parametrize(
    "value",
    [
        "{{=!(inputs.parameters.text contains '{{')}}",
        "{{ open",
        "a value that holds {{ and is long enough for PyYAML to fold it at the default width",
    ],
)
def test_dump_keeps_unbalanced_braces_valid(value):
    document = {"steps": [[{"name": "a", "when": value}, {"name": "b", "template": "c"}]]}

    assert yaml.safe_load(_yaml.dump(document)) == document


def test_to_yaml_round_trips_a_step_condition_with_unbalanced_braces():
    with WorkflowTemplate(name="unbalanced", entrypoint="s") as w:
        Container(name="c", image="alpine")
        with Steps(name="s") as s:
            with s.parallel():
                Step(name="a", template="c", when="{{=!(inputs.parameters.text contains '{{')}}")
                Step(name="b", template="c")

    assert yaml.safe_load(w.to_yaml()) == w.to_dict()


def test_yaml_missing():
    with patch("hera._yaml._yaml", new=None):
        with pytest.raises(ImportError) as e:
            _yaml.dump({})

    assert "Install `hera[yaml]`" in str(e.value)
