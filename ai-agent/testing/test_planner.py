"""Unit tests for task quantity planning."""

import json
import unittest

from agent.planner import ActionPlanner, PlanValidationError


class FakeAIClient:
    def __init__(self, response: str):
        self.response = response

    def send_instruction(self, instruction: str) -> str:
        return self.response


class ActionPlannerQuantityTests(unittest.TestCase):
    def planner_for(self, response: dict) -> ActionPlanner:
        return ActionPlanner(FakeAIClient(json.dumps(response)))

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
