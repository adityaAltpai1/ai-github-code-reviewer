import unittest

from agent.action_executor import ExecutionSummary
from agent.planner import ClarificationNeeded, PlanValidationError
from main import run_interactive_session


class FakePlanner:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.instructions = []
        self.observations = []

    def create_plan(self, instruction, observation=None):
        self.instructions.append(instruction)
        self.observations.append(observation)
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeExecutor:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.plans = []

    def execute(self, plan):
        self.plans.append(plan)
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class InteractiveSessionTests(unittest.TestCase):
    def run_session(self, commands, planner, executor):
        pending = iter(commands)
        prompts = []
        output = []

        def input_fn(prompt):
            prompts.append(prompt)
            return next(pending)

        run_interactive_session(planner, executor, input_fn, output.append)
        return prompts, output

    def test_exit_and_quit_end_without_planning(self):
        for command in ("exit", "QUIT"):
            with self.subTest(command=command):
                planner = FakePlanner([])
                executor = FakeExecutor([])

                prompts, output = self.run_session([command], planner, executor)

                self.assertEqual(prompts, ["Agent > "])
                self.assertEqual(planner.instructions, [])
                self.assertTrue(any("session ended" in line for line in output))

    def test_each_instruction_is_planned_and_execution_result_is_displayed(self):
        plan = {"action": "search_tasks", "filters": {}}
        result = ExecutionSummary(
            action="search_tasks",
            successful_actions=["Search completed: found 1 matching task(s)."],
            matches=[{"title": "A task", "priority": "High", "status": "To Do"}],
        )
        planner = FakePlanner([plan])
        executor = FakeExecutor([result])

        prompts, output = self.run_session(
            ["find tasks", "quit"], planner, executor
        )

        self.assertEqual(prompts, ["Agent > ", "Agent > "])
        self.assertEqual(planner.instructions, ["find tasks"])
        self.assertEqual(executor.plans, [plan])
        self.assertTrue(any("Successful actions: 1" in line for line in output))
        self.assertTrue(any("A task | High | To Do" in line for line in output))

    def test_invalid_plan_does_not_end_the_session(self):
        plan = {"action": "create_task", "title": "A task", "count": 1}
        planner = FakePlanner([PlanValidationError("invalid response"), plan])
        executor = FakeExecutor([ExecutionSummary(action="create_task")])

        self.run_session(["bad instruction", "create a task", "exit"], planner, executor)

        self.assertEqual(planner.instructions, ["bad instruction", "create a task"])
        self.assertEqual(executor.plans, [plan])

    def test_clarification_answer_is_attached_to_original_request(self):
        plan = {"action": "change_theme", "theme": "dark"}
        planner = FakePlanner([ClarificationNeeded("Light or dark?"), plan])
        executor = FakeExecutor([ExecutionSummary(action="change_theme")])

        _, output = self.run_session(["change the theme", "dark", "exit"], planner, executor)

        self.assertEqual(len(planner.instructions), 2)
        self.assertEqual(planner.instructions[0], "change the theme")
        self.assertIn("change the theme", planner.instructions[1])
        self.assertIn("User clarification: dark", planner.instructions[1])
        self.assertEqual(executor.plans, [plan])
        self.assertIn("Light or dark?", output)

    def test_execution_error_does_not_end_the_session(self):
        plan = {"action": "search_tasks", "filters": {}}
        planner = FakePlanner([plan, plan])
        executor = FakeExecutor(
            [RuntimeError("temporary browser error"), ExecutionSummary(action="search_tasks")]
        )

        self.run_session(["first request", "second request", "quit"], planner, executor)

        self.assertEqual(planner.instructions, ["first request", "second request"])
        self.assertEqual(executor.plans, [plan, plan])

    def test_current_observation_is_passed_to_planner(self):
        plan = {"action": "search_tasks", "filters": {}}
        planner = FakePlanner([plan])
        executor = FakeExecutor([ExecutionSummary(action="search_tasks")])
        observation = {
            "url": "http://localhost:5173/board",
            "buttons": [{"accessible_name": "+ New Task"}],
        }

        self.run_session_with_observation(
            ["find tasks", "quit"], planner, executor, observation
        )

        self.assertEqual(planner.observations, [observation])

    def run_session_with_observation(self, commands, planner, executor, observation):
        pending = iter(commands)
        run_interactive_session(
            planner,
            executor,
            lambda prompt: next(pending),
            lambda line: None,
            observe_fn=lambda: observation,
        )


if __name__ == "__main__":
    unittest.main()
