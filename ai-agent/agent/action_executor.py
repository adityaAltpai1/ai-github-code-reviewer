"""Execute validated action plans against the visible TaskBoard page."""

import re
from dataclasses import dataclass, field
from typing import Callable

from playwright.sync_api import Page


STATUS_NAMES = ("To Do", "In Progress", "Done")
PRIORITY_NAMES = ("Low", "Medium", "High")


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

    def __init__(self, page: Page, confirm: Callable[[str], str] = input):
        self.page = page
        self.confirm = confirm

    def execute(self, plan: dict) -> ExecutionSummary:
        """Run one validated plan and return successes, failures, and matches."""
        action = plan.get("action", "unknown")
        summary = ExecutionSummary(action=action)
        handlers = {
            "create_task": self._create_tasks,
            "search_tasks": self._search_tasks,
            "update_task_status": self._update_task_status,
            "delete_task": self._delete_tasks,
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
            title = (
                f"{base_title.strip()} {number}"
                if base_title.strip().casefold() == "task" and count > 1
                else base_title.strip()
            )
            try:
                previous_count = self._count_title_priority(title, priority)
                self._create_one_task(title, description, priority, status)
                if self._count_title_priority(title, priority) <= previous_count:
                    raise RuntimeError("task did not appear on the board")
                summary.successful_actions.append(f"Created '{title}' ({priority}, {status}).")
            except Exception as error:
                summary.failed_actions.append(f"Could not create '{title}': {error}")

    def _create_one_task(
        self, title: str, description: str, priority: str, status: str
    ) -> None:
        self.page.get_by_role("button", name="+ New Task", exact=True).click()
        self.page.get_by_role("heading", name="Create New Task", exact=True).wait_for()
        self.page.locator('input[name="title"]').fill(title)
        self.page.locator('textarea[name="description"]').fill(description)
        self.page.locator('select[name="priority"]').select_option(priority.lower())
        self.page.get_by_role("button", name="Create", exact=True).click()

        card = self._find_task_card(title, "To Do")
        card.wait_for(state="visible", timeout=5000)
        shown_priority = card.locator("span").first.inner_text().strip()
        if shown_priority != priority:
            raise RuntimeError(
                f"task appeared with priority {shown_priority!r}, expected {priority!r}"
            )
        if status != "To Do":
            self._move_card(card, title, "To Do", status)

    def _search_tasks(self, plan: dict, summary: ExecutionSummary) -> None:
        summary.matches = self._matching_tasks(plan.get("filters", {}))
        if not summary.matches:
            summary.successful_actions.append("Search completed: no matching tasks found.")
        else:
            summary.successful_actions.append(
                f"Search completed: found {len(summary.matches)} matching task(s)."
            )

    def _update_task_status(self, plan: dict, summary: ExecutionSummary) -> None:
        filters = plan.get("filters", {})
        new_status = plan.get("new_status")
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

    def _find_task_card(self, title: str, status: str):
        column_heading = self.page.get_by_role("heading", name=status, exact=True)
        column = column_heading.locator("xpath=../..")
        task_heading = column.get_by_role("heading", name=title, exact=True).first
        return task_heading.locator("xpath=../..")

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
