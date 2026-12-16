"""Relevance classification: rule-based scoring, plus an optional LLM for borderline cases.

The LLM is any OpenAI-compatible chat endpoint (vLLM, Ollama, llama.cpp server,
or a hosted API), so it can run on babylon. Judgements are cached on disk, keyed
by the event text, so each event is only sent once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path

from .http import post_json
from .model import Event

log = logging.getLogger(__name__)


def _rx(*patterns: str, case: bool = False) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(patterns) + r")\b", 0 if case else re.I)


AI_CASED = _rx(r"AI", r"ML", r"LLMs?", r"NLP", r"GenAI", case=True)
AI = _rx(
    r"artificial intelligence", r"machine learning", r"deep learning", r"federated learning", r"neural (?:network|net)s?",
    r"large language models?", r"language models?", r"generative", r"foundation models?",
    r"diffusion models?", r"denoising diffusion", r"transformers?", r"reinforcement learning", r"computer vision",
    r"natural language processing", r"vision[- ]language", r"chat ?gpt", r"copilot", r"chatbots?",
    r"agentic", r"prompt(?:ing| engineering)", r"algorithmic", r"augmented intelligence", r"data science", r"data mining", r"robot(?:s|ics)?",
    r"physics[- ]informed", r"neuro[- ]symbolic", r"vibe coding", r"predictive model(?:s|ing)?",
)
COMPUTING_CASED = _rx(r"IT", r"MIS", case=True)  # "IT complexity"; ignored for ALL-CAPS titles
COMPUTING = _rx(
    r"computer science", r"computing", r"computational", r"computers?", r"cyber\w*",
    r"information technolog\w*", r"information systems?",
    r"information security", r"cryptograph(?:y|ic)", r"algorithms?", r"software", r"(?<!RNA )(?<!DNA )(?<!cell )(?<!genetic )(?<!gene )programming",
    r"coding", r"hackathon", r"ICPC", r"quantum comput\w*", r"high[- ]performance computing", r"HPC",
    r"supercomput\w*", r"data cent(?:er|re)s?", r"distributed (?:systems?|algorithms?)",
    r"cloud", r"databases?", r"informatics", r"visuali[sz]ation", r"blockchain", r"compilers?",
    r"formal verification", r"operating systems?", r"GPUs?", r"digital twins?", r"analytics",
    r"big data", r"internet of things", r"IoT", r"human[- ]computer interaction", r"HCI",
    r"embedded systems?", r"signal processing", r"anonymity network", r"python",
    r"accelerators?", r"hardware design", r"computer architecture", r"photonic computing",
)

TOPICS = {
    "AI & ML": _rx(
        r"AI", r"artificial intelligence", r"machine learning", r"deep learning", r"federated learning", r"neural",
        r"LLMs?", r"language models?", r"generative", r"foundation models?", r"diffusion",
        r"reinforcement learning", r"agentic", r"agents?", r"copilot", r"chat ?gpt",
        r"physics[- ]informed", r"neuro[- ]symbolic", r"meta[- ]learn\w*", r"inductive bias",
        r"federated learning", r"explainab\w*",
    ),
    "Data Science": _rx(r"data science", r"data mining", r"analytics", r"big data", r"cluster\w*",
                        r"anomaly", r"statistic\w*", r"visuali[sz]ation", r"data[- ]driven", r"datasets?"),
    "Vision & Robotics": _rx(r"computer vision", r"vision", r"visual", r"image\w*", r"3D", r"robot\w*",
                             r"motion", r"video"),
    "NLP": _rx(r"NLP", r"natural language", r"language models?", r"text", r"LLMs?", r"tutoring"),
    "Security & Privacy": _rx(r"cyber\w*", r"security", r"cryptograph\w*", r"privacy", r"trust",
                              r"fingerprint\w*", r"anonymity", r"integrity", r"guardrails?"),
    "Systems & HPC": _rx(r"HPC", r"high[- ]performance", r"distributed", r"cloud", r"GPUs?",
                         r"data cent(?:er|re)s?", r"operating systems?", r"compilers?", r"server",
                         r"networks?", r"quantum"),
    "Theory": _rx(r"algorithms?", r"lower bound", r"complexity", r"formal verification", r"graphs?",
                  r"numerical methods?", r"automated reasoning"),
    "Health & Bio": _rx(r"health\w*", r"clinical", r"biomedic\w*", r"medical", r"EHR", r"genomic\w*",
                        r"patholog\w*", r"antigen", r"bio\w*", r"cancer"),
    "Education": _rx(r"tutoring", r"education\w*", r"teaching", r"course", r"students?", r"training"),
}

KINDS = [
    ("defense", _rx(r"defen[cs]e", r"dissertation", r"thesis", r"proposal")),
    ("seminar", _rx(r"seminar", r"colloquium", r"lecture", r"talk", r"distinguished", r"speaker")),
    ("workshop", _rx(r"workshop", r"training", r"bootcamp", r"tutorial", r"webinar", r"hands[- ]on",
                     r"basics", r"office hours")),
    ("competition", _rx(r"hackathon", r"competition", r"contest", r"ICPC", r"challenge")),
    ("showcase", _rx(r"showcase", r"poster", r"symposium", r"conference", r"summit", r"expo")),
    ("career", _rx(r"career", r"recruit\w*", r"networking", r"job fair", r"internships?")),
    ("info session", _rx(r"information session", r"info session", r"orientation")),
]


def detect_kind(title: str) -> str:
    for kind, rx in KINDS:
        if rx.search(title):
            return kind
    return "event"


def detect_topics(text: str) -> list[str]:
    return [name for name, rx in TOPICS.items() if rx.search(text)]


def rule_score(ev: Event, cfg: dict) -> tuple[float, str]:
    title, desc = ev.title, ev.description
    for p in cfg.get("exclude_title_patterns", []):
        if re.search(p, title, re.I):
            return 0.0, f"excluded title pattern: {p}"
    if "manual" in ev.tags:
        return 1.0, "manually added"
    candidates = [(0.0, "no computing/AI signal")]
    if ev.unit in cfg.get("trusted_units", []):
        candidates.append((0.8, f"posted by {ev.unit}"))
    if any(re.search(p, ev.unit) for p in cfg.get("review_unit_patterns", [])) or any(
        re.search(p, title) for p in cfg.get("review_title_patterns", [])
    ):
        # Units that sometimes host computing events: let the LLM look even without keywords.
        candidates.append((cfg.get("llm_lower_bound", 0.25), f"{ev.unit} event, needs review"))
    cased_ok = not title.isupper()  # in "WHAT IS IT" every word looks like an acronym
    if AI.search(title) or (cased_ok and AI_CASED.search(title)):
        candidates.append((0.95, "AI term in title"))
    if COMPUTING.search(title) or (cased_ok and COMPUTING_CASED.search(title)):
        candidates.append((0.8, "computing term in title"))
    ai_desc = AI.search(desc) or AI_CASED.search(desc)
    comp_desc = COMPUTING.search(desc)
    if ai_desc and comp_desc:
        candidates.append((0.6, "AI and computing terms in description"))
    elif ai_desc:
        candidates.append((0.45, "AI term in description"))
    elif comp_desc:
        candidates.append((0.3, "computing term in description"))
    return max(candidates, key=lambda c: c[0])


class LLMClassifier:
    PROMPT = (
        "You curate a listing of events at the University of Houston that are related to computing, "
        "computer science, software, data science or artificial intelligence. Include research "
        "seminars, thesis defenses, workshops, trainings, hackathons and student events whose main "
        "subject is one of those areas. Exclude events where computing or AI is only incidental.\n\n"
        "Reply with JSON only: {\"relevant\": true|false, \"topics\": [..], \"reason\": \"<12 words\"}. "
        "Choose topics from: " + ", ".join(TOPICS) + ".\n\n"
        "Title: {title}\nPosted by: {unit}\nDescription: {description}"
    )

    def __init__(self, cfg: dict, cache_path: Path):
        self.base_url = os.environ.get("LLM_BASE_URL", cfg.get("base_url", "")).rstrip("/")
        self.model = os.environ.get("LLM_MODEL", cfg.get("model", ""))
        self.api_key = os.environ.get(cfg.get("api_key_env", "LLM_API_KEY"), "")
        self.timeout = int(cfg.get("timeout", 120))
        # Extra request fields, e.g. chat_template_kwargs = {enable_thinking = false} for Qwen3 on vLLM.
        self.extra = dict(cfg.get("extra_body", {}))
        self.cache_path = cache_path
        self.cache: dict = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        self.calls = self.errors = 0
        # A server that hangs would otherwise cost `timeout` seconds per event, for hundreds of events.
        self.max_failures = int(cfg.get("max_consecutive_failures", 3))
        self.failures_in_a_row = 0
        self.down = False

    def judge(self, ev: Event) -> dict | None:
        prompt = (
            self.PROMPT.replace("{title}", ev.title)
            .replace("{unit}", ev.unit)
            .replace("{description}", ev.description[:1500] or "(none)")
        )
        key = hashlib.sha1(f"{self.model}|{prompt}".encode()).hexdigest()
        if key in self.cache:
            return self.cache[key]
        if self.down:
            return None
        try:
            verdict = self._chat(prompt)
            verdict = {
                "relevant": bool(verdict.get("relevant")),
                "topics": [t for t in verdict.get("topics", []) if t in TOPICS],
                "reason": str(verdict.get("reason", ""))[:120],
            }
        except Exception as e:  # network, bad JSON, ...: fall back to rules
            self.errors += 1
            log.warning("LLM judgement failed for %r: %s", ev.title, e)
            return None
        self.cache[key] = verdict
        return verdict

    SPEAKER_PROMPT = (
        "Extract the speaker of this university event. Reply with JSON only: "
        "{\"speaker\": \"<full name without titles like Dr./Prof., or null>\", "
        "\"affiliation\": \"<institution only, or null>\"}. "
        "For a thesis or dissertation defense the speaker is the student. For a panel, list the names "
        "separated by commas. Use null if no person is named; never guess.\n\n"
        "Title: {title}\nPosted by: {unit}\nDescription: {description}"
    )

    def _chat(self, prompt: str) -> dict:
        """The reply's JSON object. Only server failures count toward giving up; a reply
        without JSON is the model's fault, and raises without tripping the breaker."""
        return json.loads(re.search(r"\{.*\}", self._text(prompt), re.S).group(0))

    def _text(self, prompt: str) -> str:
        try:
            out = self._post(prompt)
        except Exception:
            self.failures_in_a_row += 1
            if self.failures_in_a_row >= self.max_failures and not self.down:
                self.down = True
                log.error("LLM failed %d times in a row; not calling it again this run", self.failures_in_a_row)
            raise
        self.failures_in_a_row = 0
        return out

    def _post(self, prompt: str) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        self.calls += 1
        resp = post_json(
            f"{self.base_url}/chat/completions",
            {"model": self.model, "temperature": 0,
             "messages": [{"role": "user", "content": prompt}], **self.extra},
            headers=headers,
            timeout=self.timeout,
        )
        text = resp["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # servers without a reasoning parser

    def extract_speaker(self, ev: Event) -> dict | None:
        """{"speaker", "affiliation"} as the model read them; callers must verify against the text."""
        prompt = (
            self.SPEAKER_PROMPT.replace("{title}", ev.title)
            .replace("{unit}", ev.unit)
            .replace("{description}", ev.description[:1500] or "(none)")
        )
        key = "speaker:" + hashlib.sha1(f"{self.model}|{prompt}".encode()).hexdigest()
        if key in self.cache:
            return self.cache[key]
        if self.down:
            return None
        try:
            ans = self._chat(prompt)
            ans = {"speaker": ans.get("speaker") or "", "affiliation": ans.get("affiliation") or ""}
        except Exception as e:
            self.errors += 1
            log.warning("LLM speaker extraction failed for %r: %s", ev.title, e)
            return None
        self.cache[key] = ans
        return ans

    SUMMARY_PROMPT = (
        "Summarize what this university event is about in one plain sentence of at most 25 words, "
        "for someone deciding whether to attend. Start with the subject itself, not with \"This talk\", "
        "\"This event\" or similar. Use only what the text says. Do not mention any person's name. "
        "No hype. Reply with JSON only: {\"summary\": \"...\"}.\n\n"
        "Title: {title}\nDescription: {description}"
    )

    def summarize(self, ev: Event, text: str) -> str | None:
        prompt = self.SUMMARY_PROMPT.replace("{title}", ev.title).replace("{description}", text[:3000])
        key = "summary:" + hashlib.sha1(f"{self.model}|{prompt}".encode()).hexdigest()
        if key in self.cache:
            return self.cache[key]
        if self.down:
            return None
        try:
            text = self._text(prompt)
            m = re.search(r"\{.*\}", text, re.S)
            out = json.loads(m.group(0)).get("summary") if m else text  # plain sentence instead of JSON: fine
            out = " ".join(str(out or "").split())
        except Exception as e:
            self.errors += 1
            log.warning("LLM summary failed for %r: %s", ev.title, e)
            return None
        out = out if 20 <= len(out) <= 240 else ""
        self.cache[key] = out
        return out

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, indent=1, sort_keys=True))


