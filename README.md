# Scholar

Learn from your own questions, with your own Claude Code. You pick a topic and a question you actually care
about, and Scholar takes you through studying it properly: sharpening the question, predicting before you
read, credible sources (research papers first), practical exercises, recall and teaching. See
[PLAN.md](PLAN.md) for the whole design and the principles behind it.

There are two ways in. **Study** is the path below. **Research** skips it: ask, and get a balanced, cited report.

## Research: just the answer

Choose **Research** where you ask a question (or run `scholar research "QUESTION"`). Several minutes later you have
a report, always in this order: the short answer with how far to trust it and why; what the evidence shows, strongest
first; where studies disagree and the strongest case against; what isn't known; what would change the answer; the
sources (evidence type, year, funding, warnings); and how it was searched, including what failed and what was left out.
You can **Stop** it at any point.

After the first searches it goes further than the study path:

- **A second look.** Claude reads the abstracts, names what's missing and asks for up to 3 more searches. Scholar also
  follows the best review through OpenAlex: the papers it cites and the newest ones that cite it. One extra round, then
  it stops.
- **Full papers.** Up to 8 of the most important papers are read in full where there's a free, official copy: Europe
  PMC, arXiv, or the publisher's or a repository's own copy listed by OpenAlex. Claude gets the methods, results,
  limitations, funding and conflicts of interest. Scholar obeys each site's robots.txt, including the waits it asks for
  (this is most of the waiting), and if a site refuses, it leaves that paper at the abstract. Each source shows whether
  the full text or only the abstract was read.
- **A claim check.** A separate Claude call sees only each claim and the passages it cites. Claims that don't hold up are
  removed and overstated ones reworded; "What the check changed" lists them. It covers the short answer, the findings and
  both sides of any disagreement, not the smaller notes (limits, gaps, the reason for the confidence).

The end of a report shows how many Claude calls and tokens it used. Four calls is usual.

It uses the same searches, retraction checks and citation checks as studying. On top of those, code (not Claude) makes
sure that:

- **Your wording doesn't steer it.** A leading question is put neutrally, both wordings are shown, and the call that
  writes the answer only sees the neutral one.
- **Both sides are searched for.** There's always a search for contrary evidence and one for systematic reviews. If the
  contrary one fails, confidence can't go above low.
- **Confidence is capped by the evidence**, whatever Claude says, with the reasons shown:

  | The answer rests on | At most |
  |---|---|
  | nothing usable (web pages, tangential or doubted papers) | no good evidence |
  | one study, only preprints, only company-funded work, only opinion or case reports, only titles | low |
  | one review, or several that pool the same studies or can't be compared | medium |
  | sources that conflict | medium |
  | abstracts only, or fewer than two independent papers read in full | medium |

- **One team counts once.** Papers sharing authors, or the same data, are one line of evidence.
- **Overlapping reviews count once.** Reviews of one question often pool the same trials. Scholar compares the studies in
  their results and tables (or, without the full text, their reference lists). Reviews that share many count as one, and
  a finding that rests on one review, or on reviews that couldn't be compared, is "moderate" at most.
- **It says when research can't answer.** For prices, products, news or law it says so and points elsewhere, instead of
  stretching weak papers. You can still tell it to search.

**Update** repeats the same searches, skipping the cache, and lists what's new since last time, including papers since
retracted. If nothing is new, the report stays as it is. **Study this** makes a linked study question with the same
sources; its predictions don't count towards your calibration, because you've already seen the answer.

## Study: the full path

1. **Ask.** A question, its topic (new or existing, with how well you know it), and three optional
   reflections: why it matters to you, what you already know or believe, what a good answer would let you do.
2. **Frame.** Claude sharpens the question *without answering it*: 2–3 better wordings, smaller questions to
   work through, links to what you already know, words you'll meet, prediction prompts, and a **"Do this
   today"** warm-up (something to observe, try, list, sketch or ask, before any reading). You choose what to keep.
3. **Predict.** You guess each answer and how sure you are (50–100 %), plus your overall answer, then **lock
   them in**. Locked predictions can't be edited, so comparing them with the evidence later is honest.
