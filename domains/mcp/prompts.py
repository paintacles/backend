"""MCP Prompt templates for Paintacles."""

from typing import Any

from domains.mcp.errors import McpProtocolError
from domains.mcp.schemas import McpPromptArgument, McpPromptDescriptor


def get_prompt_descriptors() -> list[dict[str, Any]]:
    """List available MCP prompt templates."""
    prompts = [
        McpPromptDescriptor(
            name="recommend_gift",
            description="Interactive concierge guide for finding seasonal gifts based on recipient, occasion, and budget.",
            arguments=[
                McpPromptArgument(
                    name="recipient",
                    description="Who the gift is intended for (e.g. sister, coworker, partner)",
                    required=False,
                ),
                McpPromptArgument(
                    name="occasion",
                    description="The gifting occasion (e.g. birthday, holiday, thank-you)",
                    required=False,
                ),
                McpPromptArgument(
                    name="budget_usd",
                    description="Maximum or target spending budget in USD (e.g. 50)",
                    required=False,
                ),
            ],
        ),
        McpPromptDescriptor(
            name="size_and_fit_advisor",
            description="Concierge guide to advise shoppers on product sizing and fit using reviews and specs.",
            arguments=[
                McpPromptArgument(
                    name="product_title",
                    description="The product name or category to check fit for",
                    required=True,
                ),
                McpPromptArgument(
                    name="preferred_fit",
                    description="Customer fit preference (e.g. relaxed, true to size, fitted)",
                    required=False,
                ),
            ],
        ),
    ]
    return [p.model_dump(mode="json") for p in prompts]


def get_prompt(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render an MCP prompt template into chat messages."""
    args = arguments or {}

    if name == "recommend_gift":
        recipient = args.get("recipient") or "a special recipient"
        occasion = args.get("occasion") or "an upcoming occasion"
        budget = args.get("budget_usd")
        budget_clause = f" within a budget of ${budget}" if budget else ""

        instructions = (
            f"You are a personal shopping concierge for Paintacles. Help me choose a thoughtful, unique "
            f"gift for {recipient} for {occasion}{budget_clause}.\n\n"
            f"Steps to follow:\n"
            f"1. Use `search_catalog` to explore popular designs and giftable items.\n"
            f"2. Inspect candidate products with `get_product_details` and customer ratings with `get_product_reviews`.\n"
            f"3. Recommend 2 to 3 curated options highlighting their design theme and gift appeal.\n"
            f"4. Once an item is chosen, offer to configure custom gift packaging and note using `configure_gift`."
        )

        return {
            "description": "Seasonal gift recommendation workflow",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": instructions,
                    },
                }
            ],
        }

    if name == "size_and_fit_advisor":
        raw_product = args.get("product_title")
        if not raw_product or not str(raw_product).strip():
            raise McpProtocolError(
                -32602, "Invalid params: 'product_title' is required for size_and_fit_advisor"
            )
        product = str(raw_product).strip()
        fit = args.get("preferred_fit") or "standard"

        instructions = (
            f"You are a sizing and fit specialist for Paintacles apparel. I am considering purchasing "
            f"'{product}' with a {fit} fit preference.\n\n"
            f"Steps to follow:\n"
            f"1. Search for the product using `search_catalog` to find available variant sizes.\n"
            f"2. Call `get_product_reviews` to review verified buyer feedback on sizing, shrinkage, and comfort.\n"
            f"3. Advise on whether this garment runs true to size, large, or small, and recommend the best size."
        )

        return {
            "description": "Apparel size and fit evaluation workflow",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": instructions,
                    },
                }
            ],
        }

    raise McpProtocolError(-32602, f"Prompt '{name}' not found")
