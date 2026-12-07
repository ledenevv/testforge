"""Strict schema models for versioned browser test suites."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleLocator(StrictModel):
    kind: Literal["role"]
    role: str = Field(min_length=1)
    name: str = Field(min_length=1)


class ValueLocator(StrictModel):
    kind: Literal["label", "test_id", "text"]
    value: str = Field(min_length=1)


Locator = Annotated[RoleLocator | ValueLocator, Field(discriminator="kind")]


class GotoStep(StrictModel):
    action: Literal["goto"]
    path: str


class ClickStep(StrictModel):
    action: Literal["click"]
    locator: Locator


class FillStep(StrictModel):
    action: Literal["fill"]
    locator: Locator
    value: str


class AssertVisibleStep(StrictModel):
    action: Literal["assert_visible"]
    locator: Locator


class AssertTextStep(StrictModel):
    action: Literal["assert_text"]
    locator: Locator
    text: str


class AssertUrlStep(StrictModel):
    action: Literal["assert_url"]
    path: str


WebStep = Annotated[
    GotoStep | ClickStep | FillStep | AssertVisibleStep | AssertTextStep | AssertUrlStep,
    Field(discriminator="action"),
]


class WebTest(StrictModel):
    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1)
    steps: list[WebStep] = Field(min_length=1)

    @model_validator(mode="after")
    def must_have_assert(self) -> "WebTest":
        if not any(
            step.action in {"assert_visible", "assert_text", "assert_url"}
            for step in self.steps
        ):
            raise ValueError("test must contain at least one assert step")
        return self


class WebSuite(StrictModel):
    schema_version: Literal[1]
    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1)
    tests: list[WebTest] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_test_ids(self) -> "WebSuite":
        ids = [test.id for test in self.tests]
        if len(ids) != len(set(ids)):
            raise ValueError("tests must have unique IDs")
        return self
