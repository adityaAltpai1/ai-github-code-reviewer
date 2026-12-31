import unittest

from agent.action_executor import ActionExecutor
from agent.browser_interactions import ExpectedChange, InteractionResult


class FakeLocator:
    def __init__(self, page, kind, *, name=None, status=None, index=None):
        self.page = page
        self.kind = kind
        self.name = name
        self.status = status
        self.index = index

    def click(self):
        if self.kind == "button" and self.name == "Create":
            self.page.tasks.append(
                {
                    "title": self.page.form_title,
                    "priority": self.page.selected_priority.capitalize(),
                    "status": "To Do",
                }
            )

    def wait_for(self, state=None, timeout=None):
        if self.kind == "card":
            cards = self._matching_tasks()
            if self.index >= len(cards):
                raise AssertionError("creation verification did not wait for the new card")
            self.page.waited_for_cards.append(cards[self.index]["title"])

    def fill(self, value):
        if self.kind == "title_input":
            self.page.form_title = value

    def select_option(self, value):
        self.page.selected_priority = value
        self.page.selected_values.append(value)
        return [value]

    def count(self):
        if self.kind == "task_headings":
            return len(self._matching_tasks())
        raise AssertionError(f"count is not supported for {self.kind}")

    def nth(self, index):
        return FakeLocator(
            self.page,
            "task_heading",
            name=self.name,
            status=self.status,
            index=index,
        )

    def locator(self, selector):
        if self.kind == "column" and selector == "xpath=../..":
            return self
        if self.kind == "task_heading" and selector == "xpath=../..":
            return FakeLocator(
                self.page, "card", name=self.name, status=self.status, index=self.index
            )
        if self.kind == "card" and selector == "span":
            return FakeLocator(
                self.page, "priority_text", name=self.name, status=self.status, index=self.index
            )
        if selector == 'input[name="title"]':
            return FakeLocator(self.page, "title_input")
        if selector == 'textarea[name="description"]':
            return FakeLocator(self.page, "description_input")
        if selector == 'select[name="priority"]':
            return FakeLocator(self.page, "priority_select")
        raise AssertionError(f"unexpected locator selector: {selector}")

    @property
    def first(self):
        return self

    def inner_text(self):
        if self.kind == "priority_text":
            return self._matching_tasks()[self.index]["priority"]
        if self.kind == "task_heading":
            return self._matching_tasks()[self.index]["title"]
        raise AssertionError(f"inner_text is not supported for {self.kind}")

    def get_by_role(self, role, name, exact=False):
        if self.kind == "column" and role == "heading":
            return FakeLocator(
                self.page, "task_headings", name=name, status=self.status
            )
        raise AssertionError(f"unexpected role lookup on {self.kind}: {role} {name}")

    def _matching_tasks(self):
        return [
            task
            for task in self.page.tasks
            if task["title"] == self.name and task["status"] == self.status
        ]


class FakePage:
    def __init__(self, tasks):
        self.tasks = list(tasks)
        self.form_title = ""
        self.selected_priority = "medium"
        self.selected_values = []
        self.waited_for_cards = []

    def get_by_role(self, role, name, exact=False):
        if role == "heading" and name in {"To Do", "In Progress", "Done"}:
            return FakeLocator(self, "column", status=name)
        if role == "heading" and name == "Create New Task":
            return FakeLocator(self, "modal_heading")
        if role == "button":
            return FakeLocator(self, "button", name=name)
        raise AssertionError(f"unexpected role lookup: {role} {name}")

    def locator(self, selector):
        return FakeLocator(self, "form").locator(selector)


class FakeThemeButton:
    def __init__(self, page, title):
        self.page = page
        self.title = title

    def count(self):
        current_action = "Light Mode" if self.page.theme == "dark" else "Dark Mode"
        return int(self.title == current_action)

    def click(self):
        self.page.theme = "dark" if self.page.theme == "light" else "light"

    def wait_for(self, state=None, timeout=None):
        current_action = "Light Mode" if self.page.theme == "dark" else "Dark Mode"
        if self.title != current_action:
            raise AssertionError("theme UI did not update after clicking its control")
        self.page.waited_for_titles.append(self.title)


class FakeThemeInteractions:
    def __init__(self, theme):
        self.theme = theme
        self.calls = []
        self.waited_for_titles = []

    def observe_page(self):
        return {
            "buttons": [
                {"title": "Light Mode" if self.theme == "dark" else "Dark Mode"}
            ]
        }

    def click_button_by_title(self, title, expected):
        self.calls.append((title, expected))
        current_action = "Light Mode" if self.theme == "dark" else "Dark Mode"
        if title == current_action:
            self.theme = "dark" if self.theme == "light" else "light"
        current_action = "Light Mode" if self.theme == "dark" else "Dark Mode"
        self.waited_for_titles.append(expected.value)
        return InteractionResult(
            current_action == expected.value,
            f"click button {title}",
            "Theme changed" if current_action == expected.value else "Theme did not change",
            {},
        )