4. **Sources.** Claude plans 4–6 searches (always one looking for evidence *against* the expected answer, and
   one for systematic reviews). Scholar runs them against **OpenAlex** and **Europe PMC** (plus **arXiv** for
   physics, maths and computing, and **Semantic Scholar** with a free key), merges duplicates, leaves out
   retracted papers and suspected hijacked journals, and checks the shortlist with **Crossref** (Retraction
   Watch data) for retractions, corrections and expressions of concern. Claude then reads only those
   abstracts and writes what the evidence says: a summary, findings with their strength, disagreements, the
   strongest opposing view, what the sources don't tell you, and a short **reading list** (start here + 2–4).
   Every claim cites sources as S1, S2…; any id Claude invents is removed. Each source shows its **evidence
   type** (systematic review, guideline, trial, observational, review, case report, opinion, preprint),
   **warnings** (retracted, not peer-reviewed, company funding, correction issued, old) and citations per year.
   Wikipedia gives background only and is never used as evidence. The **Library** collects every source.
5. **Do.** Claude designs 3–6 practical exercises from the findings: *experiment*, *build*, *observe*,
   *apply*, *explain*, *claim check* or *problem*. Each has steps, what you'll need, time, difficulty, the
   sources it's based on and a **check**: how you'll know what it showed, including what one person's result
   can't settle. Problems and claim checks keep a worked answer hidden until you've tried. You can start, plan
   for a day, skip, edit or remove each one, write your own, or ask for more (with wishes such as "15 minutes a
   day" and the kinds you want). Logging what you did and what happened gets feedback against the check and the
   evidence (verdict, what went well, how your result compares, a next step and a takeaway). Source ids in
   exercises and feedback are checked like the synthesis.
6. **Recall.** Close the sources and write everything you remember. Claude marks it against the evidence (a
   score, what you remembered, what you missed, what wasn't quite right, each with its sources) and turns the
   gaps into **recall cards**. Your writing is saved before marking, so a failed call loses nothing.
7. **Teach.** Explain it to someone (a curious 12-year-old, a friend who's never heard of it, a sceptical
   expert, or anyone you name). Claude plays them and asks what they'd ask next, and critiques the explanation:
   clarity, what worked, what they'd still need, claims stronger than the evidence, jargon, and one tip.
8. **Answer.** Write your answer in your own words, then the reveal: each locked prediction against the
   evidence (right, partly, wrong or can't tell), the biggest surprise, how well your confidence matched (you
   were 65 % sure and right 50 % of the time), and feedback on your answer, including whether it's surer than
   the evidence allows. Claude suggests follow-up questions (deeper, sideways, practical, a gap, the other side);
   the ones you pick join the topic's tree, and their framing starts from your answer. The topic page shows each
   answer in the tree, and Today shows your calibration across every answered question.

**Review** (sidebar): recall cards come back on a spaced schedule (FSRS-lite in `srs.py`: again / hard / good /
easy, each button showing when you'd see the card next). Type your answer to really recall it; Claude can check
it and suggest a rating, but you choose. **Today** (the home page) shows the cards due and the exercises
planned or in progress. In MyHub, the bell says when reviews are due and when an exercise is planned for today.

Search responses are cached for a week (Settings → Clear cached searches). No personal details are sent to any
of these services. OpenAlex works without a key on a small shared daily budget; a free key (Settings) gives you
your own.

Topics hold what you know about the area; questions can have follow-ups (a question tree).

**Links** (all optional):
- **Study plan + Momentum.** Each topic can have a plan: when, where, how many minutes, which days. With
  Momentum's folder set in Settings, one button creates the habit "Study <topic>" in
  [Momentum](../Momentum) and another logs minutes to it. Scholar only runs Momentum's own CLI
  (`uv run --project <folder> momentum --json ...`), never its database. Switch on auto-log and a finished
  exercise asks how long it took and logs that too.
- **Web pages.** With a [Tavily](https://www.tavily.com) key and the switch on (Settings), a research run adds
  a few web pages (one or two Tavily credits per run). They're marked "Web page", rank below every kind of
  research, and Claude may use them for practical detail but never as the evidence for a finding.
- **Claude Code skill.** `uv run scholar install-skill` writes `~/.claude/skills/scholar/SKILL.md`, so any
  Claude Code session can add a question ("put this in Scholar"), tell you what's due, or quiz you on your due
  cards (you choose each rating). It won't answer a question before you've made your predictions. The skill
  uses the `scholar` CLI: `scholar topics | questions | show ID | today | due | card ID [--reveal] | grade ID
  again|hard|good|easy | ask TOPIC "QUESTION" | research "QUESTION" [--topic T] [--anyway] | research --update ID`, each
  with `--json`. Only `research` calls Claude; its progress goes to stderr and Ctrl+C stops it. After an update to
  Scholar, run `install-skill` again to get the new commands.

It runs as a standalone Windows app and plugs into MyHub as a module, with the same hub contract as
[Covr](../Covr), [Momentum](../Momentum) and the others.

```
src/scholar/
  store.py        SQLite: topics, questions (stages, framing, predictions, research), sources, exercises,
                  recall/teach attempts, cards + reviews, notifications, settings
  srs.py          spaced repetition: the FSRS-4.5 memory model with its default weights, in whole days
  prompts.py      what Claude is asked (frame, plan, synthesise, exercises, feedback, recall, teach, check, answer),
                  the report's calls, the answer schemas, the ground rules
  sources/        net.py (HTTP + week-long cache), providers.py (OpenAlex, Europe PMC, Semantic Scholar,
                  arXiv, Crossref, Wikipedia), model.py (evidence tiers, flags, dedupe), search.py (run a plan),
                  follow.py (a review's references and citing papers), polite.py (robots.txt, refusals, limits),
                  fulltext.py (find, read and cut down full papers), pdftext.py (PDF text, in its own process)
  study.py        gathers the material, calls Claude, stores the result
  report.py       research reports: neutral wording, balanced searches, both rounds, confidence caps, update, plain text
  claims.py       a report's claim check: finds the claims and their passages, acts on the verdicts
  overlap.py      how far two reviews pool the same studies
  claude.py       runs your Claude Code headless: `claude -p`, no tools, --json-schema, usage to MyHub
  jobs.py         background jobs in two lanes (think, research)
  api/app.py      FastAPI; api/serve.py = `scholar-api --port N` (what the hub starts)
  desktop.py      `scholar-gui`: API on a free port + token, native pywebview window
  hubcontract.py  backend contract helper (copy of Orpheus's shared/hubcontract.py)
ui/               React + Vite: dist/ (standalone) and dist-module/ (hub module, React external)
  src/views/      Today (home), Review, Topic, Question (Frame · Predict · Sources · Do · Recall · Teach · Answer), Report,
                  Library, Settings
manifest.json     hub contract: how to start the backend and where the module / iframe UI is
```

## Run

You need [uv](https://docs.astral.sh/uv/), Node.js 20+ and [Claude Code](https://claude.com/claude-code),
signed in with your Claude account.

```powershell
uv sync
cd ui; npm install; npm run build; cd ..
uv run scholar-gui                   # the desktop app
```

In MyHub: **Add module**, then pick this folder.

Development (live reload):
```powershell
uv run scholar-api --dev             # port 8774; prints a link with a fresh session token
cd ui; npm run dev                   # then open that link (http://localhost:5173/#token=...)
```

Tests: `uv run pytest`. Lint: `uv run ruff check src tests`.

## Claude Code

Scholar runs your installed Claude Code (`claude -p`) with **every tool and MCP server switched off**, in an
empty temp folder, with `ANTHROPIC_API_KEY` removed from its environment. So it uses your Claude plan, not
the API, and it can only read what Scholar sends it and reply in the requested JSON shape.

- Model: MyHub's per-module choice (`HUB_CLAUDE_MODEL`) wins, then Settings, then Opus 5.5.
- Each call adds one line of token counts to MyHub's usage meter (`HUB_USAGE_FILE`). Never the content.
- `CLAUDE_CLI` points at `claude.exe` if it isn't found. `SCHOLAR_CLAUDE_TIMEOUT` (seconds, default 600)
  bounds one call.

Your data is in `.scholar_data/scholar.sqlite3` (`SCHOLAR_DATA_DIR` moves it).
