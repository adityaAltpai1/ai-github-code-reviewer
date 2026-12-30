import json

from config import ConfigurationError, load_config
from agent.ai_client import AIClient, AIClientError
from agent.planner import ActionPlanner, PlanValidationError
from agent.action_executor import ActionExecutor
from browser.browser_manager import BrowserManager, BrowserManagerError


def main() -> int:
    try:
        config = load_config()
    except ConfigurationError as error:
        print(f"Configuration error: {error}")
        return 1

    print(f"AI model: {config.openrouter_model}")
    instruction = input("Enter a browser automation instruction: ").strip()
    browser = BrowserManager(
        target_app_url=config.target_app_url,
        email=config.taskboard_email,
        password=config.taskboard_password,
        cdp_url=config.chrome_cdp_url,
    )
    try:
        ai_client = AIClient(config)
        planner = ActionPlanner(ai_client)
        plan = planner.create_plan(instruction)
        print("Structured action plan:")
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        browser.start()
        browser.login()

        executor = ActionExecutor(browser.page)
        result = executor.execute(plan)
        print("Execution summary:")
        print(f"Action: {result.action}")
        print(f"Successful actions: {len(result.successful_actions)}")
        for item in result.successful_actions:
            print(f"  SUCCESS: {item}")
        print(f"Failed actions: {len(result.failed_actions)}")
        for item in result.failed_actions:
            print(f"  FAILED: {item}")
        if result.matches:
            print("Matching tasks:")
            for task in result.matches:
                print(
                    f"  - {task['title']} | {task['priority']} | {task['status']}"
                )
        return 0 if result.succeeded else 1
    except (AIClientError, PlanValidationError, BrowserManagerError) as error:
        print(f"Agent error: {error}")
        return 1
    finally:
        browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
