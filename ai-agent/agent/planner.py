"""Turn natural-language instructions into validated browser action plans."""

import json
import re
from dataclasses import dataclass

from agent.action_registry import ActionRegistry, ActionRegistryError
from agent.ai_client import AIClient


SUPPORTED_ACTIONS = set(ActionRegistry().definitions)
VALID_STATUSES = {"To Do", "In Progress", "Done"}
VALID_PRIORITIES = {"Low", "Medium", "High"}
VALID_THEMES = {"light", "dark"}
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


class ClarificationNeeded(PlanValidationError):
    """A valid request is missing information needed to choose a safe action."""


@dataclass(frozen=True)
class IntentClassification:
    category: str
    action: str | None = None
    target: str | None = None
    clarification: str | None = None


class IntentClassifier:
    """Classify task, UI-control, navigation, clarification, and unsupported intents."""

    @staticmethod
    def classify(instruction: str) -> IntentClassification:
        text = instruction.casefold()
        has_task = re.search(r"\btasks?\b", text) is not None

        if has_task:
            action_patterns = (
                ("delete_task", r"\b(delete|remove|erase|trash)\b"),
                ("filter_tasks", r"\bfilter\b"),
                ("search_tasks", r"\b(search|find|list|show|display)\b"),
                ("update_task_status", r"\b(update|change|move|mark|complete|finish)\b"),
                ("create_task", r"\b(create|add|make|new|draft|write)\b"),
            )
            matches = [
                (match.start(), intent)
                for intent, pattern in action_patterns
                if (match := re.search(pattern, text)) is not None
            ]
            if re.search(r"\bset\b", text) and re.search(
                r"\b(status|to do|in progress|done|completed)\b", text
            ):
                matches.append((re.search(r"\bset\b", text).start(), "update_task_status"))
            if matches:
                _, first_intent = min(matches)
                if first_intent == "delete_task" and "user clarification:" not in text and not re.search(
                    r"\b(named|called|titled|with|priority|status|matching|selected|all)\b|['\"]",
                    text,
                ):
                    return IntentClassification(
                        "clarification_needed",
                        action=first_intent,
                        clarification="Which task or tasks should I delete? Give me a title, priority, status, or explicitly say all tasks.",
                    )
                if first_intent == "filter_tasks" and "user clarification:" not in text and not re.search(
                    r"\b(low|medium|high)\b", text
                ):
                    return IntentClassification(
                        "clarification_needed",
                        action=first_intent,
                        clarification="Which priority should I filter by: Low, Medium, or High?",
                    )
                if first_intent == "update_task_status" and "user clarification:" not in text and not re.search(
                    r"\b(to do|in progress|done|complete|completed)\b", text
                ):
                    return IntentClassification(
                        "clarification_needed",
                        action=first_intent,
                        clarification="What status should I move the matching tasks to: To Do, In Progress, or Done?",
                    )
                if first_intent == "update_task_status" and "user clarification:" not in text and not re.search(
                    r"\b(all|every|completed|done|to do|in progress)\s+tasks?\b|"
                    r"tasks?\s+(?:named|called|titled)\b|\bpriority\b|"
                    r"\bfrom\s+(?:to do|in progress|done)\b|['\"]",
                    text,
                ):
                    return IntentClassification(
                        "clarification_needed",
                        action=first_intent,
                        clarification="Which tasks should I update? Give me a title, priority, or current status.",
                    )
                if first_intent == "search_tasks" and "user clarification:" not in text and not re.search(
                    r"\b(all|everything|every task)\b|['\"]", text
                ):
                    return IntentClassification(
                        "clarification_needed",
                        action=first_intent,
                        clarification="What should I search for? You can give me part of a task title or ask for all tasks.",
                    )
                if len(matches) > 1 and re.search(r"\b(and|then|after that)\b", text):
                    return IntentClassification("task_management", action="multi_step")
                _, intent = min(matches)
                return IntentClassification("task_management", action=intent)
            return IntentClassification("unsupported")

        if re.search(r"\b(theme|mode)\b", text):
            has_logout = re.search(r"\b(log(?:ged|ed)?\s*out|logout|sign\s*out)\b", text) is not None
            has_login = re.search(r"\b(log(?:ged|ed)?\s*in|login|sign\s*in)\b", text) is not None
            dark = re.search(r"\bdark\b", text) is not None
            light = re.search(r"\blight\b", text) is not None
            if has_logout or has_login:
                return IntentClassification("ui_control", action="multi_step")
            if dark != light:
                return IntentClassification(
                    "ui_control", action="change_theme", target="dark" if dark else "light"
                )
            return IntentClassification(
                "clarification_needed",
                action="change_theme",
                clarification="Do you want light or dark mode? Please specify one before I change the theme.",
            )

        if re.search(r"\b(log(?:ged|ed)?\s*out|logout|sign\s*out)\b", text):
            return IntentClassification("ui_control", action="logout")
        if re.search(r"\b(log(?:ged|ed)?\s*in|login|sign\s*in)\b", text):
            return IntentClassification("ui_control", action="login")

        if re.search(r"\b(create|add|make|delete|remove|search|find|filter|update|move)\b", text):
            return IntentClassification(
                "clarification_needed",
                clarification="What would you like me to do in TaskBoard? Please include the task or website action.",
            )
        if re.fullmatch(r"\s*(open|navigate|go)\s*", text):
            return IntentClassification(
                "clarification_needed",
                action="navigate",
                clarification="Which available section should I open?",
            )

        if re.search(r"\b(go\s+back|back\s+to\s+the\s+previous\s+page|previous page)\b", text):
            return IntentClassification("navigation", action="browser_back")
        if re.search(r"\b(navigate|go|open)\s+between\b", text):
            return IntentClassification(
                "clarification_needed",
                action="navigate",
                clarification="Which available section should I open?",
            )
        if re.search(r"\b(open|navigate to|go to)\s+(the\s+)?dashboard\b", text):
            return IntentClassification("navigation", action="navigate", target="dashboard")
        destination = re.search(r"\b(?:navigate to|go to)\s+(?:the\s+)?([\w -]+)", text)
        if destination:
            return IntentClassification(
                "navigation", action="navigate", target=destination.group(1).strip()
            )

        return IntentClassification("unsupported")


