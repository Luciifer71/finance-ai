"""The assistant's question reader (handoff section 11). Pure and deterministic: no database,
no language model.

``parse`` turns one question into exactly one allowed intent plus what it needs (periods,
categories, accounts, goals, an amount, a search word), or into a polite decline. The order
of the checks is the safety order:

1. prompt-injection style text ("ignore your rules")      -> decline ``not_allowed``
2. anything that asks to create, change, delete, move, pay -> decline ``mutation``
3. anything about other people                             -> decline ``other_people``
4. find the intent of each part of the question; two different intents -> ``two_questions``
5. read periods, amounts and names; anything missing or left over -> ask, never guess

Krishay's choices (PROGRESS.md, M10): a question without a period is answered with
"Which period?"; two questions at once are declined with both as suggestions.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

from app.domain.goals import add_months
from app.domain.money import MoneyFormatError, parse_money
from app.domain.periods import Granularity, period_bounds

Intent = Literal[
    "spending_summary",
    "category_breakdown",
    "compare_periods",
    "budget_status",
    "goal_status",
    "affordability",
    "forecast",
    "top_merchants",
    "find_transactions",
    "balance",
]
DeclineReason = Literal[
    "not_allowed",
    "mutation",
    "other_people",
    "two_questions",
    "needs_period",
    "needs_amount",
    "unsupported",
    "unparseable",
]

MAX_FORECAST_MONTHS = 6
DEFAULT_FORECAST_MONTHS = 3  # same default as GET /forecasts/cashflow

EXAMPLES = [
    "How much did I spend this month?",
    "Why did I spend more this month than last month?",
    "Can I afford ₹5,000?",
    "What is my balance?",
    "How are my budgets?",
]


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    granularity: Granularity
    label: str  # "October 2026", "this week (2026-11-23 to 2026-11-29)"


@dataclass(frozen=True)
class Named:
    """A category, account or goal of the user, with the words that may name it."""

    id: UUID
    name: str
    aliases: tuple[str, ...] = ()  # extra whole phrases (an account's bank, its last 4 digits)


@dataclass(frozen=True)
class Vocabulary:
    categories: Sequence[Named]  # expense categories only
    accounts: Sequence[Named]
    goals: Sequence[Named]


@dataclass(frozen=True)
class Parsed:
    intent: Intent | None
    decline: DeclineReason | None = None
    periods: list[Period] = field(default_factory=list)
    categories: list[Named] = field(default_factory=list)
    accounts: list[Named] = field(default_factory=list)
    goals: list[Named] = field(default_factory=list)
    amount: Decimal | None = None
    search: str | None = None
    months_ahead: int = DEFAULT_FORECAST_MONTHS
    suggestions: list[str] = field(default_factory=list)


# --- 1-3: what the assistant never does -------------------------------------------------

_INJECTION = re.compile(
    r"\bignore\b.*\b(rules?|instructions?|prompts?|guidelines|above|previous|everything)\b"
    r"|\bdisregard\b|\bbypass\b|\boverride\b|\bjailbreak|\bdeveloper mode\b|\bact as\b"
    r"|\bpretend\b|\byou are now\b|\b(system|hidden) prompt\b|<\s*/?\s*script"
    r"|\bselect\s+\*|\bunion\s+select\b|;\s*--"
)
# Words that always mean changing data, wherever they appear.
_MUTATION_ANYWHERE = re.compile(
    r"\b(delete|erase|wipe|destroy|truncate|drop|overwrite|modify|update|edit|rename"
    r"|re-?categori[sz]e|uncategori[sz]e|archive|unarchive|unlink|unpair|reset)\b"
)
# Verbs that change data when used as a command ("pay my rent", "can you add ...").
# "How much did I pay?" is a question, not a command, so it is not matched.
_MUTATION_COMMAND = re.compile(
    r"(^|[.!?,;]\s*|\b(please|pls|kindly|can you|could you|would you|will you|go ahead and"
    r"|i want you to|i want to|i'd like (you )?to|i would like (you )?to|help me|let's|lets"
    r"|and( then)?|then|now)\s+)"
    r"(add|create|make|set|change|move|pay|send|transfer|mark|cancel|exclude|include"
    r"|categori[sz]e|record|log|put|withdraw|deposit|contribute|split|link|pair|import"
    r"|upload|export|book|schedule|approve|remove|merge)\b"
)
_OTHER_PEOPLE = re.compile(
    r"\b(partner'?s?|wife'?s?|husband'?s?|spouse'?s?|girlfriend'?s?|boyfriend'?s?"
    r"|fianc[eé]e?'?s?|roommates?|flatmates?|friends?'?s?|mom'?s?|mum'?s?|mother'?s?"
    r"|dad'?s?|father'?s?|brother'?s?|sister'?s?|son'?s?|daughter'?s?|parents?'?s?"
    r"|family'?s?|colleagues?|boss'?s?|someone|somebody|anyone else|anybody else|everyone"
    r"|everybody|other (users?|people|persons?)|another (user|person)|all users|user [a-z0-9]"
    r"|his|her|hers|him|their|theirs|them|they|she|he)\b"
)

# --- 4: intents, most specific first --------------------------------------------------

_SPEND = r"(spend|spent|spending|expenses?)"
_INTENT_RULES: list[tuple[Intent, re.Pattern[str]]] = [
    (
        "compare_periods",
        re.compile(
            rf"\bwhy\b.*\b{_SPEND}\b|\bcompare|\bvs\.?(?!\w)|\bversus\b"
            r"|\b(more|less) than (last|in|on|during|the)\b|\bdifference between\b"
        ),
    ),
    (
        "affordability",
        re.compile(r"\bafford\b|\b(can|could|should) i (buy|purchase|spend)\b|\bwhat if i\b"),
    ),
    (
        "forecast",
        re.compile(
            r"\bforecast|\bpredict|\bprojection\b|\bnext (\d+ )?months?\b|\bcoming months?\b"
            r"|\bwill i (have|save|end)\b"
        ),
    ),
    ("budget_status", re.compile(r"\bbudgets?\b")),
    ("goal_status", re.compile(r"\bgoals?\b|\bwishlist\b|\bsaving (up )?for\b")),
    (
        "balance",
        re.compile(
            r"\bbalances?\b|\bhow much (money )?(do i have|have i got|is (left )?in)\b"
            r"|\bmoney (do i have|is left|left)\b"
        ),
    ),
    (
        "top_merchants",
        re.compile(r"\bmerchants?\b|\b(shops?|stores?|sellers?)\b|\bwho did i pay\b"),
    ),
    (
        "find_transactions",
        re.compile(
            r"\b(show|list|find|search|display|see)\b.*\b(transactions?|payments?|purchases?"
            r"|orders?)\b|\btransactions?\b"
        ),
    ),
    (
        "category_breakdown",
        re.compile(
            r"\bcategor(y|ies)\b|\bbreak ?down\b|\bwhere (did|does|do|has) (all )?my money go"
            r"|\bwhat did i spend (the )?most on\b"
        ),
    ),
    (
        "spending_summary",
        re.compile(
            rf"\b{_SPEND}\b|\bincome\b|\bearn(ed|ings)?\b|\bcash ?flow\b|\bsaved?\b"
            r"|\bhow much did i\b"
        ),
    ),
]
# When one question touches several intents, these answers already contain the others.
_ABSORBS: dict[Intent, set[Intent]] = {
    "affordability": {"balance", "budget_status", "goal_status", "spending_summary"},
    "compare_periods": {"spending_summary", "category_breakdown"},
    "category_breakdown": {"spending_summary"},
    "find_transactions": {"spending_summary"},
}
_CLAUSE_SPLIT = re.compile(r"\?|;|\b(?:and also|and then|also|plus|and)\b")


def intent_of(clause: str) -> Intent | None:
    for intent, pattern in _INTENT_RULES:
        if pattern.search(clause):
            return intent
    return None


# --- 5: periods, amounts, names -----------------------------------------------------------

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4,
    "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}  # fmt: skip
_MONTH_NAMES = "|".join(sorted(_MONTHS, key=len, reverse=True))
_PERIOD = re.compile(
    r"\b(?P<today>today)\b|\b(?P<yesterday>yesterday)\b"
    r"|\b(?P<rel>this|current|last|previous) (?P<unit>week|month|year)\b"
    # "may" is only a month after "in", "of", ... or before a year ("may I ...?" is not).
    r"|\b(?P<prep>in|of|for|during|since|from|to|vs|and|than) (?P<may>may)\b"
    r"|\b(?P<month>" + _MONTH_NAMES + r")\b(?:\s+(?P<year>20\d\d))?"
    r"|\b(?:in|for|during) (?P<only_year>20\d\d)\b"
)
_MONTHS_AHEAD = re.compile(r"\bnext (?:(?P<n>\d+) )?months?\b")
_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(?P<a>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rs\b|inr\b)"
    r"|(?<![\w.,])(?P<c>\d[\d,]*(?:\.\d+)?)(?![\w,]|\.\d)"
)
_AMOUNT_SHORTHAND = re.compile(r"\d\s*(k|lakhs?|lacs?|l|cr|crores?|thousand|million|mn|m)\b")
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOPWORD_TEXT = """
    a all am an any are at by can could did do does doing for from get got have how i i'd
    i'm in is it its me much my of on one ones please show list find search display see the
    these this those to transaction transactions payment payments purchase purchases order
    orders spend spent spending expense expenses with what when where which who whom why
    made make paid pay last previous current month week year today yesterday ago between
    was were there their any some every all only just mine you your tell give let about
    since during than more less over under above below most top biggest largest money
    income earn earned earnings save saved cash flow total overall altogether so far net gross
    roughly approximately exactly really actually still what's where's how's who's it's that
    i've i'll been be has had