class FakeInteractions:
    def __init__(self, results=None, observation=None):
        self.results = results or {}
        self.calls = []
        self.observation = observation or {}

    def observe_page(self):
        return self.observation

    def click_button(self, name, expected=None):
        self.calls.append(("click_button", name, expected))
        return self.results.get(name, InteractionResult(True, name, f"Clicked {name}", {}))

    def click_link(self, name, expected=None):
        self.calls.append(("click_link", name, expected))
        return self.results.get(name, InteractionResult(True, name, f"Clicked {name}", {}))

    def select_option(self, label, option, by="label"):
        self.calls.append(("select_option", label, option, by))
        return InteractionResult(True, "select", "Selected option", {})

    def select_observed_option(self, required, option):
        self.calls.append(("select_observed_option", required, option))
        return InteractionResult(True, "filter", "Dropdown selection verified", {})

    def click_button_by_title(self, title, expected):
        self.calls.append(("click_button_by_title", title, expected))
        return InteractionResult(True, "theme", "Theme changed", {})

    def navigate_to_observed_url(self, url):
        self.calls.append(("navigate", url))
        return InteractionResult(True, "navigate", "Navigation verified", {"url": url})

    def go_back(self):
        self.calls.append(("back",))
        return InteractionResult(True, "back", "Went back", {})

    def go_forward(self):
        self.calls.append(("forward",))
        return InteractionResult(True, "forward", "Went forward", {})

    def fill_input_by_label(self, label, value):
        self.calls.append(("fill_label", label, value))
        return InteractionResult(True, "fill", "Input filled", {})

    def fill_input_by_placeholder(self, placeholder, value):
        self.calls.append(("fill_placeholder", placeholder, value))
        return InteractionResult(True, "fill", "Input filled", {})


class ActionExecutorCreatePriorityTests(unittest.TestCase):
    def test_multiple_tasks_use_requested_priority_and_verify_new_cards(self):
        for priority in ("Low", "Medium", "High"):
            with self.subTest(priority=priority):
                other_priority = next(
                    value for value in ("Low", "Medium", "High") if value != priority
                )
                stale_tasks = [
                    {"title": f"Task {number}", "priority": other_priority, "status": "To Do"}
                    for number in range(1, 4)
                ]
                page = FakePage(stale_tasks)
                executor = ActionExecutor(page)
                executor._count_title_priority = lambda title, selected_priority: sum(
                    task["title"] == title and task["priority"] == selected_priority
                    for task in page.tasks
                )

                result = executor.execute(
                    {
                        "action": "create_task",
                        "title": "Task",
                        "count": 3,
                        "priority": priority,
                    }
                )

                self.assertTrue(result.succeeded, result.failed_actions)
                self.assertEqual(page.selected_values, [priority.lower()] * 3)
                self.assertEqual(page.waited_for_cards, ["Task 1", "Task 2", "Task 3"])
                created_tasks = page.tasks[len(stale_tasks) :]
                self.assertEqual(len(created_tasks), 3)
                self.assertEqual([task["priority"] for task in created_tasks], [priority] * 3)
                self.assertEqual(len(result.successful_actions), 3)

    def test_mixed_task_priorities_are_created_in_requested_order(self):
        page = FakePage([])
        executor = ActionExecutor(page)
        executor._count_title_priority = lambda title, selected_priority: sum(
            task["title"] == title and task["priority"] == selected_priority
            for task in page.tasks
        )

        result = executor.execute({
            "action": "create_task",
            "title": "Task",
            "count": 3,
            "priorities": ["Low", "High", "High"],
        })

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual([task["title"] for task in page.tasks], ["Task 1", "Task 2", "Task 3"])
        self.assertEqual([task["priority"] for task in page.tasks], ["Low", "High", "High"])
        self.assertEqual(page.selected_values, ["low", "high", "high"])

    def test_invalid_later_priority_is_rejected_before_any_task_is_created(self):
        page = FakePage([])
        result = ActionExecutor(page).execute({
            "action": "create_task",
            "title": "Task",
            "count": 2,
            "priorities": ["Low", "Urgent"],
        })

        self.assertFalse(result.succeeded)
        self.assertEqual(page.tasks, [])
        self.assertEqual(page.selected_values, [])