class ActionPlanner:
    """Classify requests, then ask the AI client for a validated task plan."""

    def __init__(self, ai_client: AIClient):
        self.ai_client = ai_client
        self.registry = ActionRegistry()

    def create_plan(self, instruction: str, observation: dict | None = None) -> dict:
        """Convert a user's instruction into a validated action dictionary."""
        if not instruction.strip():
            raise PlanValidationError("Enter an instruction before creating a plan.")

        classification = IntentClassifier.classify(instruction)
        if classification.category == "unsupported":
            raise PlanValidationError(
                "I couldn't identify a supported TaskBoard action. Try creating, "
                "searching, updating, or deleting tasks, or changing the theme."
            )
        if classification.category == "clarification_needed":
            raise ClarificationNeeded(classification.clarification or "Please clarify the request.")
        if classification.action == "change_theme":
            return {"action": "change_theme", "theme": classification.target}
        if classification.action == "logout":
            return {"action": "logout"}
        if classification.action == "login":
            return {"action": "login"}
        if classification.action == "browser_back":
            return {"action": "browser_back"}
        if classification.category not in {"task_management", "ui_control", "navigation"}:
            raise PlanValidationError(
                "The request could not be assigned to an executable action category."
            )

        intent = classification.action

        requested_count = (
            self._extract_task_count(instruction)
            if classification.category == "task_management" and intent == "create_task"
            else None
        )
        if requested_count is not None:
            self._validate_count(requested_count)
        requested_priorities = (
            self._extract_task_priorities(instruction, requested_count)
            if classification.category == "task_management" and intent == "create_task"
            else None
        )
        if (
            requested_count is not None
            and requested_priorities is not None
            and not re.search(r"\b(?:named|called|titled)\b", instruction, re.IGNORECASE)
        ):
            # Quantity and numbered priorities fully determine this create plan.
            # Do not let a model reinterpret a clear structured command as a
            # different action (or apply one priority to every created task).
            return self._parse_and_validate(
                json.dumps({
                    "action": "create_task",
                    "title": "Task",
                    "count": requested_count,
                    "priorities": requested_priorities,
                })
            )
        definitions = self.registry.describe(category=classification.category)
        prompt = f"""Convert the user's browser automation instruction into a validated action plan.
The intent category was independently classified as: {classification.category}.
Available registered actions for this category:
{definitions}

Return either one action object or an object with a 'steps' array. Use a steps array
when the instruction requires more than one operation. Keep steps in execution order.
Every step must use one registered action from the category above. Do not invent
actions, selectors, labels, button names, or destinations. Use only elements present
in the observation. When a target is absent or ambiguous, return a clarification request
instead of guessing.
For clarification, return exactly this JSON shape: {{"clarification": "your question"}}.
Current browser observation (visible page metadata and controls):
{json.dumps(observation or {}, ensure_ascii=False)}
Return only valid JSON. Do not include Markdown fences or any explanation.

For create_task, preserve an explicitly provided task title. If no title is given,
use the base title "Task". The count must preserve the number of tasks requested.
Use count 1 if the user asks for a task without specifying a quantity.
The filters object may contain title, priority, and/or status. For an explicit request
to operate on every task, use filters {{"all": true}}. Do not use it unless the user
explicitly requested all tasks.
Statuses must be exactly: To Do, In Progress, Done.
Priorities must be exactly: Low, Medium, High.
For update_task_status, filters must identify at least one task criterion.

Example JSON:
{{
  "steps": [
    {{"action": "filter_tasks", "priority": "High"}},
    {{"action": "update_task_status", "filters": {{"priority": "High"}}, "new_status": "In Progress"}}
  ]
}}

User instruction:
{instruction}
"""
        response_text = self.ai_client.send_instruction(prompt)
        plan = self._parse_and_validate(response_text)
        steps = plan["steps"] if "steps" in plan else [plan]
        for step in steps:
            if self.registry.category_for(step["action"]) != classification.category:
                raise PlanValidationError(
                    f"Action {step['action']!r} is outside the classified "
                    f"{classification.category} category. No action was executed."
                )
        if intent != "multi_step" and classification.category == "task_management":
            if len(steps) != 1 or steps[0]["action"] != intent:
                raise PlanValidationError(
                    f"The request was classified as {intent}, but the model returned "
                    "a different action plan. No action was executed."
                )
        for step in steps:
            if step["action"] == "create_task":
                if requested_count is not None:
                    step["count"] = requested_count
                else:
                    step.setdefault("count", 1)
                if requested_priorities is not None:
                    step.pop("priority", None)
                    step["priorities"] = requested_priorities
        # Validate the final normalized plan, including count and priority data
        # inferred from the user's request, before any browser action can run.
        plan = self._parse_and_validate(json.dumps(plan))
        if "steps" in plan and len(steps) == 1 and intent != "multi_step":
            return steps[0]
        return plan

    @staticmethod
    def _extract_task_count(instruction: str) -> int | None:
        """Find a numeric or written quantity immediately before 'task(s)'."""
        number_words = "|".join(TASK_COUNTS)
        match = re.search(
            rf"\b(?P<count>\d+|{number_words})\s+(?:(?:high|medium|low)\s+priority\s+)?(?:new\s+)?tasks?\b",
            instruction,
            flags=re.IGNORECASE,
        )
        if match is None:
            return None

        count_text = match.group("count").lower()
        if count_text.isdigit():
            return int(count_text)
        return TASK_COUNTS[count_text]

    @staticmethod
    def _extract_task_priorities(instruction: str, count: int | None) -> list[str] | None:
        """Extract ordered per-task priorities from common numbered phrasing."""
        if count is None:
            return None
        index_words = {
            "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
            "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6,
            "seventh": 7, "7th": 7, "eighth": 8, "8th": 8, "ninth": 9, "9th": 9,
            "tenth": 10, "10th": 10,
        }
        pattern = re.compile(
            r"\b(?:task\s*)?(?P<index>\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
            r"\s*(?:task)?\s*(?:(?:is|are|has|have|should\s+be|needs?\s+to\s+be|:|=|with)\s*)?"
            r"(?:set\s+to\s+)?(?P<priority>low|medium|high)(?:[\s-]+priority)?\b",
            flags=re.IGNORECASE,
        )
        assignments: dict[int, str] = {}
        for match in pattern.finditer(instruction):
            index_text = match.group("index").casefold()
            if index_text in index_words:
                index = index_words[index_text]
            else:
                index = int(re.match(r"\d+", index_text).group())
            if 1 <= index <= count:
                assignments[index] = match.group("priority").capitalize()
        if not assignments:
            return None
        first_index = min(assignments)
        current = assignments[first_index]
        priorities = []
        for index in range(1, count + 1):
            current = assignments.get(index, current)
            priorities.append(current)
        return priorities

    def _parse_and_validate(self, response_text: str) -> dict:
        try:
            raw_plan = json.loads(response_text)
        except json.JSONDecodeError as error:
            raise PlanValidationError(
                f"The model response is not valid JSON (line {error.lineno}, "
                f"column {error.colno}). Ask the model to return JSON only."
            ) from error

        if isinstance(raw_plan, dict) and set(raw_plan) == {"clarification"}:
            question = raw_plan.get("clarification")
            if isinstance(question, str) and question.strip():
                raise ClarificationNeeded(question.strip())
            raise PlanValidationError("The model returned an empty clarification question.")

        try:
            steps = self.registry.validate_plan(raw_plan)
        except ActionRegistryError as error:
            if "missing required field" in str(error):
                raise ClarificationNeeded(
                    "I need a little more information to finish this request. "
                    "Please specify the missing task details or website control."
                ) from error
            raise PlanValidationError(str(error)) from error

        for step in steps:
            self._validate_action_fields(step)
        if "steps" in raw_plan:
            return {"steps": steps}
        return steps[0]

    def _validate_action_fields(self, plan: dict) -> None:
        action = plan["action"]
        if action in {"update_task_status", "delete_task", "search_tasks"}:
            self._validate_filters(plan["filters"], require_criteria=action != "search_tasks")
        if action == "filter_tasks":
            self._validate_priority(plan["priority"], "priority")
        elif action == "update_task_status":
            self._validate_status(plan["new_status"], "new_status")
        elif action == "change_theme":
            if plan["theme"] not in VALID_THEMES:
                raise PlanValidationError("Field 'theme' must be either 'light' or 'dark'.")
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
            if "priorities" in plan:
                priorities = plan["priorities"]
                if not isinstance(priorities, list) or len(priorities) != plan.get("count", 1):
                    raise PlanValidationError(
                        "Field 'priorities' must contain one priority per created task."
                    )
                for index, priority in enumerate(priorities, start=1):
                    self._validate_priority(priority, f"priorities[{index - 1}]")
            if "status" in plan:
                self._validate_status(plan["status"], "status")

    @staticmethod
    def _validate_count(value: object) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise PlanValidationError("Field 'count' must be a positive integer.")

    def _validate_filters(self, filters: object, require_criteria: bool) -> None:
        if not isinstance(filters, dict):
            raise PlanValidationError("Field 'filters' must be a JSON object.")
        if require_criteria and not filters:
            raise ClarificationNeeded(
                "Which task or tasks should I use? Give me a title, priority, or status."
            )

        unexpected_filters = filters.keys() - VALID_FILTERS
        if "all" in filters:
            if filters != {"all": True}:
                raise PlanValidationError("The all-task filter must be exactly {'all': true}.")
            return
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
