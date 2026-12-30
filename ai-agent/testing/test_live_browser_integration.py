"""Opt-in end-to-end checks against the local TaskBoard and dedicated Chrome.

Run with RUN_LIVE_BROWSER_E2E=1 after TaskBoard and the dedicated CDP Chrome are
running. The test creates and removes only uniquely named temporary tasks.
"""

import os
import unittest
import uuid
from urllib.request import urlopen

from agent.action_executor import ActionExecutor
from agent.ai_client import AIClient
from agent.browser_interactions import BrowserInteractionLayer
from agent.planner import ActionPlanner, PlanValidationError
from browser.browser_manager import BrowserManager
from config import load_config
from main import run_interactive_session


LIVE_TESTS_ENABLED = os.getenv("RUN_LIVE_BROWSER_E2E") == "1"


@unittest.skipUnless(
    LIVE_TESTS_ENABLED,
    "Set RUN_LIVE_BROWSER_E2E=1 to use the live TaskBoard, OpenRouter, and CDP Chrome.",
)
class LiveBrowserEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config()
        cls.browser = cls._new_browser()
        cls.browser.start()
        cls.browser.login()
        cls.planner = ActionPlanner(AIClient(cls.config))
        cls.executor = ActionExecutor(
            cls.browser.page,
            confirm=lambda prompt: "yes",
            interaction_layer=cls.browser.interaction_layer(),
        )
        cls.test_title = f"Agent E2E {uuid.uuid4().hex[:10]}"
        cls.created = False

    @classmethod
    def _new_browser(cls):
        return BrowserManager(
            cls.config.target_app_url,
            cls.config.taskboard_email,
            cls.config.taskboard_password,
            cls.config.chrome_cdp_url,
        )

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "created", False) and cls.browser.page is not None:
            cleanup = ActionExecutor(
                cls.browser.page,
                confirm=lambda prompt: "yes",
                interaction_layer=cls.browser.interaction_layer(),
            )
            cleanup.execute({"action": "delete_task", "filters": {"title": cls.test_title}})
        cls.browser.close()

    def plan(self, instruction):
        return self.planner.create_plan(instruction, observation=self.browser.observe_page())

    def execute(self, plan):
        return self.executor.execute(plan)

    def test_live_agent_workflows_and_session_safety(self):
        observation = self.browser.observe_page()
        self.assertTrue(observation["url"].endswith("/board"))
        self.assertIn("TaskBoard", observation["title"])
        self.assertTrue(all(name in observation["visible_text"] for name in ("To Do", "In Progress", "Done")))

        # TaskBoard currently exposes no navigation links; an unobserved target
        # must fail without moving away from the logged-in board.
        board_url = observation["url"]
        self.assertEqual(observation["links"], [])
        refused = self.browser.interaction_layer().navigate_to_observed_url(
            f"{self.config.target_app_url}/login"
        )
        self.assertFalse(refused.success)
        self.assertEqual(self.browser.observe_page()["url"], board_url)

        logout = self.execute({"action": "logout"})
        self.assertTrue(logout.succeeded, logout.failed_actions)
        self.assertTrue(self.browser.observe_page()["url"].endswith("/login"))
        self.browser.login()
        self.assertTrue(self.browser.observe_page()["url"].endswith("/board"))

        create_plan = self.plan(
            f"Create exactly 2 high priority tasks named '{self.test_title}'"
        )
        self.assertEqual(create_plan.get("action"), "create_task")
        self.assertEqual(create_plan.get("count"), 2)
        self.assertEqual(create_plan.get("priority"), "High")
        self.assertEqual(create_plan.get("title"), self.test_title)
        type(self).created = True
        created = self.execute(create_plan)
        self.assertTrue(created.succeeded, created.failed_actions)
        self.assertEqual(
            len(self.executor._matching_tasks({"title": self.test_title})), 2
        )

        search_plan = self.plan(f"Search tasks with title '{self.test_title}'")
        self.assertEqual(search_plan.get("action"), "search_tasks")
        searched = self.execute(search_plan)
        self.assertTrue(searched.succeeded, searched.failed_actions)
        self.assertEqual(len(searched.matches), 2)

        filter_plan = self.plan("Filter high priority tasks")
        self.assertEqual(filter_plan.get("action"), "filter_tasks")
        filtered = self.execute(filter_plan)
        self.assertTrue(filtered.succeeded, filtered.failed_actions)
        visible = self.executor._read_tasks()
        self.assertTrue(all(task["priority"] == "High" for task in visible))
        self.assertTrue(any(task["title"] == self.test_title for task in visible))

        update_plan = self.plan(
            f"Move tasks named '{self.test_title}' to In Progress"
        )
        self.assertEqual(update_plan.get("action"), "update_task_status")
        self.assertEqual(update_plan.get("filters", {}).get("title"), self.test_title)
        self.assertEqual(update_plan.get("new_status"), "In Progress")

        # A declined destructive/bulk confirmation must leave both tasks intact.
        cancel_executor = ActionExecutor(
            self.browser.page,
            confirm=lambda prompt: "no",
            interaction_layer=self.browser.interaction_layer(),
        )
        cancelled = cancel_executor.execute(update_plan)
        self.assertFalse(cancelled.succeeded)
        self.assertEqual(
            len(self.executor._matching_tasks({"title": self.test_title})), 2
        )

        updated = self.execute(update_plan)
        self.assertTrue(updated.succeeded, updated.failed_actions)
        self.assertEqual(
            [task["status"] for task in self.executor._matching_tasks({"title": self.test_title})],
            ["In Progress", "In Progress"],
        )

        dark = self.plan("Change theme to dark")
        self.assertEqual(dark, {"action": "change_theme", "theme": "dark"})
        dark_result = self.execute(dark)
        self.assertTrue(dark_result.succeeded, dark_result.failed_actions)
        self.assertTrue(any(button.get("title") == "Light Mode" for button in self.browser.observe_page()["buttons"]))

        # Exercise the actual conversational loop: the first request asks, the
        # answer is combined with it, and the resulting UI change is verified.
        answers = iter(("change the theme", "light", "quit"))
        transcript = []
        run_interactive_session(
            self.planner,
            self.executor,
            input_fn=lambda prompt: next(answers),
            output_fn=transcript.append,
            observe_fn=self.browser.observe_page,
        )
        self.assertTrue(any("Do you want light or dark mode?" in line for line in transcript))
        self.assertTrue(any(button.get("title") == "Dark Mode" for button in self.browser.observe_page()["buttons"]))

        with self.assertRaises(PlanValidationError):
            self.plan("Open a weather website")
        failed = self.execute({"action": "click_button", "name": "Unobserved Control"})
        self.assertFalse(failed.succeeded)
        self.assertTrue(self.browser.observe_page()["url"].endswith("/board"))

        delete_plan = self.plan(f"Delete tasks named '{self.test_title}'")
        self.assertEqual(delete_plan.get("action"), "delete_task")
        self.assertEqual(delete_plan.get("filters", {}).get("title"), self.test_title)
        deleted = self.execute(delete_plan)
        self.assertTrue(deleted.succeeded, deleted.failed_actions)
        self.assertEqual(self.executor._matching_tasks({"title": self.test_title}), [])
        type(self).created = False

        # Disconnect/reconnect only the Playwright client; Chrome remains alive.
        self.browser.close()
        self.browser = self._new_browser()
        self.browser.start()
        self.browser.login()
        self.executor = ActionExecutor(
            self.browser.page,
            confirm=lambda prompt: "yes",
            interaction_layer=self.browser.interaction_layer(),
        )
        self.assertTrue(self.browser.observe_page()["url"].endswith("/board"))
        with urlopen(f"{self.config.chrome_cdp_url}/json/version", timeout=5) as response:
            self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()
