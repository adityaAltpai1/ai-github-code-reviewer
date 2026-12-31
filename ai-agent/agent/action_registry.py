"""Action definitions and structural validation for agent plans."""

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ActionDefinition:
    name: str
    category: str
    required_fields: frozenset[str]
    optional_fields: frozenset[str] = frozenset()


ACTION_DEFINITIONS = (
    ActionDefinition("create_task", "task_management", frozenset(), frozenset({"title", "count", "description", "priority", "priorities", "status"})),
    ActionDefinition("search_tasks", "task_management", frozenset({"filters"})),
    ActionDefinition("filter_tasks", "task_management", frozenset({"priority"})),
    ActionDefinition("update_task_status", "task_management", frozenset({"filters", "new_status"})),
    ActionDefinition("delete_task", "task_management", frozenset({"filters"})),
    ActionDefinition("change_theme", "ui_control", frozenset({"theme"})),
    ActionDefinition("logout", "ui_control", frozenset()),
    ActionDefinition("login", "ui_control", frozenset()),
    ActionDefinition("click_button", "ui_control", frozenset({"name"})),
    ActionDefinition("fill_input", "ui_control", frozenset({"value"}), frozenset({"label", "placeholder"})),
    ActionDefinition("select_option", "ui_control", frozenset({"label", "option"}), frozenset({"by"})),
    ActionDefinition("click_link", "navigation", frozenset({"name"})),
    ActionDefinition("navigate", "navigation", frozenset({"url"})),
    ActionDefinition("browser_back", "navigation", frozenset()),
    ActionDefinition("browser_forward", "navigation", frozenset()),
)


class ActionRegistryError(ValueError):
    """Raised when a plan contains an undefined or malformed action."""


class ActionRegistry:
    MAX_STEPS = 12

    def __init__(self, definitions=ACTION_DEFINITIONS):
        self.definitions = {definition.name: definition for definition in definitions}

    def validate_plan(self, plan: object) -> list[dict]:
        if not isinstance(plan, dict):
            raise ActionRegistryError("An action plan must be an object.")
        if "steps" in plan:
            if set(plan) != {"steps"}:
                raise ActionRegistryError("A multi-step plan may contain only the 'steps' field.")
            steps = plan["steps"]
            if not isinstance(steps, list) or not steps:
                raise ActionRegistryError("A multi-step plan must contain at least one step.")
            if len(steps) > self.MAX_STEPS:
                raise ActionRegistryError(f"A plan may contain at most {self.MAX_STEPS} steps.")
        else:
            steps = [plan]
        return [self.validate_step(step) for step in steps]

    def validate_step(self, step: object) -> dict:
        if not isinstance(step, dict):
            raise ActionRegistryError("Every plan step must be an object.")
        action = step.get("action")
        if not isinstance(action, str) or action not in self.definitions:
            raise ActionRegistryError(f"Action {action!r} is not registered.")
        definition = self.definitions[action]
        missing = definition.required_fields - step.keys()
        if missing:
            raise ActionRegistryError(
                f"Action {action!r} is missing required field(s): {', '.join(sorted(missing))}."
            )
        allowed = definition.required_fields | definition.optional_fields | {"action"}
        unexpected = step.keys() - allowed
        if unexpected:
            raise ActionRegistryError(
                f"Action {action!r} has unsupported field(s): {', '.join(sorted(unexpected))}."
            )

        string_fields = {
            "description", "priority", "status", "new_status", "theme",
            "name", "label", "placeholder", "value", "option", "by", "url",
        }
        for field in string_fields & step.keys():
            if not isinstance(step[field], str) or (field not in {"description"} and not step[field].strip()):
                raise ActionRegistryError(f"Field '{field}' for action {action!r} must be non-empty text.")
        if "count" in step and (
            isinstance(step["count"], bool) or not isinstance(step["count"], int) or step["count"] <= 0
        ):
            raise ActionRegistryError("Field 'count' must be a positive integer.")
        if "filters" in step and not isinstance(step["filters"], dict):
            raise ActionRegistryError("Field 'filters' must be an object.")

        if "priorities" in step:
            priorities = step["priorities"]
            if not isinstance(priorities, list) or not priorities:
                raise ActionRegistryError("Field 'priorities' must be a non-empty array.")
            if any(not isinstance(priority, str) or not priority.strip() for priority in priorities):
                raise ActionRegistryError("Every item in 'priorities' must be non-empty text.")
            if any(priority not in {"Low", "Medium", "High"} for priority in priorities):
                raise ActionRegistryError("Every item in 'priorities' must be Low, Medium, or High.")
            if len(priorities) != step.get("count", 1):
                raise ActionRegistryError("Field 'priorities' must contain one value per created task.")

        if action == "fill_input" and (bool(step.get("label")) == bool(step.get("placeholder"))):
            raise ActionRegistryError("fill_input requires exactly one of 'label' or 'placeholder'.")
        if action == "select_option" and step.get("by", "label") not in {"label", "value"}:
            raise ActionRegistryError("select_option field 'by' must be 'label' or 'value'.")
        if action == "navigate":
            parts = urlsplit(step["url"])
            if not parts.scheme or not parts.netloc:
                raise ActionRegistryError("navigate requires an absolute URL from the current observation.")
        return step

    def category_for(self, action: str) -> str:
        definition = self.definitions.get(action)
        if definition is None:
            raise ActionRegistryError(f"Action {action!r} is not registered.")
        return definition.category

    def describe(self, category: str | None = None) -> str:
        return "\n".join(
            f"- {definition.name} [{definition.category}]: "
            f"required={sorted(definition.required_fields)}, "
            f"optional={sorted(definition.optional_fields)}"
            for definition in self.definitions.values()
            if category is None or definition.category == category
        )
