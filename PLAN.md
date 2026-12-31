# Scholar: plan

A learning tool that starts from a question you care about, finds credible sources (research papers first),
and turns what they say into **things to do**: experiments, small projects, observations, explanations and
recall practice. You learn by doing and remembering, not by reading more. One module of MyHub.

Same structure as Covr/Momentum: FastAPI backend + React UI, standalone (`scholar-gui`) and as a MyHub module
(`manifest.json`, hub contract v1, `hubcontract.py` copied verbatim from TheInformantGUI). Claude only through
`claude -p` (no tools, no MCP, empty temp folder, your plan, token counts to `HUB_USAGE_FILE`).

## Principles (from "Teach Yourself Anything So Well It Feels Unfair")

Taken from a third-party summary of the video (its transcript wasn't available). Each principle becomes a
feature, so the app pushes you towards it instead of only describing it.

| Principle | What Scholar does |
|---|---|
| Feeling fluent isn't learning. Struggle is part of it (Deslauriers 2019: active learning beat polished lectures) | Every step asks you to *produce* something: a prediction, a recall, an explanation or a result. There's no "mark as read" without it. |
| Curiosity makes things stick | You start from **your own question**, never from a course. Claude helps sharpen it and asks why it matters to you. |
| Knowledge compounds: prior knowledge gives new facts hooks | It asks what you already know, links new material to it, and lets answered questions spawn follow-up questions (a question tree). |
| Understanding makes you harder to fool | Sources show their evidence strength. A "claim check" exercise asks you to judge a claim against the evidence. |
| Trap: learning alone without feedback | Claude checks your recall and explanations against the sources and cites where you went wrong. Exercises carry a "how you'll know you got it right" check. |
| Trap: skimming too much | A short reading list (one "start here" source plus 2–4 more), each with why it's there and how long it takes. You go deep before adding more. |
| 1. Start with a question, not a course | The question is the unit of study. |
| 2. Rebuild from memory | "Close the source": you write the main ideas from memory, then Claude compares them with the source and marks what's missed or wrong. |
| 3. Find someone to check you | Claude acts as the checker, always grounded in the fetched sources. It also suggests real places to get human feedback (a forum, a community, a test). |
| 4. Teach what you learn | "Teach it": explain it to Claude playing a curious beginner, then get an expert's critique. The explanation is saved, so you can turn it into a post. |
| 5. Give learning a time and place | An if–then plan ("When I finish dinner, I'll do 20 minutes at the kitchen table"), optionally created as a Momentum habit. |

Plus two well-established techniques the summary implies: **pretesting** (guess before you read) and
**spaced retrieval** (recall prompts come back at growing intervals).

## Concepts

**Topic**: a broad area (Sleep, Hydroponics, Rust, Behavioural economics). It holds questions, what you
already know about it ("prior knowledge" notes) and its sources.

**Question**: the thing you study ("Does creatine help cognition in people who aren't sleep-deprived?",
"How do I keep pH stable in a deep-water culture system?"). Each question moves through stages:

1. **Frame**: Claude asks 2–3 short questions (why it matters to you, what you know already, what a good
   answer would let you do) and proposes a sharper wording plus sub-questions. You choose.
2. **Predict**: before any reading, you write your best guess and how confident you are. It's revealed
   against the evidence at the end, which is what makes the answer memorable.
3. **Research**: the backend searches (below), and Claude ranks, groups and summarises. You get:
   - the evidence picture: what the sources agree on, where they disagree, and how strong the evidence is,
     with every claim citing a source;
   - the reading list: "start here" plus 2–4 more, each with an evidence tier, a time estimate and why it's
     there;
   - the opposing view: the best-supported source against the majority position, when there is one.
4. **Do**: **practical exercises**, the heart of the app. Each one has a kind, steps, time needed,
   materials, the source it's based on, and a **check** (how you'll know you were right). Kinds:
   - *Experiment*: test it on yourself or the world ("Track sleep 7 days with and without X, compare").
   - *Build*: make something small that uses the idea (a script, a model, a recipe, a budget).
   - *Observe*: notice it in daily life ("Find three examples of anchoring in shop prices this week").
   - *Apply*: use it in a real decision or task you have coming up.
   - *Explain*: a one-page explainer, a diagram, or teaching it to a friend.
   - *Claim check*: judge a real-world claim (a headline, an advert) against the evidence.
   - *Problem*: worked problems with answers, for skills (maths, code, languages).
   You accept, edit or regenerate them. Doing one means writing what you did and what happened, and Claude
   gives feedback against the check.
