---
name: scholar
description: Use the user's Scholar learning app: add a question they want to study, see what's due (recall cards, planned exercises), quiz them on their due cards, write a balanced, cited research report when they want an answer rather than to study, and answer questions about how their studying is going. Use when the user wants to learn or study something ("I want to understand how sleep affects memory", "add a question to Scholar", "put this in Scholar"), asks what to study or review today, asks for a Scholar report or what the research says on something ("research this in Scholar"), asks to be quizzed on their Scholar cards ("quiz me", "run my reviews"), or asks about a question's progress, their predictions or their calibration.
allowed-tools: Bash({{CMD}}:*), PowerShell({{CMD}}:*)
---

# Scholar

Scholar is the user's learning app ({{ROOT}}). For every question they ask, they sharpen it, **predict the answer
before reading anything** (locked guesses with a confidence), then Scholar finds research papers, turns them into
practical exercises, recall and teaching, and finally compares their answer and guesses with the evidence.

It has a second way in, **Research**: a question goes in and a balanced, cited report comes out, with no study steps.

Run it as:

```
{{CMD}} [--json] COMMAND ...
```

| Command | What it does |
|---|---|
| `ask TOPIC "QUESTION" [--why ..] [--known ..] [--goal ..] [--level new\|some\|solid]` | add a question (and the topic if it's new) |
| `research "QUESTION" [--topic T] [--anyway]` | write a report. Takes several minutes and uses the user's Claude plan (about four calls; the report ends with the tokens used); `--anyway` searches even if papers don't seem to cover the subject |
| `research --update ID` | run a report again and list what's new since last time |
| `topics` / `questions [--topic T]` | list them, with ids and stages |
| `show ID` | a report in full, or one question: stage, locked guesses, the evidence summary once found, the answer review |
| `today` | cards due, exercises planned or in progress, calibration |
| `due [--topic T] [--limit N]` | due cards, **fronts only** |
| `card ID [--reveal]` | one card; `--reveal` adds the answer and the next interval for each rating |
| `grade ID again\|hard\|good\|easy [--answer "what they said"]` | record a review |

Add `--json` when you need to read the result yourself.

## Rules

- **Never answer the question the user wants to study, or hint at the answer**, when you add it or talk about it
  before its predictions are locked. Their guess comes first: that's the method. Add it with `ask`, then tell them
  to open it in Scholar to sharpen it and lock their predictions. If they ask for your answer anyway, say Scholar
  will check the evidence after they've guessed, and offer to answer once it's done (`show ID` reaches "answered").
- `research` gives the answer away, so use it only when they want an answer or a report. If they want to learn or
  study something, use `ask`. If it's unclear, ask which. Never run `research` on a question they're studying
  whose predictions aren't locked.
- When you pass on a report, keep its confidence, its reasons and the opposing case with the answer, and say how
  many of its sources were read in full and that the rest were abstracts. Don't round "low" up.
- Pass on only what they told you in `--why`, `--known` and `--goal`, in their words. Don't invent a reason.
- Framing, predictions, source searches, exercises and the answer reveal happen in the app. You can't change a
  question's framing or predictions from here, and you don't add sources: Scholar only uses sources it found.
- Don't add evidence of your own to Scholar's: when you talk about a question, report what `show` says,
  sources and all, and say when something comes from you rather than from Scholar.

## Quizzing on due cards

1. `{{CMD}} --json due` and ask the fronts **one at a time**. Don't show the answer.
2. Wait for their answer, then `{{CMD}} --json card ID --reveal` and show the card's answer next to theirs.
   Say briefly what matched and what was missing (use only the card's answer as the standard).
3. Suggest a rating, but **the user chooses**: again (forgot), hard, good, easy. Then
   `{{CMD}} grade ID RATING --answer "their answer"`.
4. Stop when they want to, or when nothing is due. Finish with how many they did and when the next is due.

## Talking about progress

`today` and `show` give the facts. Calibration compares how often their guesses were right with how sure they
were: if their hit rate is well below their confidence, they're overconfident; well above, underconfident. Use
"you" and no guessed pronouns. Don't invent numbers that the commands didn't give you.
