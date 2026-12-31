"""Execute validated action plans against the visible TaskBoard page."""

import re
from dataclasses import dataclass, field
from typing import Callable

from playwright.sync_api import Page

from agent.action_registry import ActionRegistry, ActionRegistryError
from agent.browser_interactions import BrowserInteractionLayer, ExpectedChange


STATUS_NAMES = ("To Do", "In Progress", "Done")
PRIORITY_NAMES = ("Low", "Medium", "High")
THEME_NAMES = ("light", "dark")


@dataclass
class ExecutionSummary:
    """Results from one requested browser action."""

    action: str
    successful_actions: list[str] = field(default_factory=list)
    failed_actions: list[str] = field(default_factory=list)
    matches: list[dict[str, str]] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return not self.failed_actions


class ActionExecutor:
    """Perform planner actions on an already-open and logged-in TaskBoard page."""

    def __init__(
        self,
        page: Page,
        confirm: Callable[[str], str] = input,
        interaction_layer: BrowserInteractionLayer | None = None,
        registry: ActionRegistry | None = None,
        login_email: str = "",
        login_password: str = "",
    ):
        self.page = page
        self.confirm = confirm
        self.interaction_layer = interaction_layer
        self.registry = registry or ActionRegistry()
        self.login_email = login_email
        self.login_password = login_password

    def execute(self, plan: dict) -> ExecutionSummary:
        """Validate and run a single action or ordered action sequence."""
        is_plan_object = isinstance(plan, dict)
        action = (
            plan.get("action", "multi_step" if isinstance(plan.get("steps"), list) else "unknown")
            if is_plan_object
            else "unknown"
        )
        summary = ExecutionSummary(action=action)
        try:
            steps = self.registry.validate_plan(plan)
        except ActionRegistryError as error:
            summary.failed_actions.append(str(error))
            return summary

        if "steps" not in plan:
            return self._execute_single_step(steps[0])

        summary.action = "multi_step"
        for index, step in enumerate(steps, start=1):
            step_result = self._execute_single_step(step)
            summary.successful_actions.extend(step_result.successful_actions)
            if step_result.matches:
                summary.matches = step_result.matches
            if not step_result.succeeded:
                summary.failed_actions.extend(
                    f"Step {index} ({step['action']}) failed: {message}"
                    for message in step_result.failed_actions
                )
                break
        return summary

    def _execute_single_step(self, plan: dict) -> ExecutionSummary:
        action = plan.get("action", "unknown")
        summary = ExecutionSummary(action=action)
        handlers = {
            "create_task": self._create_tasks,
            "search_tasks": self._search_tasks,
            "update_task_status": self._update_task_status,
            "delete_task": self._delete_tasks,
            "change_theme": self._change_theme,
            "filter_tasks": self._filter_tasks,
            "logout": self._logout,
            "login": self._login,
            "click_button": self._click_button,
            "click_link": self._click_link,
            "fill_input": self._fill_input,
            "select_option": self._select_option,
            "navigate": self._navigate,
            "browser_back": self._browser_back,
            "browser_forward": self._browser_forward,
        }
        handler = handlers.get(action)
        if handler is None:
            summary.failed_actions.append(f"Unsupported action: {action}")
            return summary

        try:
            handler(plan, summary)
        except Exception as error:
            summary.failed_actions.append(f"Execution stopped: {error}")
        return summary

    def _change_theme(self, plan: dict, summary: ExecutionSummary) -> None:
        theme = plan.get("theme")
        if theme not in THEME_NAMES:
            summary.failed_actions.append("Theme must be either 'light' or 'dark'.")
            return
        interactions = self._require_interactions()
        button_title = "Dark Mode" if theme == "dark" else "Light Mode"
        expected_title = "Light Mode" if theme == "dark" else "Dark Mode"
        observation = interactions.observe_page()
        button_titles = [
            button.get("title")
            for button in observation.get("buttons", [])
            if button.get("title") in {"Dark Mode", "Light Mode"}
        ]
        if button_titles.count(expected_title) == 1 and button_title not in button_titles:
            summary.successful_actions.append(
                f"Theme already set to {theme}; verified from the visible theme control."
            )
            return
        if button_titles.count(button_title) != 1 or expected_title in button_titles:
            summary.failed_actions.append(
                "Could not determine the current theme from a unique observed theme control."
            )
            return
        self._record_interaction(
            summary,
            interactions.click_button_by_title(
                button_title, ExpectedChange("button_title", expected_title)
            ),
        )

    def _filter_tasks(self, plan: dict, summary: ExecutionSummary) -> None:
        priority = plan.get("priority")
        if priority not in PRIORITY_NAMES:
            summary.failed_actions.append(f"Unsupported task priority: {priority}")
            return
        result = self._require_interactions().select_observed_option(
            {"All Priorities", "Low", "Medium", "High"}, priority
        )
        self._record_interaction(summary, result)
        if result.success:
            visible_tasks = self._read_tasks()
            if any(task["priority"] != priority for task in visible_tasks):
                summary.failed_actions.append(
                    f"Priority filter verification failed for {priority} tasks."
                )
            else:
                summary.successful_actions.append(
                    f"Filtered board to {priority} priority tasks ({len(visible_tasks)} visible)."
                )

    def _logout(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(
            summary,
            self._require_interactions().click_button(
                "Logout", ExpectedChange("text", "Email Address")
            ),
        )

    def _login(self, plan: dict, summary: ExecutionSummary) -> None:
        interactions = self._require_interactions()
        observation = interactions.observe_page()
        url = str(observation.get("url", ""))
        if re.search(r"/board/?(?:[?#].*)?$", url):
            summary.successful_actions.append("Already on the TaskBoard dashboard; login verified.")
            return
        if not self.login_email or not self.login_password:
            summary.failed_actions.append(
                "Login credentials are not configured. Provide TASKBOARD_EMAIL and TASKBOARD_PASSWORD in ai-agent/.env."
            )
            return

        inputs = observation.get("inputs", [])
        email_fields = [
            item for item in inputs
            if item.get("type", "").casefold() == "email"
            or item.get("field_name", "").casefold() == "email"
        ]
        password_fields = [
            item for item in inputs
            if item.get("type", "").casefold() == "password"
            or item.get("field_name", "").casefold() == "password"
        ]
        if len(email_fields) != 1 or len(password_fields) != 1:
            summary.failed_actions.append(
                "Could not uniquely identify the email and password fields on the current page."
            )
            return

        for field, value in ((email_fields[0], self.login_email), (password_fields[0], self.login_password)):
            label = field.get("accessible_name")
            placeholder = field.get("placeholder")
            if label:
                result = interactions.fill_input_by_label(label, value)
            elif placeholder:
                result = interactions.fill_input_by_placeholder(placeholder, value)
            else:
                summary.failed_actions.append("A login field has no observed label or placeholder.")
                return
            self._record_interaction(summary, result)
            if not result.success:
                return

        login_buttons = [
            item for item in observation.get("buttons", [])
            if item.get("accessible_name", "").strip().casefold() in {"login", "log in", "sign in"}
        ]
        if len(login_buttons) != 1:
            summary.failed_actions.append("Could not uniquely identify the observed login button.")
            return
        dashboard_url = url.split("/login", 1)[0].rstrip("/") + "/board"
        self._record_interaction(
            summary,
            interactions.click_button(login_buttons[0]["accessible_name"], ExpectedChange("url", dashboard_url)),
        )

    def _click_button(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(
            summary,
            self._require_interactions().click_button(plan["name"]),
        )

    def _click_link(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(
            summary,
            self._require_interactions().click_link(plan["name"]),
        )

    def _fill_input(self, plan: dict, summary: ExecutionSummary) -> None:
        interactions = self._require_interactions()
        result = (
            interactions.fill_input_by_label(plan["label"], plan["value"])
            if "label" in plan
            else interactions.fill_input_by_placeholder(plan["placeholder"], plan["value"])
        )
        self._record_interaction(summary, result)

    def _select_option(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(
            summary,
            self._require_interactions().select_option(
                plan["label"], plan["option"], by=plan.get("by", "label")
            ),
        )

    def _navigate(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(
            summary,
            self._require_interactions().navigate_to_observed_url(plan["url"]),
        )

    def _browser_back(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(summary, self._require_interactions().go_back())

    def _browser_forward(self, plan: dict, summary: ExecutionSummary) -> None:
        self._record_interaction(summary, self._require_interactions().go_forward())

    def _require_interactions(self) -> BrowserInteractionLayer:
        if self.interaction_layer is None:
            raise RuntimeError("Browser interaction layer is not configured.")
        return self.interaction_layer

    @staticmethod
    def _record_interaction(summary: ExecutionSummary, result) -> None:
        if result.success:
            summary.successful_actions.append(result.message)
        else:
            summary.failed_actions.append(result.message)

    def _create_tasks(self, plan: dict, summary: ExecutionSummary) -> None:
        count = plan.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            summary.failed_actions.append("Create task count must be a positive integer.")
            return

        base_title = plan.get("title", "Task")
        if not isinstance(base_title, str) or not base_title.strip():
            summary.failed_actions.append("Create task title must be non-empty text.")
            return
        priority = plan.get("priority", "Medium")
        if priority not in PRIORITY_NAMES:
            summary.failed_actions.append(f"Unsupported task priority: {priority}")
            return
        status = plan.get("status", "To Do")
        if status not in STATUS_NAMES:
            summary.failed_actions.append(f"Unsupported task status: {status}")
            return

        description = plan.get("description", "")
        for number in range(1, count + 1):
            task_priority = (
                plan["priorities"][number - 1]
                if "priorities" in plan
                else priority
            )
            if task_priority not in PRIORITY_NAMES:
                summary.failed_actions.append(
                    f"Unsupported task priority for task {number}: {task_priority}"
                )
                return
            title = (
                f"{base_title.strip()} {number}"
                if base_title.strip().casefold() == "task" and count > 1
                else base_title.strip()
            )
            try:
                previous_count = self._count_title_priority(title, task_priority)
                self._create_one_task(title, description, task_priority, status)
                if self._count_title_priority(title, task_priority) <= previous_count:
                    raise RuntimeError("task did not appear on the board")
                summary.successful_actions.append(f"Created '{title}' ({task_priority}, {status}).")
            except Exception as error:
                summary.failed_actions.append(f"Could not create '{title}': {error}")

    def _create_one_task(
        self, title: str, description: str, priority: str, status: str
    ) -> None:
        existing_title_count = self._task_heading_locator(title, "To Do").count()
        self.page.get_by_role("button", name="+ New Task", exact=True).click()
        self.page.get_by_role("heading", name="Create New Task", exact=True).wait_for()
        self.page.locator('input[name="title"]').fill(title)
        self.page.locator('textarea[name="description"]').fill(description)
        self.page.locator('select[name="priority"]').select_option(priority.lower())
        self.page.get_by_role("button", name="Create", exact=True).click()

        # TaskBoard appends cards. Wait for the next matching heading so an
        # older card with the same title cannot satisfy this creation check.
        card = self._find_task_card(title, "To Do", index=existing_title_count)
        card.wait_for(state="visible", timeout=5000)
        shown_priority = card.locator("span").first.inner_text().strip()
        if shown_priority != priority:
            raise RuntimeError(
                f"task appeared with priority {shown_priority!r}, expected {priority!r}"
            )
        if status != "To Do":
            self._move_card(card, title, "To Do", status)

    def _search_tasks(self, plan: dict, summary: ExecutionSummary) -> None:
        filters = plan.get("filters", {})
        if not self._valid_task_filters(filters, require_criteria=False):
            summary.failed_actions.append("Search filters are invalid; no search was run.")
            return
        summary.matches = self._matching_tasks(filters)
        if not summary.matches:
            summary.successful_actions.append("Search completed: no matching tasks found.")
        else:
            summary.successful_actions.append(
                f"Search completed: found {len(summary.matches)} matching task(s)."
            )

    def _update_task_status(self, plan: dict, summary: ExecutionSummary) -> None:
        filters = plan.get("filters", {})
        new_status = plan.get("new_status")
        if new_status not in STATUS_NAMES:
            summary.failed_actions.append("A valid destination status is required; no tasks were changed.")
            return
        if not self._valid_task_filters(filters, require_criteria=True):
            summary.failed_actions.append("A specific valid task target is required; no tasks were changed.")
            return
        if not self._prepare_all_task_scope(filters, summary):
            return
        summary.matches = self._matching_tasks(filters)
        if not summary.matches:
            summary.successful_actions.append("No matching tasks found; nothing was updated.")
            return

        self._print_matches("Tasks selected for status update", summary.matches)
        if not self._confirmed(f"Move {len(summary.matches)} task(s) to {new_status}? Type yes: "):
            summary.failed_actions.append("Status update cancelled; no tasks were changed.")
            return

        for task in summary.matches:
            try:
                if task["status"] == new_status:
                    summary.successful_actions.append(
                        f"'{task['title']}' already has status {new_status}."
                    )
                    continue
                card = self._find_task_card(task["title"], task["status"])
                before = self._count_same_task(task["title"], task["priority"], new_status)
                self._move_card(card, task["title"], task["status"], new_status)
                after = self._count_same_task(task["title"], task["priority"], new_status)
                if after <= before:
                    raise RuntimeError(f"status did not verify as {new_status}")
                summary.successful_actions.append(
                    f"Updated '{task['title']}' to {new_status}."
                )
            except Exception as error:
                summary.failed_actions.append(f"Could not update a matching task: {error}")

    def _delete_tasks(self, plan: dict, summary: ExecutionSummary) -> None:
        filters = plan.get("filters", {})
        if not self._valid_task_filters(filters, require_criteria=True):
            summary.failed_actions.append("A specific valid task target is required; no tasks were deleted.")
            return
        if not self._prepare_all_task_scope(filters, summary):
            return
        summary.matches = self._matching_tasks(filters)
        if not summary.matches:
            summary.successful_actions.append("No matching tasks found; nothing was deleted.")
            return

        self._print_matches("Tasks selected for deletion", summary.matches)
        if not self._confirmed(
            f"Permanently delete {len(summary.matches)} task(s)? Type yes: "
        ):
            summary.failed_actions.append("Delete cancelled; no tasks were deleted.")
            return

        for task in summary.matches:
            try:
                current = self._first_matching_task(filters)
                if current is None:
                    raise RuntimeError("matching task could not be found again")
                card = self._find_task_card(current["title"], current["status"])
                before = self._count_same_task(
                    current["title"], current["priority"], current["status"]
                )
                card.get_by_role("button").first.click()
                card.get_by_role("button", name="Delete", exact=True).click()
                self.page.get_by_role("heading", name="Confirm Delete", exact=True).wait_for()
                self.page.get_by_role("button", name="Delete", exact=True).last.click()
                after = self._count_same_task(
                    current["title"], current["priority"], current["status"]
                )
                if after >= before:
                    raise RuntimeError("task still appears on the board after deletion")
                summary.successful_actions.append(f"Deleted '{current['title']}'.")
            except Exception as error:
                summary.failed_actions.append(f"Could not delete a matching task: {error}")

    def _move_card(self, card, title: str, current_status: str, target_status: str) -> None:
        if current_status == target_status:
            return
        button = card.get_by_role("button").filter(has_text=target_status).first
        button.click()
        self._find_task_card(title, target_status).wait_for(state="visible", timeout=5000)

    def _matching_tasks(self, filters: dict) -> list[dict[str, str]]:
        tasks = self._read_tasks()
        title_filter = str(filters.get("title", "")).casefold()
        priority_filter = filters.get("priority")
        status_filter = filters.get("status")
        return [
            task
            for task in tasks
            if (not title_filter or title_filter in task["title"].casefold())
            and (not priority_filter or task["priority"] == priority_filter)
            and (not status_filter or task["status"] == status_filter)
        ]

    @staticmethod
    def _valid_task_filters(filters: object, *, require_criteria: bool) -> bool:
        if not isinstance(filters, dict) or (require_criteria and not filters):
            return False
        if "all" in filters:
            return filters == {"all": True}
        if filters.keys() - {"title", "priority", "status"}:
            return False
        if "title" in filters and (
            not isinstance(filters["title"], str) or not filters["title"].strip()
        ):
            return False
        if "priority" in filters and filters["priority"] not in PRIORITY_NAMES:
            return False
        if "status" in filters and filters["status"] not in STATUS_NAMES:
            return False
        return True

    def _prepare_all_task_scope(self, filters: dict, summary: ExecutionSummary) -> bool:
        if filters != {"all": True}:
            return True
        result = self._require_interactions().select_observed_option(
            {"All Priorities", "Low", "Medium", "High"}, "All Priorities"
        )
        self._record_interaction(summary, result)
        return result.success

    def _read_tasks(self) -> list[dict[str, str]]:
        tasks = []
        for status in STATUS_NAMES:
            heading = self.page.get_by_role("heading", name=status, exact=True)
            column = heading.locator("xpath=../..")
            task_headings = column.locator("h3")
            for index in range(task_headings.count()):
                task_heading = task_headings.nth(index)
                card = task_heading.locator("xpath=../..")
                priority = card.locator("span").first.inner_text().strip()
                tasks.append(
                    {
                        "title": task_heading.inner_text().strip(),
                        "priority": priority,
                        "status": status,
                    }
                )
        return tasks

    def _find_task_card(self, title: str, status: str, index: int = 0):
        task_heading = self._task_heading_locator(title, status).nth(index)
        return task_heading.locator("xpath=../..")

    def _task_heading_locator(self, title: str, status: str):
        column_heading = self.page.get_by_role("heading", name=status, exact=True)
        column = column_heading.locator("xpath=../..")
        return column.get_by_role("heading", name=title, exact=True)

    def _first_matching_task(self, filters: dict) -> dict[str, str] | None:
        matches = self._matching_tasks(filters)
        return matches[0] if matches else None

    def _count_same_task(self, title: str, priority: str, status: str) -> int:
        return sum(
            task["title"] == title
            and task["priority"] == priority
            and task["status"] == status
            for task in self._read_tasks()
        )

    def _count_title_priority(self, title: str, priority: str) -> int:
        return sum(
            task["title"] == title and task["priority"] == priority
            for task in self._read_tasks()
        )

    def _confirmed(self, prompt: str) -> bool:
        return self.confirm(prompt).strip().casefold() == "yes"

    @staticmethod
    def _print_matches(label: str, matches: list[dict[str, str]]) -> None:
        print(f"{label}:")
        for task in matches:
            print(f"- {task['title']} | {task['priority']} | {task['status']}")