class ActionExecutorThemeTests(unittest.TestCase):
    def test_change_theme_uses_taskboard_button_and_waits_for_updated_title(self):
        for starting_theme, requested_theme, expected_title in (
            ("light", "dark", "Light Mode"),
            ("dark", "light", "Dark Mode"),
        ):
            with self.subTest(theme=requested_theme):
                interactions = FakeThemeInteractions(starting_theme)
                executor = ActionExecutor(None, interaction_layer=interactions)

                result = executor.execute(
                    {"action": "change_theme", "theme": requested_theme}
                )

                self.assertTrue(result.succeeded, result.failed_actions)
                self.assertEqual(interactions.theme, requested_theme)
                self.assertEqual(
                    interactions.calls,
                    [(f"{requested_theme.title()} Mode", ExpectedChange("button_title", expected_title))],
                )
                self.assertEqual(interactions.waited_for_titles, [expected_title])

    def test_change_theme_is_idempotent_when_requested_theme_is_active(self):
        interactions = FakeThemeInteractions("dark")
        executor = ActionExecutor(None, interaction_layer=interactions)

        result = executor.execute({"action": "change_theme", "theme": "dark"})

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual(interactions.theme, "dark")
        self.assertEqual(interactions.calls, [])
        self.assertEqual(interactions.waited_for_titles, [])


class ActionExecutorLoginTests(unittest.TestCase):
    def login_observation(self):
        return {
            "url": "http://localhost:5173/login",
            "inputs": [
                {"type": "email", "field_name": "", "accessible_name": "Email Address"},
                {"type": "password", "field_name": "", "accessible_name": "Password"},
            ],
            "buttons": [{"accessible_name": "Login"}],
        }

    def test_login_fills_observed_fields_and_verifies_dashboard_navigation(self):
        interactions = FakeInteractions(observation=self.login_observation())
        executor = ActionExecutor(
            None,
            interaction_layer=interactions,
            login_email="configured@example.com",
            login_password="configured-password",
        )

        result = executor.execute({"action": "login"})

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual(interactions.calls[0], ("fill_label", "Email Address", "configured@example.com"))
        self.assertEqual(interactions.calls[1], ("fill_label", "Password", "configured-password"))
        self.assertEqual(
            interactions.calls[2],
            ("click_button", "Login", ExpectedChange("url", "http://localhost:5173/board")),
        )

    def test_login_requests_configuration_when_credentials_are_missing(self):
        interactions = FakeInteractions(observation=self.login_observation())
        result = ActionExecutor(None, interaction_layer=interactions).execute({"action": "login"})

        self.assertFalse(result.succeeded)
        self.assertIn("TASKBOARD_EMAIL and TASKBOARD_PASSWORD", result.failed_actions[0])
        self.assertEqual(interactions.calls, [])

