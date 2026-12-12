"""The payload-field tables that input validation and ``--help`` share.

A payload-accepting command owns one field table next to its validator: the
validator accepts exactly the table's top-level keys (its allowed-key set is
derived from the table), and ``--help`` renders exactly the table's rows, so a
field added or renamed in one place moves the other with it. This module owns
only the row type and the renderer; the tables live beside the validation code
they feed.
"""

from typing import List, NamedTuple, Tuple


class FieldHelp(NamedTuple):
    """One payload field: name, type, required-ness, one-line rule, nested keys.

    ``required`` is a short phrase, not a boolean: ``"required"``,
    ``"optional"``, ``"with id"``, ``"1-3 together"`` — whatever the command's
    rule says in as few words as possible.
    """

    name: str
    type: str
    required: str
    rule: str
    fields: "Tuple[FieldHelp, ...]" = ()


def render_field_help(fields: Tuple[FieldHelp, ...], indent: str = "    ") -> str:
    """Render the table: one row per field, nested keys two spaces deeper."""
    return "\n".join(_field_help_lines(fields, indent))


def _field_help_lines(fields: Tuple[FieldHelp, ...], indent: str) -> List[str]:
    lines: List[str] = []
    for field in fields:
        lines.append(f"{indent}{field.name} ({field.type}, {field.required}): {field.rule}")
        lines.extend(_field_help_lines(field.fields, indent + "  "))
    return lines