def classify(events: list[Event], cfg: dict, llm: LLMClassifier | None = None) -> list[Event]:
    """Score every event; returns those at or above the include threshold."""
    threshold = cfg.get("include_threshold", 0.5)
    low = cfg.get("llm_lower_bound", 0.25)
    mode = cfg.get("llm", {}).get("mode", "borderline")
    kept = []
    for ev in events:
        score, reason = rule_score(ev, cfg)
        if ev.kind == "event":
            ev.kind = detect_kind(ev.title)
        if ev.kind == "event" and re.search(r"training|workshop", ev.unit, re.I):
            ev.kind = "workshop"
        ev.topics = detect_topics(f"{ev.title} {ev.description[:400]}")
        use_llm = llm and score > 0 and (
            (mode == "borderline" and low <= score < threshold) or (mode == "all" and score >= low)
        )
        if use_llm and "manual" not in ev.tags:
            verdict = llm.judge(ev)
            if verdict is not None:
                score = max(score, 0.7) if verdict["relevant"] else min(score, 0.2)
                reason = f"LLM: {verdict['reason']}"
                if verdict["topics"]:
                    ev.topics = verdict["topics"]
        ev.relevance, ev.reason = round(score, 2), reason
        if score >= threshold:
            kept.append(ev)
    return kept
