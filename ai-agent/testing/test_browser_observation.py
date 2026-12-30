import unittest
from unittest.mock import Mock

from browser.browser_manager import BrowserManager


class BrowserManagerObservationTests(unittest.TestCase):
    def test_observe_page_returns_metadata_and_visible_interactive_controls(self):
        page = Mock()
        page.url = "http://localhost:5173/board"
        page.title.return_value = "TaskBoard"
        page.locator.return_value.inner_text.return_value = "Visible board content"
        page.locator.return_value.evaluate_all.return_value = [
            {
                "kind": "buttons",
                "accessible_name": "+ New Task",
                "tag": "button",
                "enabled": True,
            },
            {
                "kind": "buttons",
                "accessible_name": "Dark Mode",
                "tag": "button",
                "enabled": True,
            },
            {
                "kind": "links",
                "accessible_name": "Board",
                "tag": "a",
                "destination": "http://localhost:5173/board",
                "enabled": True,
            },
            {
                "kind": "inputs",
                "accessible_name": "Task title",
                "tag": "input",
                "type": "text",
                "field_name": "title",
                "enabled": True,
            },
            {
                "kind": "selects",
                "accessible_name": "Priority",
                "tag": "select",
                "options": [
                    {"label": "Low", "value": "low", "selected": False},
                    {"label": "High", "value": "high", "selected": True},
                ],
                "enabled": True,
            },
            {
                "kind": "other_controls",
                "accessible_name": "Task options",
                "tag": "div",
                "role": "menuitem",
                "enabled": True,
            },
        ]
        manager = BrowserManager("http://localhost:5173", "", "")
        manager.page = page

        observation = manager.observe_page()

        self.assertEqual(observation["url"], page.url)
        self.assertEqual(observation["title"], "TaskBoard")
        self.assertEqual(observation["visible_text"], "Visible board content")
        self.assertEqual(
            [item["accessible_name"] for item in observation["buttons"]],
            ["+ New Task", "Dark Mode"],
        )
        self.assertEqual(
            observation["links"][0]["destination"], "http://localhost:5173/board"
        )
        self.assertEqual(observation["inputs"][0]["field_name"], "title")
        self.assertEqual(observation["selects"][0]["options"][1]["value"], "high")
        self.assertEqual(observation["other_controls"][0]["role"], "menuitem")


if __name__ == "__main__":
    unittest.main()
