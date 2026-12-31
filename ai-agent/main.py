import json
from collections.abc import Callable

from config import ConfigurationError, load_config
from agent.ai_client import AIClient, AIClientError
from agent.planner import ActionPlanner, ClarificationNeeded, PlanValidationError
from agent.action_executor import ActionExecutor, ExecutionSummary
from browser.browser_manager import BrowserManager, BrowserManagerError


def run_interactive_session(
    planner: ActionPlanner,
    executor: ActionExecutor,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], object] = print,
    observe_fn: Callable[[], dict[str, object]] | None = None,
) -> None:
    """Read instructions until the user exits, planning and executing each one."""
    output_fn("Welcome to the AI Autonomous Agent.")
    output_fn("Type an instruction, or enter 'exit' or 'quit' to end the session.")
    pending_instruction: str | None = None

    while True:
        try:
            instruction = input_fn("Agent > ").strip()
        except (EOFError, KeyboardInterrupt):
            output_fn("Agent session ended.")
            return

        if instruction.casefold() in {"exit", "quit"}:
            output_fn("Agent session ended.")
            return
        if not instruction:
            output_fn("Please enter an instruction.")
            continue

        if pending_instruction is not None:
            instruction = f"{pending_instruction}\nUser clarification: {instruction}"

        try:
            observation = observe_fn() if observe_fn is not None else None
            if observe_fn is not None:
                plan = planner.create_plan(instruction, observation=observation)
            else:
                plan = planner.create_plan(instruction)
        except ClarificationNeeded as error:
            pending_instruction = instruction
            output_fn(str(error))
            continue
        except (AIClientError, PlanValidationError) as error:
            pending_instruction = None
            output_fn(f"Could not create a valid action plan: {error}")
            continue
        except Exception as error:
            pending_instruction = None
            output_fn(f"Instruction failed during planning: {error}")
            continue

        pending_instruction = None

        output_fn("Validated action plan:")
        output_fn(json.dumps(plan, indent=2, ensure_ascii=False))
        try:
            result: ExecutionSummary = executor.execute(plan)
        except Exception as error:
            output_fn(f"Execution failed: {error}")
            continue

        output_fn("Execution result:")
        output_fn(f"Action: {result.action}")
        output_fn(f"Successful actions: {len(result.successful_actions)}")
        for item in result.successful_actions:
            output_fn(f"  SUCCESS: {item}")
        output_fn(f"Failed actions: {len(result.failed_actions)}")
        for item in result.failed_actions:
            output_fn(f"  FAILED: {item}")
        if result.matches:
            output_fn("Matching tasks:")
            for task in result.matches:
                output_fn(f"  - {task['title']} | {task['priority']} | {task['status']}")


def main() -> int:
    try:
        config = load_config()
    except ConfigurationError as error:
        print(f"Configuration error: {error}")
        return 1

    browser = BrowserManager(
        target_app_url=config.target_app_url,
        email=config.taskboard_email,
        password=config.taskboard_password,
        cdp_url=config.chrome_cdp_url,
    )
    try:
        browser.start()
        browser.login()
        if browser.page is None:
            raise BrowserManagerError("BrowserManager connected without a TaskBoard page.")

        planner = ActionPlanner(AIClient(config))
        executor = ActionExecutor(
            browser.page,
            interaction_layer=browser.interaction_layer(),
            login_email=config.taskboard_email,
            login_password=config.taskboard_password,
        )
        print(f"AI model: {config.openrouter_model}")
        run_interactive_session(planner, executor, observe_fn=browser.observe_page)
        return 0
    except (AIClientError, PlanValidationError, BrowserManagerError) as error:
        print(f"Agent startup error: {error}")
        return 1
    finally:
        # BrowserManager.close only disconnects Playwright; the remote Chrome context stays open.
        browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
