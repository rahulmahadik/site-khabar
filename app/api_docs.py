"""The API pages: a schema, a page in the console and docs/api.md, all from words/api.toml.

uv run python -m app.api_docs writes docs/api.md again.
"""

import json
import tomllib
from inspect import signature
from pathlib import Path
from typing import get_args

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from app import hooks, tools, watch
from app.auth import signed_in
from app.templating import templates

HERE = Path(__file__).parent
WORDS = tomllib.loads((HERE / "words" / "api.toml").read_text("utf-8"))
GUIDE = HERE.parent / "docs" / "api.md"
SECRET, KEY_OF_THE_CALL, NOTHING = "secret", "key of the call", "nothing"
# Asked from the page itself. Only this one, because it shows and changes nothing.
SAFE_TO_TRY = "/health"
# Sarvam does not sign these, so each call has a random key of its own.
OWN_KEY = ("/hooks/alert-call", "/hooks/call-back")

router = APIRouter(dependencies=[Depends(signed_in)])
ROUTES = {route.path: route for part in (tools.router, hooks.router, hooks.results, watch.router) for route in part.routes}


def shape_of(path: str) -> type[BaseModel] | None:
    """What the endpoint reads, taken from the code and not written down twice."""
    for given in signature(ROUTES[path].endpoint).parameters.values():
        kind = next(iter(get_args(given.annotation)), given.annotation)
        if isinstance(kind, type) and issubclass(kind, BaseModel):
            return kind
    return None


def proof_for(path: str) -> str:
    return NOTHING if path == SAFE_TO_TRY else KEY_OF_THE_CALL if path in OWN_KEY else SECRET


def kind_of(field: dict) -> tuple[str, list[str]]:
    """The type and the allowed words. A field that may be null is shown as what it otherwise is."""
    field = next((one for one in field.get("anyOf", []) if one.get("type") != "null"), field)
    choices = [str(one) for one in field.get("enum", [])]
    return field.get("type", "object"), choices


def endpoint(told: dict) -> dict:
    path, shape = told["path"], shape_of(told["path"])
    fields, needed = [], set()
    if shape:
        schema = shape.model_json_schema()
        needed = set(schema.get("required", []))
        for name, field in schema["properties"].items():
            kind, choices = kind_of(field)
            meaning = told.get("fields", {}).get(name) or WORDS["fields"][name]
            fields.append({"name": name, "kind": kind, "choices": choices, "needed": name in needed, "means": meaning})
    proof = proof_for(path)
    codes = {SECRET: ["401", "503"], KEY_OF_THE_CALL: ["401"], NOTHING: []}[proof] + told.get("errors", [])
    gives = told.get("gives") or ({"ok": True} if path.startswith("/hooks/") else {"status": "done", "say": "…", "draft_id": "", "next_draft_id": ""})
    return {
        "path": path, "method": next(iter(ROUTES[path].methods)), "group": told["group"], "name": told["name"], "does": told["does"],
        "proof": proof, "fields": fields, "example": told.get("example"), "gives": gives,
        "errors": {code: errors_of(path)[code] for code in sorted(codes)},
    }


def errors_of(path: str) -> dict[str, str]:
    if path in OWN_KEY:
        return WORDS["errors"] | {"401": "The key is not the one of this call"}
    if path == "/hooks/call-end":
        return WORDS["errors"] | {"401": "The secret or the signature is wrong, or the signature is too old"}
    return WORDS["errors"]


ENDPOINTS = [endpoint(told) for told in WORDS["endpoint"]]
GROUPS = {group: [one for one in ENDPOINTS if one["group"] == group] for group in dict.fromkeys(one["group"] for one in ENDPOINTS)}


def field_schema(field: dict) -> dict:
    return {"type": field["kind"], "description": field["means"]} | ({"enum": field["choices"]} if field["choices"] else {})