class ActionExecutorMultiStepTests(unittest.TestCase):
    def test_steps_execute_sequentially_through_interaction_layer(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, interaction_layer=interactions)
        plan = {
            "steps": [
                {"action": "click_button", "name": "Open menu"},
                {"action": "click_link", "name": "Tasks"},
                {"action": "browser_back"},
            ]
        }

        result = executor.execute(plan)

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual(result.action, "multi_step")
        self.assertEqual(
            [call[0] for call in interactions.calls],
            ["click_button", "click_link", "back"],
        )
        self.assertEqual(len(result.successful_actions), 3)

    def test_execution_stops_at_first_failed_step(self):
        failed = InteractionResult(False, "click_button", "button not found", {})
        interactions = FakeInteractions({"Open menu": failed})
        executor = ActionExecutor(None, interaction_layer=interactions)
        plan = {
            "steps": [
                {"action": "click_button", "name": "Open menu"},
                {"action": "click_link", "name": "Tasks"},
            ]
        }

        result = executor.execute(plan)

        self.assertFalse(result.succeeded)
        self.assertIn("Step 1 (click_button) failed", result.failed_actions[0])
        self.assertEqual(len(interactions.calls), 1)

    def test_unregistered_action_is_rejected_before_execution(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, interaction_layer=interactions)

        result = executor.execute({"action": "invent_selector", "selector": ".secret"})

        self.assertFalse(result.succeeded)
        self.assertIn("not registered", result.failed_actions[0])
        self.assertEqual(interactions.calls, [])

    def test_entire_plan_is_validated_before_any_step_runs(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, interaction_layer=interactions)

        result = executor.execute({
            "steps": [
                {"action": "click_button", "name": "Open menu"},
                {"action": "unknown_action"},
            ]
        })

        self.assertFalse(result.succeeded)
        self.assertIn("not registered", result.failed_actions[0])
        self.assertEqual(interactions.calls, [])

    def test_non_object_plan_is_rejected_without_crashing(self):
        result = ActionExecutor(None).execute([{"action": "logout"}])

        self.assertFalse(result.succeeded)
        self.assertIn("must be an object", result.failed_actions[0])

    def test_delete_requires_a_specific_target_even_when_called_directly(self):
        executor = ActionExecutor(None, confirm=lambda prompt: self.fail("must not ask to confirm an ambiguous target"))
        executor._matching_tasks = lambda filters: self.fail("must not inspect or delete an unscoped target")

        result = executor.execute({"action": "delete_task", "filters": {}})

        self.assertFalse(result.succeeded)
        self.assertIn("specific valid task target", result.failed_actions[0])

    def test_delete_confirmation_can_be_cancelled_without_mutation(self):
        prompts = []
        executor = ActionExecutor(None, confirm=lambda prompt: prompts.append(prompt) or "no")
        executor._matching_tasks = lambda filters: [
            {"title": "Alpha", "priority": "High", "status": "To Do"}
        ]

        result = executor.execute(
            {"action": "delete_task", "filters": {"title": "Alpha"}}
        )

        self.assertFalse(result.succeeded)
        self.assertEqual(len(prompts), 1)
        self.assertIn("Permanently delete 1 task", prompts[0])
        self.assertIn("no tasks were deleted", result.failed_actions[0])

    def test_explicit_all_task_delete_clears_priority_filter_before_confirmation(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, confirm=lambda prompt: "no", interaction_layer=interactions)
        executor._matching_tasks = lambda filters: [
            {"title": "Alpha", "priority": "High", "status": "To Do"}
        ]

        result = executor.execute({"action": "delete_task", "filters": {"all": True}})

        self.assertFalse(result.succeeded)
        self.assertEqual(interactions.calls[0][0], "select_observed_option")
        self.assertEqual(interactions.calls[0][2], "All Priorities")
        self.assertIn("no tasks were deleted", result.failed_actions[0])

    def test_bulk_status_change_confirmation_can_be_cancelled(self):
        prompts = []
        executor = ActionExecutor(None, confirm=lambda prompt: prompts.append(prompt) or "no")
        executor._matching_tasks = lambda filters: [
            {"title": "Alpha", "priority": "High", "status": "To Do"},
            {"title": "Beta", "priority": "High", "status": "To Do"},
        ]

        result = executor.execute({
            "action": "update_task_status",
            "filters": {"priority": "High", "status": "To Do"},
            "new_status": "In Progress",
        })

        self.assertFalse(result.succeeded)
        self.assertEqual(len(prompts), 1)
        self.assertIn("Move 2 task(s)", prompts[0])
        self.assertIn("no tasks were changed", result.failed_actions[0])

    def test_cancelled_destructive_step_stops_later_plan_steps(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(
            None, confirm=lambda prompt: "no", interaction_layer=interactions
        )
        executor._matching_tasks = lambda filters: [
            {"title": "Alpha", "priority": "High", "status": "To Do"}
        ]

        result = executor.execute({
            "steps": [
                {"action": "delete_task", "filters": {"title": "Alpha"}},
                {"action": "change_theme", "theme": "dark"},
            ]
        })

        self.assertFalse(result.succeeded)
        self.assertEqual(interactions.calls, [])
        self.assertIn("Step 1 (delete_task) failed", result.failed_actions[0])

    def test_invalid_status_is_rejected_before_task_lookup(self):
        executor = ActionExecutor(None, confirm=lambda prompt: self.fail("invalid plan cannot request confirmation"))
        executor._matching_tasks = lambda filters: self.fail("invalid status must be rejected before lookup")

        result = executor.execute({
            "action": "update_task_status",
            "filters": {"title": "Alpha"},
            "new_status": "Archived",
        })

        self.assertFalse(result.succeeded)
        self.assertIn("valid destination status", result.failed_actions[0])

    def test_filter_tasks_uses_observed_dropdown_interaction(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, interaction_layer=interactions)
        executor._read_tasks = lambda: [
            {"title": "Urgent", "priority": "High", "status": "To Do"}
        ]

        result = executor.execute({"action": "filter_tasks", "priority": "High"})

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual(interactions.calls[0][0], "select_observed_option")
        self.assertEqual(interactions.calls[0][2], "High")

    def test_logout_uses_ui_interaction_with_expected_login_page(self):
        interactions = FakeInteractions()
        executor = ActionExecutor(None, interaction_layer=interactions)

        result = executor.execute({"action": "logout"})

        self.assertTrue(result.succeeded, result.failed_actions)
        self.assertEqual(interactions.calls[0][0], "click_button")
        self.assertEqual(interactions.calls[0][1], "Logout")
        self.assertEqual(interactions.calls[0][2], ExpectedChange("text", "Email Address"))


if __name__ == "__main__":
    unittest.main()
