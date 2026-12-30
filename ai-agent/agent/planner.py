"""Turn natural-language instructions into validated browser action plans."""

import json
import re

from agent.ai_client import AIClient


SUPPORTED_ACTIONS = {
    "update_task_status",
    "create_task",
    "delete_task",
    "search_tasks",
}
VALID_STATUSES = {"To Do", "In Progress", "Done"}
VALID_PRIORITIES = {"Low", "Medium", "High"}
VALID_FILTERS = {"title", "priority", "status"}
TASK_COUNTS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}


class PlanValidationError(ValueError):
    """Raised when the model response is not a valid action plan."""


class ActionPlanner:
    """Ask the AI client for a JSON plan and validate it before returning."""

    def __init__(self, ai_client: AIClient):
        self.ai_client = ai_client

    def create_plan(self, instruction: str) -> dict:
        """Convert a user's instruction into a validated action dictionary."""
        if not instruction.strip():
            raise PlanValidationError("Enter an instruction before creating a plan.")

        requested_count = self._extract_task_count(instruction)
        if requested_count is not None:
            self._validate_count(requested_count)
        prompt = f"""Convert the user's browser automation instruction into one action plan.
Return only valid JSON. Do not include Markdown fences or any explanation.

Use exactly one of these action names and fields:
- update_task_status: action, filters, new_status
- create_task: action, title, count, and optionally description, priority, status
- delete_task: action, filters
- search_tasks: action, filters (use an empty object when there are no filters)

For create_task, preserve an explicitly provided task title. If no title is given,
use the base title "Task". The count must preserve the number of tasks requested.
Use count 1 if the user asks for a task without specifying a quantity.
The filters object may contain title, priority, and/or status.
Statuses must be exactly: To Do, In Progress, Done.
Priorities must be exactly: Low, Medium, High.
For update_task_status, filters must identify at least one task criterion.

Example JSON:
{{
  "action": "update_task_status",
  "filters": {{"priority": "High", "status": "To Do"}},
  "new_status": "In Progress"
}}

User instruction:
{instruction}
"""
        response_text = self.ai_client.send_instruction(prompt)
        plan = self._parse_and_validate(response_text)
        if plan["action"] == "create_task":
            plan["count"] = requested_count if requested_count is not None else 1
        return plan

    @staticmethod
    def _extract_task_count(instruction: str) -> int | None:
        """Find a numeric or written quantity immediately before 'task(s)'."""
        number_words = "|".join(TASK_COUNTS)
        match = re.search(
            rf"\b(?P<count>\d+|{number_words})\s+(?:new\s+)?tasks?\b",
            instruction,
            flags=re.IGNORECASE,
        )
        if match is None:
            return None

        count_text = match.group("count").lower()
        if count_text.isdigit():
            return int(count_text)
        return TASK_COUNTS[count_text]

    def _parse_and_validate(self, response_text: str) -> dict:
        try:
            plan = json.loads(response_text)
        except json.JSONDecodeError as error:
            raise PlanValidationError(
                f"The model response is not valid JSON (line {error.lineno}, "
                f"column {error.colno}). Ask the model to return JSON only."
            ) from error

        if not isinstance(plan, dict):
            raise PlanValidationError("The action plan must be a JSON object.")

        action = plan.get("action")
        if not isinstance(action, str) or action not in SUPPORTED_ACTIONS:
            supported = ", ".join(sorted(SUPPORTED_ACTIONS))
            raise PlanValidationError(
                f"Unsupported or missing action {action!r}. Supported actions: {supported}."
            )

        required_fields = {
            "update_task_status": {"filters", "new_status"},
            "create_task": set(),
            "delete_task": {"filters"},
            "search_tasks": {"filters"},
        }[action]
        missing_fields = required_fields - plan.keys()
        if missing_fields:
            raise PlanValidationError(
                f"Action {action!r} is missing required field(s): "
                + ", ".join(sorted(missing_fields))
                + "."
            )

        allowed_fields = {
            "update_task_status": {"action", "filters", "new_status"},
            "create_task": {
                "action", "title", "count", "description", "priority", "status"
            },
            "delete_task": {"action", "filters"},
            "search_tasks": {"action", "filters"},
        }[action]
        unexpected_fields = plan.keys() - allowed_fields
        if unexpected_fields:
            raise PlanValidationError(
                f"Action {action!r} has unsupported field(s): "
                + ", ".join(sorted(unexpected_fields))
                + "."
            )

        if action in {"update_task_status", "delete_task", "search_tasks"}:
            self._validate_filters(plan["filters"], require_criteria=action != "search_tasks")

        if action == "update_task_status":
            self._validate_status(plan["new_status"], "new_status")
        elif action == "create_task":
            title = plan.get("title")
            if title is None or (isinstance(title, str) and not title.strip()):
                plan["title"] = "Task"
            else:
                self._validate_non_empty_text(title, "title")
            if "count" in plan:
                self._validate_count(plan["count"])
            if "description" in plan and not isinstance(plan["description"], str):
                raise PlanValidationError("Field 'description' must be text.")
            if "priority" in plan:
                self._validate_priority(plan["priority"], "priority")
            if "status" in plan:
                self._validate_status(plan["status"], "status")

        return plan

    @staticmethod
    def _validate_count(value: object) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise PlanValidationError("Field 'count' must be a positive integer.")

    def _validate_filters(self, filters: object, require_criteria: bool) -> None:
        if not isinstance(filters, dict):
            raise PlanValidationError("Field 'filters' must be a JSON object.")
        if require_criteria and not filters:
            raise PlanValidationError("Field 'filters' must identify at least one task.")

        unexpected_filters = filters.keys() - VALID_FILTERS
        if unexpected_filters:
            raise PlanValidationError(
                "Unsupported task filter(s): " + ", ".join(sorted(unexpected_filters)) + "."
            )
        if "title" in filters:
            self._validate_non_empty_text(filters["title"], "filters.title")
        if "priority" in filters:
            self._validate_priority(filters["priority"], "filters.priority")
        if "status" in filters:
            self._validate_status(filters["status"], "filters.status")

    @staticmethod
    def _validate_non_empty_text(value: object, field_name: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise PlanValidationError(f"Field '{field_name}' must be non-empty text.")

    @staticmethod
    def _validate_status(value: object, field_name: str) -> None:
        if not isinstance(value, str) or value not in VALID_STATUSES:
            raise PlanValidationError(
                f"Field '{field_name}' must be one of: "
                + ", ".join(sorted(VALID_STATUSES))
                + "."
            )

    @staticmethod
    def _validate_priority(value: object, field_name: str) -> None:
        if not isinstance(value, str) or value not in VALID_PRIORITIES:
            raise PlanValidationError(
                f"Field '{field_name}' must be one of: "
                + ", ".join(sorted(VALID_PRIORITIES))
                + "."
            )
