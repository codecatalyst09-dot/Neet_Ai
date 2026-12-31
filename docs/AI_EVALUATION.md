# AI evaluation

Measured on 28 and 29 December 2026 with `eval-rag` and `eval-ai`. The raw results are in `.local/eval/`.

**Since 29 December 2026 AI only explains solutions; question writing is switched off.** The results about written questions below are kept as a record.

**In short.** Search finds the right chapter well. `gpt-oss-120b` (through Groq) passed the accuracy check with 93%, and its answers and explanations were right in the few cases tried. Its **questions are still not proven**: only one has been written, and its explanation had mistakes. A small local model failed the check, and none of its questions passed.

## The connected model: gpt-oss-120b

| Measure | Result | Needed |
|---|---|---|
| Past questions answered correctly | 28 of 30 (93%) | 80% |
| Trusted: explanations are saved for everyone | Yes | |
| Questions written | 1, passed every check at the first try | |
| Time for that question | 22 seconds, 4 requests | |

With 30 questions, 93% is a rough figure (about 79% to 98%).

What a reader found:

- **Assistant:** got the wedge question right (*a = g tan θ*), which the small model got wrong, and cited NEET 2018, Q17.
- **Explanation:** correct working for NEET 2018, physics question 22.
- **New question** (friction on a 2 kg block): the key was right. The reasons given for two of the wrong options were not: it blamed the wrong mistake. The automatic checks do not cover those reasons, so have a teacher read AI questions before relying on them.

One question is far too few to judge quality. The Groq plan used here allows 100 requests a day, and the accuracy check alone needs 30.

## The small local model: llama3.2

3 billion parameters, run on this computer.

| Measure | Result | Needed |
|---|---|---|
| Past questions answered correctly | 11 of 30 (37%) | 80% |
| Allowed to write students' tests | No | |
| Drafts written for 3 chapters | 12 | |
| Drafts that passed every check | 0 | |
| Time per chapter | 163 to 212 seconds | |

Guessing would give about 25%, so this model knows little NEET content. With only 30 questions the 37% is rough (roughly 20% to 56%), but well short of 80%.

| Why drafts were rejected | Count |
|---|---|
| Answer cut off or unusable | 5 |
| Structure, such as two identical options | 5 |
| The independent solve disagreed or failed | 2 |

**What an earlier run taught us.** Before the current checks, the same model wrote 8 drafts and 2 were accepted. Reading them showed that both were bad: one was scientifically wrong, and one asked nothing. The model had agreed with its own mistake. Three changes followed: a model must first prove itself on past questions, the second solve sees the options in a different order, and a draft must actually ask something.

**The same model as an assistant.** It summarised the syllabus correctly. Asked about Newton's laws, it derived *a = g cos θ* for a block at rest on an accelerating smooth wedge. The right result is *a = g tan θ*. It also tended to leave out source numbers. Students now see a warning whenever the connected model has not passed the check.

### Evaluating a model properly

Every draft gets these scores, stored with the question and visible to administrators: syllabus fit, scientific correctness, NEET style, difficulty match, clarity, freedom from ambiguity, quality of the wrong options, correctness of the answer and NCERT relevance. Originality is checked by code. To evaluate a new model, connect it and run `python -m app.cli eval-ai`. Three questions are far too few to judge a good model: for a real decision, use several per chapter and have a teacher read every accepted one.

## Search

150 past questions were used as queries. A result counts as right when it comes from the same chapter. This is a stand-in for true relevance: it can be measured without a teacher, but it does not show whether a result helps to answer the question.

| Method | Right in the top 5 | Mean reciprocal rank | Top result right | Time |
|---|---|---|---|---|
| Keywords | 58% | 0.77 | 71% | 170 ms |
| Meaning | 70% | 0.81 | 77% | 205 ms |
| Both combined | 70% | 0.81 | 76% | 345 ms |
| Both, then reranked (60 queries) | 68% | 0.79 | 72% | 793 ms |

- No result ever broke a syllabus, subject or year filter.
- Meaning search does most of the work. Combining it with keywords made no real difference here.
- **Reranking showed no benefit**, and it takes more than twice as long. It ran on fewer queries, so small differences mean little. It stays on because the specification asks for it. `RERANK_ENABLED=false` turns it off.

## Sorting questions into chapters

This is used for uploaded papers that do not name their chapters. On 150 past questions with known chapters:

| Measure | Result |
|---|---|
| Right subject | 98% |
| Right chapter | 81% |
| Right chapter when the system is confident (73% of questions) | 93% |

Uncertain ones wait for an administrator. Most mistakes are between neighbouring chapters, such as Thermodynamics in physics and in chemistry.

## Topics and book references

Each row is a random sample of questions used in tests. The right topic was written down before looking at the app's choice.

| Stage | Topics right |
|---|---|
| Before the books were added | 57% |
| Rules in `topic_cues.txt`, three separate samples | 94%, 91% and 87% |
| After reading the 2,273 questions the rules were unsure about, new sample of 200 | 194 of 195 (99%) |

- Five of the 200 could not be judged, for example because the question is only a picture.
- The book section taught the point of the question in about 95% of that sample. The usual mistake is a neighbouring section of the right chapter.
- None of the 200 was outside the syllabus. The sample before it had one in 160, which is now excluded.
- **The same AI assistant chose the topics, wrote the rules and judged the samples.** A teacher may disagree with some of them, so treat 99% as the upper end.
