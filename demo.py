import os
from datetime import timedelta

from deepagents import create_deep_agent
from langchain_opensandbox import OpenSandboxBackend
from opensandbox import SandboxSync
from opensandbox.config.connection_sync import ConnectionConfigSync


def main() -> None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("Set ANTHROPIC_API_KEY in the Agent process environment.")

    connection = ConnectionConfigSync(
        domain=os.getenv("SANDBOX_DOMAIN", "127.0.0.1:8080"),
        api_key=os.getenv("SANDBOX_API_KEY"),
        protocol=os.getenv("SANDBOX_PROTOCOL", "http"),
    )
    sandbox = SandboxSync.create(
        "python:3.12",
        connection_config=connection,
        timeout=timedelta(minutes=10),
    )
    try:
        print(f"Sandbox ready: {sandbox.id}", flush=True)
        backend = OpenSandboxBackend(sandbox=sandbox, timeout=300)
        agent = create_deep_agent(
            model="anthropic:claude-sonnet-4-6",
            tools=[],
            backend=backend,
            system_prompt="Use the sandbox tools to write and execute Python.",
        )
        result = agent.invoke(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Use write_file to create /tmp/fib.py. Make it print "
                            "the first ten Fibonacci numbers starting from 0, "
                            "on one line separated by spaces. Then use execute "
                            "to run python /tmp/fib.py in the sandbox."
                        ),
                    }
                ]
            }
        )

        called_tools = set()
        for message in result["messages"]:
            for call in getattr(message, "tool_calls", []):
                tool_name = call["name"]
                print(f"Agent tool: {tool_name}", flush=True)
                called_tools.add(tool_name)
        missing_tools = {"write_file", "execute"} - called_tools
        if missing_tools:
            raise RuntimeError(f"Missing Agent tool calls: {', '.join(sorted(missing_tools))}")

        check = backend.execute("python /tmp/fib.py")
        expected = "0 1 1 2 3 5 8 13 21 34"
        output = " ".join(check.output.split())
        if check.exit_code != 0 or output != expected:
            raise RuntimeError(f"Sandbox verification failed: {check.output}")
        print(f"Verified sandbox output: {output}", flush=True)
    finally:
        sandbox.destroy()
        print(f"Sandbox destroy requested successfully: {sandbox.id}", flush=True)


if __name__ == "__main__":
    main()