def operation(one: dict) -> dict:
    replies = {"200": {"description": "The answer", "content": {"application/json": {"example": one["gives"]}}}}
    replies |= {code: {"description": why} for code, why in one["errors"].items()}
    if one["path"] == SAFE_TO_TRY:
        replies["503"] = {"description": "Nothing can be saved now"}
    said = {
        "tags": [one["group"]], "summary": one["name"], "description": one["does"], "operationId": one["path"].strip("/").replace("/", "-"),
        "security": [{"secret": []}] if one["proof"] == SECRET else [], "responses": replies,
    }
    if one["fields"]:
        body = {"type": "object", "properties": {field["name"]: field_schema(field) for field in one["fields"]}}
        needed = [field["name"] for field in one["fields"] if field["needed"]]
        body |= {"required": needed} if needed else {}
        said["requestBody"] = {"content": {"application/json": {"schema": body, "example": one["example"]}}}
    return said


def schema() -> dict:
    return {
        "openapi": "3.1.0",
        "info": {"title": "Site Khabar", "version": "1", "description": "\n\n".join([WORDS["about"], *WORDS["rules"]])},
        "tags": [{"name": group} for group in GROUPS],
        "paths": {one["path"]: {one["method"].lower(): operation(one)} for one in ENDPOINTS},
        "components": {"securitySchemes": {"secret": {"type": "http", "scheme": "bearer", "description": "AGENT_SECRET from .env"}}},
    }


def as_json(given: dict) -> str:
    return json.dumps(given, ensure_ascii=False, indent=2)


# Where people who know other APIs look first.
@router.get("/docs")
@router.get("/redoc")
@router.get("/swagger")
def to_the_api_page() -> RedirectResponse:
    return RedirectResponse("/api-docs", 303)


@router.get("/api-docs")
def api_page(request: Request):
    if request.app.state.demo:
        # Anybody can open it there, so it has no menu and shows nothing of a site.
        del request.state.role
    page = {"groups": GROUPS, "words": WORDS, "as_json": as_json, "safe": SAFE_TO_TRY if request.app.state.demo else ""}
    return templates.TemplateResponse(request, "api.html", page)


@router.get("/api-docs/openapi.json")
def api_schema() -> JSONResponse:
    return JSONResponse(schema())


def guide() -> str:
    lines = ["# API", "", WORDS["about"], ""]
    lines += [
        "This page is written by `uv run python -m app.api_docs`. The console shows the same under `/api-docs`, in the demo without a sign in, and the schema for "
        "other programs under `/api-docs/openapi.json`. [Connect a phone agent](phone-agent.md) shows how to set the tools up in Sarvam.", "",
    ]
    lines += [f"- {rule}" for rule in WORDS["rules"]]
    lines += ["", "Except where it says otherwise, a request needs `Authorization: Bearer <AGENT_SECRET>`.", ""]
    lines += ["## The answer of a tool", "", "| Field | What it is |", "| --- | --- |"]
    lines += [f"| `{name}` | {means} |" for name, means in WORDS["answer"].items()]
    lines += ["", "| Status | What it means |", "| --- | --- |", *(f"| `{name}` | {means} |" for name, means in WORDS["statuses"].items()), ""]
    for group, endpoints in GROUPS.items():
        lines += [f"## {group}", ""]
        for one in endpoints:
            lines += [f"### {one['name']}", "", f"`{one['method']} {one['path']}`", "", one["does"], ""]
            if one["fields"]:
                lines += ["| Field | Type | What it is |", "| --- | --- | --- |"]
                for field in one["fields"]:
                    kind = " or ".join(f"`{choice}`" for choice in field["choices"] if choice) or field["kind"]
                    lines.append(f"| `{field['name']}`{', needed' if field['needed'] else ''} | {kind} | {field['means']} |")
                lines += ["", "```json", as_json(one["example"]), "```", ""]
            lines += ["Answer:", "", "```json", as_json(one["gives"]), "```", ""]
            if one["errors"]:
                lines += [*(f"- **{code}:** {why}" for code, why in one["errors"].items()), ""]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    GUIDE.write_text(guide(), "utf-8")
