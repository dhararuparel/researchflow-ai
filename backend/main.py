"""CLI entry point for ResearchFlow AI Phase 2."""

from __future__ import annotations

import sys

from app.agents import AgentExecutionError
from app.config import ConfigError, Settings, load_settings, redact_secrets
from app.graph.state import AgentState
from app.graph.workflow import DEFAULT_MAX_REVISIONS, build_workflow, create_initial_state
from app.tools import TavilySearchError

MIN_TOPIC_LENGTH = 3


def prompt_research_topic() -> str:
    """Prompt the user for a non-empty research topic and validate it."""
    while True:
        topic = input("Enter a research topic: ").strip()
        if not topic:
            print("Topic cannot be empty. Please enter a research topic.")
            continue
        if len(topic) < MIN_TOPIC_LENGTH:
            print(f"Please enter a more descriptive topic (at least {MIN_TOPIC_LENGTH} characters).")
            continue
        return topic


def run_cli() -> int:
    """Run the interactive ResearchFlow AI CLI workflow with revision tracing."""
    print("=" * 60)
    print("ResearchFlow AI - Multi-Agent Research Assistant (Phase 2)")
    print("=" * 60)

    settings: Settings | None = None
    try:
        settings = load_settings()
        topic = prompt_research_topic()
        workflow = build_workflow(settings)
        state: AgentState = create_initial_state(topic)
        agents_executed = 0

        print(f"\nStarting research on: {topic}\n")
        print("[RESEARCHER] Starting research")

        for update in workflow.stream(state, stream_mode="updates"):
            if "researcher" in update:
                agents_executed += 1
                state.update(update["researcher"])
                source_count = len(state.get("sources", []))
                print(f"[RESEARCHER] Retrieved {source_count} sources")
                print("\n[WRITER] Generating initial report")
            elif "writer" in update:
                agents_executed += 1
                state.update(update["writer"])
                rev_count = int(state.get("revision_count") or 0)
                if rev_count == 0:
                    print("\n[REVIEWER] Reviewing report")
                else:
                    print("\n[REVIEWER] Reviewing revised report")
            elif "reviewer" in update:
                agents_executed += 1
                state.update(update["reviewer"])
                decision = state.get("final_status") or (
                    "APPROVED" if state.get("approved") else "NEEDS_REVISION"
                )
                print(f"[REVIEWER] Decision: {decision}")

                rev_count = int(state.get("revision_count") or 0)
                max_revs = int(state.get("max_revisions", DEFAULT_MAX_REVISIONS))
                if not state.get("approved") and rev_count < max_revs:
                    print("\n[WORKFLOW] Sending feedback to Writer")
                    print(f"[WORKFLOW] Revision attempt: {rev_count + 1}/{max_revs}")
                    print("\n[WRITER] Revising report")
                else:
                    print("\n[WORKFLOW] Research completed")

        print("\n" + "=" * 60)
        print("FINAL RESEARCH REPORT")
        print("=" * 60)
        print(state.get("report", "").strip() or "No report generated.")

        final_status = state.get("final_status") or (
            "APPROVED" if state.get("approved") else "NEEDS_REVISION"
        )
        history = state.get("review_history") or []
        latest_score = history[-1].get("score") if history else "N/A"
        rev_count = int(state.get("revision_count") or 0)
        max_revs = int(state.get("max_revisions", DEFAULT_MAX_REVISIONS))

        print("\n" + "=" * 60)
        print(f"REVIEW SUMMARY (Status: {final_status})")
        print("=" * 60)
        print(state.get("review", "").strip() or "No review generated.")
        print("\n" + "-" * 60)
        print("WORKFLOW EXECUTION METRICS")
        print("-" * 60)
        print(f"Research Sources Retrieved : {len(state.get('sources', []))}")
        print(f"Revision Attempts Performed: {rev_count}/{max_revs}")
        print(f"Latest Review Score        : {latest_score}/10")
        print(f"Approval Status            : {bool(state.get('approved'))}")
        print(f"Total Agents Executed      : {agents_executed}")
        print(f"Final Workflow Status      : {final_status}")
        print("=" * 60)
        return 0

    except (KeyboardInterrupt, EOFError):
        print("\nExiting ResearchFlow AI cleanly.")
        return 0
    except ConfigError as exc:
        print(f"\nConfiguration error: {exc}", file=sys.stderr)
        return 1
    except (TavilySearchError, AgentExecutionError) as exc:
        print(f"\nExecution error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        secrets = (
            (settings.google_api_key, settings.tavily_api_key)
            if settings is not None
            else ()
        )
        safe_msg = redact_secrets(str(exc), secrets)
        print(
            f"\nAn unexpected error occurred: {safe_msg or exc.__class__.__name__}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(run_cli())