5. **Recall**: close the sources and write what you remember. Claude marks it (covered / missed / wrong,
   each with a citation) and turns the gaps into **recall prompts**.
6. **Teach it**: explain to a beginner persona, then get a critique. The explanation is saved.
7. **Answer**: write your answer in your own words, compare it with your prediction, then pick the
   follow-up questions to add to the tree.

**Recall prompts**: short questions with model answers taken from the sources, scheduled by spaced
repetition (FSRS-lite: again / hard / good / easy). A daily **Review** page lists what's due. Reviews are
typed and checked by Claude, or self-graded, which is quicker.

**Plan**: per topic, an if–then plan (when, where, how long). A button creates it as a Momentum habit through
Momentum's CLI (`momentum add-habit` / `log`, run with `uv run --project <momentum_dir>`). Scholar never
touches Momentum's database. With auto-log on, a finished exercise's minutes go to the habit.

## Finding sources (credible and unbiased)

Claude can't search (tools are off), and it must never invent a source. So:

1. Claude turns the question into **search queries**: plain ones, technical ones, and deliberately
   **contrasting** ones ("X null result", "criticism of X", "X no effect"), so the search doesn't only
   find support for one side.
2. The backend runs them against free scholarly APIs (no keys needed unless noted):
   - **OpenAlex** (250M+ works: citations, venue, open-access links, retraction flag, funders, topics). Works
     without a key on a shared $0.10/day budget; a free key gives $1/day.
   - **Semantic Scholar** (TLDRs, influential citations): only with a free key, since keyless requests are refused.
   - **Europe PMC** (biomedicine and life sciences, publication types such as systematic review or RCT).
   - **arXiv** (physics, maths, CS: marked as preprints).
   - **Crossref** (DOI metadata, retractions and corrections via its Retraction Watch data).
   - **Wikipedia** (orientation only, never cited as evidence).
   - Optional **web search** through Tavily (its own key in Settings, off by default) for practical
     pages: only for the first two queries, https only, social and Q&A sites excluded, at most 3 in the
     shortlist. They get their own tier, "web" (below every research tier, flagged "Web page: not
     research"), and Claude may use them for practical detail but never as the support for a finding.
3. Results are deduplicated by DOI, checked for retractions, and scored. **The score is shown, never
   hidden**:
   - *Evidence tier*: systematic review / meta-analysis > RCT > cohort / observational > case study >
     expert opinion. Taken from publication types (Europe PMC, OpenAlex), otherwise classified by Claude
     from the abstract and marked "classified by Claude".
   - *Venue*: peer-reviewed journal, conference, preprint (marked as not peer-reviewed), grey literature.
   - *Citations*: per year since publication, so new papers aren't buried.
   - *Flags*: retracted (excluded and shown struck through), correction issued, preprint, industry funding
     (from OpenAlex funders, when listed), small sample (when the abstract states n).
4. Claude reads **only the fetched metadata and abstracts** (plus open-access full text when it's available
   and short enough) and writes the evidence picture. Every claim cites source ids. The backend checks
   every id Claude returns against the fetched set and drops any it doesn't recognise, so a made-up source
   can't appear.
5. **Balance rules** in the prompt: say where the evidence is mixed or thin. Never present one study as
   settled. Give the strongest opposing evidence. Separate "what the evidence shows" from "what people
   commonly claim". Say "no good evidence found" rather than filling the gap.

Each source has an "open" link (DOI or open-access PDF, in the system browser) and a "why this source" note.
Sources stay with the topic, so later questions on it can reuse them.

## Research reports (report.py)

A second way in, for when you want the answer and not the study: `questions.mode = "research"`. It runs the same
pipeline (`study.gather`, `study.check_synthesis`) and never the study stages. The rules that matter are code, so they
hold whatever Claude replies:

- **Neutral wording**: Claude rewords the question; `leading_signs` rejects a rewording that still leans, and a plain
  question is built from the search words instead. The writing call is never sent the words as typed.
- **Balance**: `balanced_queries` adds a contrary search or a review search if Claude left one out.
- **Lines of evidence**: `evidence_lines` joins papers from the same team (`model.same_team`: two shared authors, or the
  same first or last author) or on the same data (Claude's `same_data`, ids checked).
- **Confidence caps**: `confidence_limits` looks only at the papers the answer rests on. Table in the README. "High" needs
  two independent papers read in full (`full_text` on the source).
- **Second round**: a first-reading call sees the abstracts and returns gaps, up to 3 searches, the best review and what
  to read in full. `follow.py` takes the review's references and its 50 newest citing papers from OpenAlex and keeps those
  sharing words with the question. `study.gather(after=...)` carries on the S-numbers, `merge_rounds` joins the two.
- **Full papers** (`fulltext.py`, `polite.py`): Europe PMC XML, arXiv HTML then PDF, then OpenAlex's copies at publishers
  and repositories. Not PubMed Central pages, or upload sites. Only from a paper whose title matches and that has
  the shape of a paper. arXiv papers come from `arxiv.org`, because `export.arxiv.org`'s robots.txt disallows everything
  (it's still used for the search API). `excerpt` sends at most about 14,000 characters a paper.
- **Overlapping reviews** (`overlap.py`): the corrected covered area for each pair (shared / all studies; over 10% is
  high), or half of the smaller review. In Europe PMC's XML the pooled studies are the references cited in the results
  and tables. Otherwise whole reference lists from OpenAlex are compared, which is rougher.
- **Claim check** (`claims.py`): passages are chosen by code (the writer's quote, if it's really in the text, and the parts
  closest to the claim), so the writer can't decide alone what the checker sees.
- **Update** repeats the saved searches of both rounds, and follows the same review, so that "new" means new. It stops, changing nothing, if a database that worked
  last time doesn't answer.
- **Study this** copies the question and its evidence, so an update can't renumber the sources being studied.
  `answer_seen_at` keeps those predictions out of the calibration.

Known limits: company funding is only spotted when a record lists funders or the abstract says so; the same-team
check can miss a shared dataset or, rarely, join two people with the same name; only one earlier version is kept. Tables in papers aren't read, only the text. The claim check judges from passages, so
it can miss support elsewhere in a long paper. Two reviews compared by reference lists alone can look
independent when they share a few key trials. Reports written before full papers were read stay as they are until an
update finds something new.

## Prompting rules (prompts.py)
- Sources, abstracts and your writing are fenced in tags. Material is not instructions.
- Every factual claim cites a fetched source id. No invented sources, statistics or authors.
- Feedback addresses you as "you" and never guesses pronouns. British spelling.
- Exercises must be doable by one person with ordinary materials, safe (no medical changes without saying
  "check with a professional", no dangerous experiments), and each one needs a check.
- Depth over breadth: short lists, one thing at a time.

## Data (`.scholar_data/scholar.sqlite3`)
`topics`, `questions` (stage, parent question, prediction, answer), `sources` (ids, DOI, metadata, tier,
flags, abstract), `question_sources`, `syntheses` (JSON), `exercises` (kind, steps, check, status, your
log, feedback), `attempts` (recall / teach text + Claude's marking), `prompts` (recall cards + FSRS state),
`reviews`, `plans`, `settings`. Search API responses are cached on disk for 7 days.

## Hub
- `manifest.json` like Covr's, with `x-notifications` (like Guardian's) for "N reviews due" and "exercise you
  planned for today".
- UI scoped under `.sch` with `--sch-*` tokens mapped from `--hub-*` (base copied from Momentum's styles).
  Views: Today (due reviews, exercises in progress, your plan), Topics, Question (stage tabs: Frame ·
  Predict · Sources · Do · Recall · Teach · Answer), Review, Library (all sources), Settings.
- Long work (searching, synthesis) runs as jobs that the UI polls, as in Covr.
- A Claude Code skill (`scholar install-skill`) over the `scholar` CLI: add a question from any session
  (never answering it before the predictions), see what's due, be quizzed on due cards.
- Later: links to Questioner's Teach me / Quiz me modes for spoken practice.

## Build order
1. ✅ **Skeleton**: project, hub contract, store, Claude wrapper, topics and questions, the Frame and Predict
   stages.
2. ✅ **Sources**: OpenAlex, Semantic Scholar, Europe PMC, arXiv and Crossref clients, dedupe, retraction
   check, scoring, the evidence picture with citation checking, the Sources tab and Library.
3. ✅ **Do**: exercise generation, logging, feedback.
4. ✅ **Remember**: Recall, Teach it, recall prompts, spaced review, the Today page, hub notifications.
5. ✅ **Answer and compounding**: the answer vs prediction, follow-up questions, the question tree.
6. ✅ **Links**: Momentum habit for the plan, optional Tavily web sources, a Claude Code skill.
7. ✅ **Research mode**: reports without the study steps (above).
8. ✅ **Full papers**: a second search round, open-access papers, review overlap and a claim check for reports.

Tests never call real Claude (a FakeClaude like Covr's) or real APIs (recorded fixtures).
