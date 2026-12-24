"""Output types that strict structured output can and cannot express."""

import enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, RootModel


class Kind(enum.Enum):
    A = "a"
    B = "b"


class Leaf(BaseModel):
    """A leaf."""

    title: Annotated[str, Field(pattern="x", max_length=3)]
    kind: Kind
    size: int = Field(default=1, ge=0, le=9)


class Cat(BaseModel):
    type: Literal["cat"]


class Dog(BaseModel):
    type: Literal["dog"]


class Tree(BaseModel):
    main: Leaf = Field(description="The main leaf.")
    leaves: tuple[Leaf, ...] = Field(min_length=1)
    pet: Annotated[Cat | Dog, Field(discriminator="type")]
    parent: "Tree | None"


class AnyMap(BaseModel):
    values: dict[str, int]


class FixedPair(BaseModel):
    pair: tuple[int, str]


class Anything(BaseModel):
    value: Any


class Open(BaseModel, extra="allow"):
    value: int


class RootList(RootModel[list[int]]):
    pass


class RootUnion(RootModel[Cat | Dog]):
    pass


class DescribedSelfInList(BaseModel):
    children: "list[Annotated[DescribedSelfInList, Field(description='A child.')]]"


class DescribedOther(BaseModel):
    back: "Annotated[DescribedLoop, Field(description='The way back.')] | None"


class DescribedLoop(BaseModel):
    other: Annotated[DescribedOther, Field(description="The other one.")]


UNSUPPORTED = [
    AnyMap,
    FixedPair,
    Anything,
    Open,
    RootList,
    RootUnion,
    DescribedSelfInList,
    DescribedLoop,
]
