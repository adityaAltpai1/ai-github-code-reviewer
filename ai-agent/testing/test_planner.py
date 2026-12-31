"""Unit tests for task quantity planning."""

import json
import unittest

from agent.planner import (
    ActionPlanner,
    ClarificationNeeded,
    IntentClassifier,
    PlanValidationError,
)


class FakeAIClient:
    def __init__(self, response: str):
        self.response = response
        self.instructions = []

    def send_instruction(self, instruction: str) -> str:
        self.instructions.append(instruction)
        return self.response


class ActionPlannerQuantityTests(unittest.TestCase):
    def planner_for(self, response: dict) -> ActionPlanner:
        return ActionPlanner(FakeAIClient(json.dumps(response)))

    def test_intent_classifier_separates_supported_categories(self):
        cases = (
            ("Add 5 high priority tasks", "task_management", "create_task"),
            ("Change theme to dark", "ui_control", "change_theme"),
            ("Logout", "ui_control", "logout"),
            ("Login again", "ui_control", "login"),
            ("loged in my website", "ui_control", "login"),
            ("login to my website", "ui_control", "login"),
            ("please login", "ui_control", "login"),
            ("Open dashboard", "navigation", "navigate"),
            ("Go back", "navigation", "browser_back"),
            ("Change the theme", "clarification_needed", "change_theme"),
            ("Navigate between available sections", "clarification_needed", "navigate"),
            ("Open a weather website", "unsupported", None),
        )
        for instruction, category, action in cases:
            with self.subTest(instruction=instruction):
                classification = IntentClassifier.classify(instruction)
                self.assertEqual(classification.category, category)
                self.assertEqual(classification.action, action)

    def test_current_observation_is_included_in_task_planning_prompt(self):
        client = FakeAIClient(json.dumps({"action": "search_tasks", "filters": {}}))
        planner = ActionPlanner(client)
        observation = {
            "url": "http://localhost:5173/board",
            "buttons": [{"accessible_name": "+ New Task"}],
        }

        planner.create_plan("Find all tasks", observation=observation)

        self.assertIn(json.dumps(observation), client.instructions[0])

    def test_multi_step_task_workflow_is_returned_in_execution_order(self):
        plan = {
            "steps": [
                {"action": "filter_tasks", "priority": "High"},
                {
                    "action": "update_task_status",
                    "filters": {"priority": "High"},
                    "new_status": "In Progress",
                },
            ]
        }
        client = FakeAIClient(json.dumps(plan))
        planner = ActionPlanner(client)

        result = planner.create_plan(
            "Filter high priority tasks and move matching tasks to In Progress",
            observation={"selects": []},
        )

        self.assertEqual(result, plan)
        self.assertIn("Available registered actions", client.instructions[0])
        self.assertIn('"selects": []', client.instructions[0])

    def test_single_step_wrapper_is_normalized_to_one_action(self):
        client = FakeAIClient(json.dumps({
            "steps": [{"action": "search_tasks", "filters": {"title": "Alpha"}}]
        }))
        planner = ActionPlanner(client)

        plan = planner.create_plan("Search tasks titled 'Alpha'")

        self.assertEqual(
            plan, {"action": "search_tasks", "filters": {"title": "Alpha"}}
        )

    def test_multi_step_plan_rejects_an_action_outside_its_intent_category(self):
        client = FakeAIClient(
            json.dumps({"steps": [{"action": "logout"}, {"action": "delete_task", "filters": {"title": "x"}}]})
        )
        planner = ActionPlanner(client)

        with self.assertRaisesRegex(PlanValidationError, "outside the classified ui_control category"):
            planner.create_plan("Change theme to dark and logout", observation={})

    def test_single_task_defaults_count_to_one(self):
        planner = self.planner_for({"action": "create_task", "title": "Update docs"})

        plan = planner.create_plan("Create a task called Update docs")

        self.assertEqual(plan["count"], 1)

    def test_multiple_task_instruction_preserves_requested_count(self):
        planner = self.planner_for(
            {
                "action": "create_task",
                "title": "Task",
                "priority": "High",
                "count": 1,
            }
        )

        plan = planner.create_plan("Add 10 tasks with High priority")

        self.assertEqual(
            plan,
            {
                "action": "create_task",
                "title": "Task",
                "priority": "High",
                "count": 10,
            },
        )

    def test_written_quantity_is_extracted(self):
        planner = self.planner_for({"action": "create_task", "title": "Task"})

        plan = planner.create_plan("Add ten tasks")

        self.assertEqual(plan["count"], 10)

    def test_numbered_priority_variations_create_an_ordered_priority_list(self):
        for instruction in (
            "add 3 task 1 is low priority and 2 is high priority",
            "create three tasks: first task low priority, second task high-priority",
            "make 3 tasks, task 1 should be set to low and task 2 should be high",
        ):
            with self.subTest(instruction=instruction):
                planner = self.planner_for({"action": "create_task", "title": "Task"})
                plan = planner.create_plan(instruction)
                self.assertEqual(plan["count"], 3)
                self.assertEqual(plan["priorities"], ["Low", "High", "High"])
                self.assertNotIn("priority", plan)

    def test_exact_live_mixed_priority_command_uses_deterministic_real_planner_path(self):
        client = FakeAIClient(
            json.dumps({"action": "update_task_status", "filters": {}, "new_status": "Done"})
        )
        planner = ActionPlanner(client)

        plan = planner.create_plan("add 3 task 1 low 2 high priority")

        self.assertEqual(
            plan,
            {
                "action": "create_task",
                "title": "Task",
                "count": 3,
                "priorities": ["Low", "High", "High"],
            },
        )
        self.assertEqual(client.instructions, [])

    def test_priority_adjective_does_not_hide_requested_quantity(self):
        planner = self.planner_for(
            {"action": "create_task", "title": "Task", "priority": "High"}
        )

        plan = planner.create_plan("Create 2 high priority tasks")

        self.assertEqual(plan["count"], 2)

    def test_change_theme_without_mode_asks_for_light_or_dark(self):
        client = FakeAIClient('{"action":"create_task","title":"change the theme"}')
        planner = ActionPlanner(client)

        with self.assertRaisesRegex(PlanValidationError, "light or dark mode"):
            planner.create_plan("change the theme")

        self.assertEqual(client.instructions, [])

    def test_incomplete_task_commands_ask_for_the_missing_information(self):
        cases = (
            ("delete tasks", "Which task or tasks should I delete?"),
            ("filter tasks", "Which priority should I filter by?"),
            ("move tasks", "What status should I move the matching tasks to?"),
            ("move tasks to In Progress", "Which tasks should I update?"),
            ("search tasks", "What should I search for?"),
        )
        for instruction, question in cases:
            with self.subTest(instruction=instruction):
                planner = ActionPlanner(FakeAIClient("{}"))
                with self.assertRaisesRegex(ClarificationNeeded, question):
                    planner.create_plan(instruction)

    def test_bare_create_or_open_command_asks_a_follow_up(self):
        for instruction in ("create", "open"):
            with self.subTest(instruction=instruction):
                with self.assertRaises(ClarificationNeeded):
                    ActionPlanner(FakeAIClient("{}")).create_plan(instruction)

    def test_model_can_return_a_conversational_clarification(self):
        planner = self.planner_for({"clarification": "Which task title should I use?"})

        with self.assertRaisesRegex(ClarificationNeeded, "Which task title"):
            planner.create_plan("Delete the task named Alpha", observation={"visible_text": "Board"})

    def test_delete_without_a_target_is_clarification_not_an_action(self):
        planner = self.planner_for({"action": "delete_task", "filters": {}})

        with self.assertRaisesRegex(ClarificationNeeded, "Which task or tasks"):
            planner.create_plan("Delete the task called Alpha")

    def test_explicit_all_tasks_is_a_valid_scoped_bulk_request(self):
        planner = self.planner_for({
            "action": "delete_task",
            "filters": {"all": True},
        })

        plan = planner.create_plan("Delete all tasks")

        self.assertEqual(plan, {"action": "delete_task", "filters": {"all": True}})

    def test_switch_to_dark_mode_returns_change_theme_plan(self):
        client = FakeAIClient("")
        planner = ActionPlanner(client)

        plan = planner.create_plan("switch to dark mode")

        self.assertEqual(plan, {"action": "change_theme", "theme": "dark"})
        self.assertEqual(client.instructions, [])

    def test_enable_light_theme_returns_change_theme_plan(self):
        client = FakeAIClient("")
        planner = ActionPlanner(client)

        plan = planner.create_plan("enable light theme")

        self.assertEqual(plan, {"action": "change_theme", "theme": "light"})
        self.assertEqual(client.instructions, [])

    def test_change_theme_schema_rejects_unsupported_theme_value(self):
        planner = self.planner_for({})

        with self.assertRaisesRegex(PlanValidationError, "light.*dark"):
            planner._parse_and_validate(
                json.dumps({"action": "change_theme", "theme": "blue"})
            )

    def test_unrelated_unsupported_instruction_never_reaches_task_planner(self):
        client = FakeAIClient('{"action":"create_task","title":"open the weather"}')
        planner = ActionPlanner(client)

        with self.assertRaisesRegex(PlanValidationError, "supported TaskBoard action"):
            planner.create_plan("open the weather website")

        self.assertEqual(client.instructions, [])

    def test_logout_is_planned_without_task_fallback(self):
        client = FakeAIClient(json.dumps({"action": "create_task", "title": "Logout"}))
        planner = ActionPlanner(client)

        self.assertEqual(planner.create_plan("Logout"), {"action": "logout"})
        self.assertEqual(client.instructions, [])

    def test_login_is_planned_without_model_or_hardcoded_credentials(self):
        client = FakeAIClient("not used")
        planner = ActionPlanner(client)
        for instruction in ("loged in my website", "login to my website", "please login"):
            with self.subTest(instruction=instruction):
                self.assertEqual(planner.create_plan(instruction), {"action": "login"})
        self.assertEqual(client.instructions, [])

    def test_navigation_category_rejects_task_action_from_model(self):
        client = FakeAIClient(json.dumps({"action": "create_task", "title": "Dashboard"}))
        planner = ActionPlanner(client)

        with self.assertRaisesRegex(PlanValidationError, "outside the classified navigation category"):
            planner.create_plan("Open dashboard", observation={"links": []})

        self.assertEqual(len(client.instructions), 1)

    def test_task_intent_rejects_a_different_model_action(self):
        client = FakeAIClient(
            json.dumps({"action": "create_task", "title": "change the theme"})
        )
        planner = ActionPlanner(client)

        with self.assertRaisesRegex(PlanValidationError, "classified as update_task_status"):
            planner.create_plan("change task status for tasks named Alpha to Done")

    def test_non_positive_or_non_integer_count_is_rejected(self):
        for invalid_count in (0, -1, 1.5, True):
            with self.subTest(count=invalid_count):
                planner = self.planner_for(
                    {"action": "create_task", "title": "Task", "count": invalid_count}
                )
                with self.assertRaisesRegex(PlanValidationError, "positive integer"):
                    planner.create_plan("Create a task")

    def test_non_positive_requested_quantity_is_rejected(self):
        planner = self.planner_for({"action": "create_task", "title": "Task"})

        with self.assertRaisesRegex(PlanValidationError, "positive integer"):
            planner.create_plan("Add 0 tasks")

    def test_add_five_tasks_without_title_uses_task_base_title_and_low_priority(self):
        planner = self.planner_for(
            {
                "action": "create_task",
                "title": "",
                "priority": "Low",
                "count": 5,
            }
        )

        plan = planner.create_plan("Add 5 tasks with low priority")

        self.assertEqual(
            plan,
            {
                "action": "create_task",
                "title": "Task",
                "priority": "Low",
                "count": 5,
            },
        )

    def test_explicit_task_title_is_preserved(self):
        planner = self.planner_for(
            {
                "action": "create_task",
                "title": "Login API",
                "priority": "High",
            }
        )

        plan = planner.create_plan("Create a task named Login API with high priority")

        self.assertEqual(plan["title"], "Login API")
        self.assertEqual(plan["priority"], "High")
        self.assertEqual(plan["count"], 1)

    def test_create_one_task_without_title_uses_task_and_count_one(self):
        planner = self.planner_for({"action": "create_task"})

        plan = planner.create_plan("Create one task")

        self.assertEqual(plan, {"action": "create_task", "title": "Task", "count": 1})

    def test_search_and_update_plans_still_validate(self):
        search = self.planner_for({"action": "search_tasks", "filters": {}})
        update = self.planner_for(
            {
                "action": "update_task_status",
                "filters": {"priority": "High", "status": "To Do"},
                "new_status": "In Progress",
            }
        )

        self.assertEqual(search.create_plan("Find all tasks"), {"action": "search_tasks", "filters": {}})
        self.assertEqual(
            update.create_plan("Move high priority tasks from To Do to In Progress"),
            {
                "action": "update_task_status",
                "filters": {"priority": "High", "status": "To Do"},
                "new_status": "In Progress",
            },
        )


if __name__ == "__main__":
    unittest.main()
