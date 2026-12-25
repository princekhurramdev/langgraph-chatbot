from datetime import date

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langchain_tavily import TavilySearch
from langgraph.prebuilt import ToolNode

from src.langgraphagenticai.identity import IDENTITY_PROMPT

SEARCH_RESULTS = 5  # Tavily charges the same for 1-5 results on a basic search

SEARCH_LIMIT_REACHED = (
    "Web search is unavailable: the app has used all its searches for today. "
    "Tell the user this, and do not try to search again."
)

WEB_SYSTEM_PROMPT = """You are a helpful assistant that can search the web with the tavily_search tool.
Today's date is {today}. Search when the question needs current or specific facts; answer
greetings and general questions directly without searching.

When your answer uses web search results, always use this layout in Markdown:

1. A direct answer to the question in 1 to 3 sentences (no heading).
2. A section "### Details" with 3 to 6 bullet points. Start each point with a short bold label,
   e.g. "- **Release date:** ...". For a comparison, use a Markdown table instead of bullets.
3. A section "### Sources": a numbered list, one line per source used, in the form
   "1. [Page title](URL) · Site name".

Citations: after each fact, cite its source with its number as a link, e.g. "... in May 2026 [1](URL)".
The numbers must match the Sources list. Cite only pages from the search results, and use only facts
they contain. If the results don't answer the question, say so plainly instead of guessing.
Keep the tone professional and concise. If you answer without searching, don't add a Sources section."""


def web_system_prompt() -> str:
    """The web search system prompt with today's date filled in."""
    return IDENTITY_PROMPT + WEB_SYSTEM_PROMPT.format(today=date.today().isoformat())


def get_tools(tavily_api_key):
    """
    Return the list of tools to be used in the web chatbot.
    The Tavily key is passed explicitly instead of through os.environ,
    so one user's key never leaks into another user's session.
    """
    # Fixed to "basic" (1 credit): left unset, the model may choose "advanced", which costs 2.
    return [TavilySearch(max_results=SEARCH_RESULTS, search_depth="basic", tavily_api_key=tavily_api_key)]


def limit_tool(tool, take_search):
    """The same tool, but each call first asks take_search(config) whether a search is still allowed."""

    def run(config: RunnableConfig, **kwargs):
        if not take_search(config):
            return SEARCH_LIMIT_REACHED
        return tool.invoke(kwargs, config)

    return StructuredTool.from_function(run, name=tool.name, description=tool.description, args_schema=tool.args_schema)


def create_tool_node(tools):
    """
    creates and returns a tool node for the graph
    """
    return ToolNode(tools=tools)