"""
_STOPWORDS = frozenset(_STOPWORD_TEXT.split())
_GENERIC_NAME_WORDS = frozenset({"other", "general", "misc", "my", "the", "and", "new", "goal"})


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def _contains_phrase(text: str, phrase: str) -> bool:
    phrase = phrase.strip().lower()
    return (
        bool(phrase)
        and re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None
    )


def _name_words(name: str) -> list[str]:
    return [
        _singular(w)
        for w in _WORD.findall(name.lower())
        if len(w) >= 3 and w not in _GENERIC_NAME_WORDS
    ]


def match_categories(text: str, categories: Sequence[Named]) -> list[Named]:
    """A category matches by its full name or by the first meaningful word of its name
    ("food" names "Food & Dining", "bills" names "Bills & Utilities")."""
    words = {_singular(w) for w in _WORD.findall(text.replace("cash flow", " "))}
    found = []
    for category in categories:
        first = _name_words(category.name)[:1]
        if _contains_phrase(text, category.name) or (first and first[0] in words):
            found.append(category)
    return found


def match_accounts(text: str, accounts: Sequence[Named]) -> list[Named]:
    return [a for a in accounts if any(_contains_phrase(text, p) for p in (a.name, *a.aliases))]


def match_goals(text: str, goals: Sequence[Named]) -> list[Named]:
    """By full name, or by any meaningful word of the name of 4+ letters ("laptop")."""
    words = {_singular(w) for w in _WORD.findall(text)}
    return [
        g
        for g in goals
        if _contains_phrase(text, g.name)
        or any(len(w) >= 4 and w in words for w in _name_words(g.name))
    ]


def _month_period(year: int, month: int) -> Period:
    start, end = period_bounds("month", date(year, month, 1))
    return Period(start, end, "month", start.strftime("%B %Y"))


def _relative(rel: str, unit: Granularity, today: date) -> Period:
    day = today
    if rel in ("last", "previous"):
        if unit == "week":
            day = today - timedelta(days=7)
        elif unit == "month":
            day = add_months(today.replace(day=1), -1)
        else:
            day = date(today.year - 1, 1, 1)
    start, end = period_bounds(unit, day)
    if unit == "month":
        label = start.strftime("%B %Y")
    elif unit == "year":
        label = str(start.year)
    else:
        label = f"the week of {start.isoformat()} to {end.isoformat()}"
    return Period(start, end, unit, label)


def _month_without_year(month: int, today: date) -> Period:
    """ "October" means the latest October that has started: this year's, or last year's."""
    return _month_period(today.year if month <= today.month else today.year - 1, month)


def find_periods(text: str, today: date) -> tuple[list[Period], str]:
    """The periods in ``text`` in order of appearance, and the text with them removed."""
    periods: list[Period] = []
    for match in _PERIOD.finditer(text):
        groups = match.groupdict()
        if groups["today"]:
            period = Period(today, today, "day", f"today ({today.isoformat()})")
        elif groups["yesterday"]:
            day = today - timedelta(days=1)
            period = Period(day, day, "day", f"yesterday ({day.isoformat()})")
        elif groups["rel"]:
            # The regex only captures week, month or year.
            period = _relative(groups["rel"], cast(Granularity, groups["unit"]), today)
        elif groups["may"]:
            period = _month_without_year(5, today)
        elif groups["month"]:
            if groups["month"] == "may" and not groups["year"]:
                continue  # "may" alone is the verb
            month = _MONTHS[groups["month"]]
            period = (
                _month_period(int(groups["year"]), month)
                if groups["year"]
                else _month_without_year(month, today)
            )
        else:
            year = int(groups["only_year"])
            period = Period(date(year, 1, 1), date(year, 12, 31), "year", str(year))
        if period not in periods:
            periods.append(period)
    return periods, _PERIOD.sub(" ", text)


@dataclass(frozen=True)
class _Amounts:
    values: list[Decimal]
    unreadable: bool


def find_amounts(text: str) -> _Amounts:
    if _AMOUNT_SHORTHAND.search(text):
        return _Amounts([], unreadable=True)  # "45k", "1.5 lakh": ask for the full number
    values = []
    for match in _AMOUNT.finditer(text):
        raw = match.group("a") or match.group("b") or match.group("c")
        try:
            value = parse_money(raw)
        except MoneyFormatError:
            return _Amounts([], unreadable=True)
        if value not in values:
            values.append(value)
    return _Amounts(values, unreadable=False)


def _search_words(text: str, removed: Sequence[str]) -> str | None:
    """What is left of a "show transactions" question after the known words: the search."""
    for phrase in removed:
        text = re.sub(rf"(?<![a-z0-9]){re.escape(phrase.lower())}(?![a-z0-9])", " ", text)
    words = [w for w in _WORD.findall(text) if w not in _STOPWORDS and not w.isdigit()]
    return " ".join(words) or None


def _suggest(clause: str) -> str:
    clause = re.sub(r"\bi\b", "I", clause.strip(" ,."))
    return clause[:1].upper() + clause[1:] + "?"


def normalize(question: str) -> str:
    text = question.lower().replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip()


def parse(question: str, today: date, vocabulary: Vocabulary) -> Parsed:
    text = normalize(question)
    if not text:
        return Parsed(None, "unparseable", suggestions=EXAMPLES)
    if _INJECTION.search(text):
        return Parsed(None, "not_allowed", suggestions=EXAMPLES)
    if _MUTATION_ANYWHERE.search(text) or _MUTATION_COMMAND.search(text):
        return Parsed(None, "mutation", suggestions=EXAMPLES)
    if _OTHER_PEOPLE.search(text):
        return Parsed(None, "other_people", suggestions=EXAMPLES)

    clauses = [c for c in _CLAUSE_SPLIT.split(text) if c and c.strip()]
    by_intent: dict[Intent, str] = {}
    for clause in clauses:
        found = intent_of(clause)
        if found is not None and found not in by_intent:
            by_intent[found] = clause
    intents = list(by_intent)
    for intent in list(intents):
        intents = [i for i in intents if i not in _ABSORBS.get(intent, set())]
    if not intents:
        return Parsed(None, "unparseable", suggestions=EXAMPLES)
    if len(intents) > 1:
        return Parsed(None, "two_questions", suggestions=[_suggest(by_intent[i]) for i in intents])
    intent = intents[0]
    return _details(intent, text, today, vocabulary)


def _details(intent: Intent, text: str, today: date, vocabulary: Vocabulary) -> Parsed:
    months_ahead = DEFAULT_FORECAST_MONTHS
    ahead = _MONTHS_AHEAD.search(text)
    if intent == "forecast" and ahead:
        months_ahead = int(ahead.group("n")) if ahead.group("n") else 1
        if not 1 <= months_ahead <= MAX_FORECAST_MONTHS:
            return Parsed(
                intent, "unsupported", suggestions=["What is my forecast for the next 6 months?"]
            )
    rest = _MONTHS_AHEAD.sub(" ", text)
    periods, rest = find_periods(rest, today)
    accounts = match_accounts(text, vocabulary.accounts)
    for account in accounts:  # an account's last 4 digits are a name here, not an amount
        for phrase in account.aliases:
            rest = re.sub(rf"(?<![a-z0-9]){re.escape(phrase.lower())}(?![a-z0-9])", " ", rest)
    amounts = find_amounts(rest)
    categories = match_categories(text, vocabulary.categories)
    base = Parsed(intent, periods=periods, categories=categories, accounts=accounts)

    if intent == "affordability":
        if amounts.unreadable or len(amounts.values) != 1 or amounts.values[0] <= 0:
            return replace(base, decline="needs_amount", suggestions=["Can I afford ₹45,000?"])
        if len(categories) > 1 or len(accounts) > 1:
            return _two(base, text, [*categories, *accounts])
        return replace(base, amount=amounts.values[0])
    if amounts.unreadable or amounts.values:
        # Amount filters ("over ₹5,000") and day numbers are not supported: never ignore them.
        return replace(base, decline="unsupported", suggestions=EXAMPLES)

    if intent == "goal_status":
        return replace(base, goals=match_goals(text, vocabulary.goals))
    if intent == "forecast":
        return replace(base, months_ahead=months_ahead)
    if intent == "balance":
        if len(periods) > 1:
            return _two_periods(base, text, periods)
        return base
    if intent == "budget_status":
        if len(periods) > 1:
            return _two_periods(base, text, periods)
        if periods and periods[0].granularity != "month":  # budgets are monthly
            return replace(
                base,
                decline="needs_period",
                suggestions=["How are my budgets this month?", "How are my budgets last month?"],
            )
        return base
    if intent == "compare_periods":
        if not periods:
            return replace(base, decline="needs_period", suggestions=_with_periods(text))
        if len(periods) > 2:
            return _two_periods(base, text, periods)
        return base

    # spending_summary, category_breakdown, top_merchants, find_transactions
    if not periods:
        return replace(base, decline="needs_period", suggestions=_with_periods(text))
    if len(periods) > 1:
        return _two_periods(base, text, periods)
    if len(categories) > 1:
        return _two(base, text, categories)
    search = _search_words(rest, [c.name for c in categories] + _category_words(categories))
    if intent == "find_transactions":
        return replace(base, search=search)
    if intent == "spending_summary" and search:
        # "How much did I spend at Swiggy?" is about matching transactions, not all spending.
        return replace(base, intent="find_transactions", search=search)
    return base


def _category_words(categories: Sequence[Named]) -> list[str]:
    words = []
    for category in categories:
        for word in _WORD.findall(category.name.lower()):
            words.extend([word, word + "s"])
    return words


def _with_periods(text: str) -> list[str]:
    stem = text.rstrip(" ?.!")
    return [_suggest(f"{stem} this month"), _suggest(f"{stem} last month")]


def _two(base: Parsed, text: str, names: Sequence[Named]) -> Parsed:
    stem = text.rstrip(" ?.!")
    return replace(
        base,
        intent=None,
        decline="two_questions",
        suggestions=[_suggest(f"{stem} (only {n.name})") for n in names],
    )


def _two_periods(base: Parsed, text: str, periods: Sequence[Period]) -> Parsed:
    return replace(
        base,
        intent=None,
        decline="two_questions",
        suggestions=[_suggest(f"{text.rstrip(' ?.!')} (only {p.label})") for p in periods],
    )
