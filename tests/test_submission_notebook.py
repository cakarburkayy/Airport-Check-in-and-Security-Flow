"""Check that the standalone submission still matches the project sources."""

import ast
import re
import symtable
from base64 import b64decode
from pathlib import Path

import nbformat
import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULES = ("config", "model", "monitor", "plots", "analysis", "validation", "animation")


@pytest.fixture(scope="module")
def notebook():
    book = nbformat.read(ROOT / "notebooks" / "Airport_Checkin_Security.ipynb", as_version=4)
    nbformat.validate(book)
    return book


class _StandaloneImports(ast.NodeTransformer):
    """Resolve project imports in the shared notebook namespace."""

    def visit_ImportFrom(self, node):
        if node.level:
            return [
                ast.Assign(
                    targets=[ast.Name(id=alias.asname, ctx=ast.Store())],
                    value=ast.Name(id=alias.name, ctx=ast.Load()),
                )
                for alias in node.names if alias.asname
            ]
        if node.module == "__future__":
            return None
        return node


@pytest.mark.parametrize("name", MODULES)
def test_embedded_module_matches_repository(notebook, name):
    cell = next(cell for cell in notebook.cells if cell.id == f"source-{name}")
    path = ROOT / "src" / "airport_sim" / f"{name}.py"
    original = _StandaloneImports().visit(ast.parse(path.read_text(encoding="utf-8")))
    assert ast.dump(ast.parse(cell.source)) == ast.dump(original)


def test_section_order_and_embedded_event_graph(notebook):
    sections = [
        int(match[1]) for cell in notebook.cells if cell.cell_type == "markdown"
        if (match := re.match(r"## (\d+)[.]", cell.source))
    ]
    assert sections == list(range(1, 11))
    cell = next(cell for cell in notebook.cells if cell.id == "submission-graph")
    assert "(attachment:event_graph.png)" in cell.source
    image = b64decode(cell.attachments["event_graph.png"]["image/png"])
    assert image == (ROOT / "docs" / "event_graph" / "event_graph.png").read_bytes()


def test_tutorial_cells_keep_embedded_functions_and_classes_available(notebook):
    code_cells = [cell for cell in notebook.cells if cell.cell_type == "code"]
    module_cells = [cell for cell in code_cells if cell.id.startswith("source-")]
    definitions = {
        statement.name
        for cell in module_cells
        for statement in ast.parse(cell.source).body
        if isinstance(statement, (ast.FunctionDef, ast.ClassDef))
    }
    for cell in code_cells:
        for node in ast.walk(ast.parse(cell.source)):
            if isinstance(node, ast.ImportFrom):
                assert not node.level and not node.module.startswith("airport_sim"), cell.id
            elif isinstance(node, ast.Import):
                assert all(not alias.name.startswith("airport_sim") for alias in node.names), cell.id
        if not cell.id.startswith("source-"):
            namespace = symtable.symtable(cell.source, cell.id, "exec")
            assigned = {symbol.get_name() for symbol in namespace.get_symbols() if symbol.is_assigned()}
            assert not (assigned & definitions), cell.id
