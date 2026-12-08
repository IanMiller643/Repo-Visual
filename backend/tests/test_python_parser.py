from textwrap import dedent

from app.analysis.python_parser import parse_python


def parse(src: str, path: str = "app/x.py"):
    return parse_python(path, dedent(src))


def test_routes_with_router_prefix_and_response_model():
    pf = parse(
        """
        from fastapi import APIRouter
        router = APIRouter(prefix="/users")

        @router.get("/{user_id}", response_model=UserOut)
        def read_user(user_id: int): ...

        @router.api_route("/x", methods=["GET", "POST"])
        async def both(): ...
        """
    )
    assert pf.meta["routers"] == {"router": {"prefix": "/users", "is_app": False}}
    route = pf.symbol("read_user")
    assert route.kind == "route"
    assert route.meta["methods"] == ["GET"]
    assert route.meta["local_path"] == "/{user_id}"
    assert "UserOut" in route.meta["schema_refs"]
    assert pf.symbol("both").meta["methods"] == ["GET", "POST"]
    assert pf.role == "routes"


def test_schemas_and_orm_models():
    pf = parse(
        """
        from pydantic import BaseModel
        from sqlmodel import SQLModel
        from sqlalchemy.orm import DeclarativeBase

        class Base(DeclarativeBase): pass
        class UserIn(BaseModel): name: str
        class UserPublic(SQLModel): id: int
        class User(SQLModel, table=True): id: int
        class Item(Base):
            __tablename__ = "items"
        class Plain: pass
        """
    )
    kinds = {s.name: s.kind for s in pf.symbols}
    assert kinds == {
        "Base": "orm_base",
        "UserIn": "schema",
        "UserPublic": "schema",
        "User": "orm_model",
        "Item": "orm_model",
        "Plain": "class",
    }
    assert pf.symbol("Item").meta["tablename"] == "items"


def test_imports_type_checking_and_lazy():
    pf = parse(
        """
        import os, app.models as m
        from ..core import settings as s
        from typing import TYPE_CHECKING
        if TYPE_CHECKING:
            from app.models import User

        def f():
            from app.crud import thing
        """
    )
    os_ref, models_ref, core_ref, typing_ref, checking_ref, crud_ref = pf.imports
    assert models_ref.bindings == {"m": "app.models"} and models_ref.namespace
    assert core_ref.bindings == {"s": "settings"}
    assert models_ref.type_only is False
    assert checking_ref.spec == "app.models" and checking_ref.type_only is True
    assert crud_ref.lazy is True and not os_ref.lazy


def test_session_usage_and_db_ops():
    pf = parse(
        """
        @router.post("/")
        def create(item_in: ItemIn, session: SessionDep):
            item = Item(**item_in.model_dump())
            session.add(item)
            session.commit()
            rows = session.exec(select(Item)).all()
            session.delete(item)
            return rows
        """
    )
    route = pf.symbol("create")
    assert route.meta["session_params"] == ["session"]
    assert len(route.meta["session_call_lines"]) == 4
    ops = [(op.op, op.model) for op in route.db_ops]
    assert ops == [("write", "Item"), ("read", "Item"), ("write", "Item")]


def test_include_router_is_recorded():
    pf = parse(
        """
        from fastapi import FastAPI
        from app.api import users
        app = FastAPI()
        app.include_router(users.router, prefix="/api")
        """
    )
    assert pf.meta["routers"]["app"]["is_app"] is True
    assert pf.meta["includes"][0] == {
        "parent": "app",
        "target": "users.router",
        "prefix": "/api",
        "line": 5,
    }


def test_syntax_error_is_reported_not_raised():
    pf = parse("def broken(:\n")
    assert pf.errors and "SyntaxError" in pf.errors[0]


def test_sqlmodel_table_with_inherited_base_is_a_model():
    pf = parse("class User(UserBase, table=True):\n    id: int\n")
    assert pf.symbol("User").kind == "orm_model"


def test_router_prefix_from_a_variable_is_kept_as_placeholder():
    pf = parse(
        """
        app = FastAPI()
        router = APIRouter(prefix=f"{settings.API}/v1")
        app.include_router(api_router, prefix=settings.API_V1_STR)
        """
    )
    assert pf.meta["routers"]["router"]["prefix"] == "{API}/v1"
    assert pf.meta["includes"][0]["prefix"] == "/{API_V1_STR}"


def test_deleting_an_object_loaded_with_session_get_is_a_write():
    pf = parse(
        """
        @router.delete("/{id}")
        def delete_item(session: SessionDep, id: int):
            item = session.get(Item, id)
            session.delete(item)
        """
    )
    ops = [(op.op, op.model) for op in pf.symbol("delete_item").db_ops]
    assert ops == [("read", "Item"), ("write", "Item")]


def test_model_fields_columns_and_relationships():
    pf = parse(
        """
        import uuid
        from sqlmodel import Field, Relationship, SQLModel
        from sqlalchemy import Column, ForeignKey, Integer, String
        from sqlalchemy.orm import Mapped, mapped_column, relationship

        class Item(ItemBase, table=True):
            id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
            owner_id: uuid.UUID = Field(foreign_key="user.id", nullable=False)
            owner: "User | None" = Relationship(back_populates="items")
            note: str | None = None

        class Post(Base):
            __tablename__ = "posts"
            id = Column(Integer, primary_key=True)
            author_id = Column(Integer, ForeignKey("authors.id"))
            title: Mapped[str] = mapped_column(String(200), unique=True)
            tags: Mapped[list["Tag"]] = relationship(back_populates="post")
        """
    )
    item = {f["name"]: f for f in pf.symbol("Item").meta["fields"]}
    assert item["id"] == {"name": "id", "line": 8, "type": "UUID", "pk": True, "nullable": False}
    assert item["owner_id"]["fk"] == "user.id" and item["owner_id"]["nullable"] is False
    assert item["owner"]["relationship"] and item["owner"]["target"] == "User"
    assert item["owner"]["many"] is False and item["owner"]["back_populates"] == "items"
    assert item["note"]["type"] == "str" and item["note"]["nullable"] is True

    post = {f["name"]: f for f in pf.symbol("Post").meta["fields"]}
    assert "__tablename__" not in post
    assert post["id"]["type"] == "Integer" and post["id"]["pk"]
    assert post["author_id"]["fk"] == "authors.id" and post["author_id"]["type"] == "Integer"
    assert post["title"]["type"] == "str" and post["title"]["unique"]
    assert post["tags"]["target"] == "Tag" and post["tags"]["many"] is True
