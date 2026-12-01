import re
import unittest
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows" / "codex-review-status.yml"
DEFAULT_REF = "refs/heads/main"
TOKENS = re.compile(r"'(?:[^']|'')*'|&&|\|\||==|[(),]|[A-Za-z_][A-Za-z0-9_.]*|\S")
GITHUB_PATH = re.compile(r"github(?:\.[A-Za-z_][A-Za-z0-9_]*)+")


def mapping(lines, indent=0):
    """Read one mapping level in this workflow's two-space block layout."""
    fields = {}
    children = None
    key_line = re.compile(" " * indent + r"([A-Za-z_][A-Za-z0-9_-]*):(?: +(.*))?")
    child_prefix = " " * (indent + 2)
    for line in lines:
        line = line.rstrip()
        if not line:
            continue
        if children is not None and line.startswith(child_prefix):
            children.append(line)
            continue
        if line.lstrip().startswith("#"):
            continue
        match = key_line.fullmatch(line)
        if not match:
            raise ValueError(f"Expected a workflow key at indentation {indent}: {line!r}")
        key, value = match.groups()
        if key in fields:
            raise ValueError(f"Duplicate workflow key: {key}")
        children = []
        fields[key] = (value, children)
    return fields


def block(entry, indent):
    value, lines = entry
    if value is not None or not lines:
        raise ValueError(f"Expected a block mapping at indentation {indent}")
    return mapping(lines, indent)


def folded_condition(entry):
    value, lines = entry
    if value != ">-" or not lines or not re.match(r"^ {6}\S", lines[0]):
        raise ValueError("Expected jobs.status.if to be a nonempty >- folded block")
    return " ".join(line.strip() for line in lines)


def truthy(value):
    return isinstance(value, dict) or bool(value)


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    raise ValueError(f"Expected a string or null in the workflow expression, got {value!r}")


class Expression:
    """Evaluate the expression subset used by the status job, in precedence order."""

    def __init__(self, source, context):
        self.tokens = iter(TOKENS.findall(source))
        self.token = next(self.tokens, None)
        self.context = context

    def take(self):
        token = self.token
        self.token = next(self.tokens, None)
        return token

    def expect(self, token):
        if self.token != token:
            raise ValueError(f"Expected {token!r}, found {self.token!r}")
        self.take()

    def evaluate(self):
        value = self.parse_or()
        if self.token is not None:
            raise ValueError(f"Unexpected workflow expression token: {self.token!r}")
        return truthy(value)

    def parse_or(self):
        left = self.parse_and()
        while self.token == "||":
            self.take()
            # Parse both operands so unsupported syntax in either branch fails the test.
            right = self.parse_and()
            left = left if truthy(left) else right
        return left

    def parse_and(self):
        left = self.parse_equality()
        while self.token == "&&":
            self.take()
            right = self.parse_equality()
            left = right if truthy(left) else left
        return left

    def parse_equality(self):
        left = self.parse_value()
        while self.token == "==":
            self.take()
            right = self.parse_value()
            if isinstance(left, str) and isinstance(right, str):
                left = left.casefold() == right.casefold()
            else:
                left = left is right
        return left

    def parse_value(self):
        token = self.take()
        if token == "(":
            value = self.parse_or()
            self.expect(")")
            return value
        if token in ("contains", "format"):
            self.expect("(")
            first = self.parse_or()
            self.expect(",")
            second = self.parse_or()
            self.expect(")")
            if token == "contains":
                return as_text(second).casefold() in as_text(first).casefold()
            if first != "refs/heads/{0}":
                raise ValueError(f"Unsupported workflow format string: {first!r}")
            return first.format(as_text(second))
        if token and len(token) >= 2 and token.startswith("'"):
            return token[1:-1].replace("''", "'")
        if token and GITHUB_PATH.fullmatch(token):
            value = self.context
            for key in token.split("."):
                value = value.get(key) if isinstance(value, dict) else None
            return value
        raise ValueError(f"Unsupported workflow expression token: {token!r}")


def actions_context(event_name, ref=DEFAULT_REF, **event):
    return {"github": {"event_name": event_name, "ref": ref,
                       "event": {"repository": {"default_branch": "main"}, **event}}}


def comment_context(body, action="created", login="reviewer", *, is_pr=True, ref=DEFAULT_REF):
    issue = {"number": 125}
    if is_pr:
        issue["pull_request"] = {}
    comment = {"body": body, "user": {"login": login}}
    return actions_context("issue_comment", ref, action=action, issue=issue, comment=comment)


class CodexReviewWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = mapping(WORKFLOW.read_text(encoding="utf-8").splitlines())
        jobs = block(cls.workflow["jobs"], 2)
        cls.status = block(jobs["status"], 4)

    def runs_status(self, context):
        return Expression(folded_condition(self.status["if"]), context).evaluate()

    def test_triggers(self):
        events = block(self.workflow["on"], 2)
        self.assertEqual(set(events), {"issue_comment", "workflow_dispatch"})
        comment = block(events["issue_comment"], 4)
        self.assertEqual(set(comment), {"types"})
        types, children = comment["types"]
        self.assertEqual(children, [])
        self.assertIsInstance(types, str)
        self.assertRegex(types, r"^\[ *[a-z]+(?: *, *[a-z]+)* *\]$")
        self.assertCountEqual([item.strip() for item in types[1:-1].split(",")], ["created", "edited"])
        dispatch = block(events["workflow_dispatch"], 4)
        self.assertIn("pr", block(dispatch["inputs"], 6))

    def test_concurrency_is_scoped_to_status_job_and_pr(self):
        self.assertNotIn("concurrency", self.workflow)
        concurrency = block(self.status["concurrency"], 6)
        self.assertEqual(set(concurrency), {"group", "cancel-in-progress"})
        group, children = concurrency["group"]
        self.assertEqual(children, [])
        self.assertIsInstance(group, str)
        self.assertRegex(
            group, r"^[^${}]*\$\{\{ *github\.event\.issue\.number *\|\| *inputs\.pr *\}\}[^${}]*$"
        )
        self.assertEqual(concurrency["cancel-in-progress"], ("true", []))

    def test_pr_comments(self):
        cases = (
            ("mention", comment_context("@codex review"), True),
            ("uppercase mention", comment_context("please review @CODEX"), True),
            ("bot created", comment_context("review started", login="chatgpt-codex-connector[bot]"), True),
            ("bot edited", comment_context("review finished", "edited", "chatgpt-codex-connector[bot]"), True),
            ("connector login", comment_context("review finished", login="chatgpt-codex-connector"), True),
            ("uppercase bot login", comment_context("review started", login="CHATGPT-CODEX-CONNECTOR[BOT]"), True),
            ("plain comment", comment_context("looks good"), False),
            ("non-default ref", comment_context("@codex review", ref="refs/heads/feature"), False),
        )
        for case, context, expected in cases:
            with self.subTest(case=case):
                self.assertEqual(self.runs_status(context), expected)

    def test_issue_comment_is_skipped_even_with_mention(self):
        self.assertFalse(self.runs_status(comment_context("@codex review", is_pr=False)))

    def test_dispatch_requires_default_ref(self):
        for ref, expected in ((DEFAULT_REF, True), ("refs/heads/feature", False)):
            with self.subTest(ref=ref):
                inputs = {"pr": "125"}
                context = actions_context("workflow_dispatch", ref, inputs=inputs)
                context["inputs"] = inputs
                self.assertEqual(self.runs_status(context), expected)


if __name__ == "__main__":
    unittest.main()
