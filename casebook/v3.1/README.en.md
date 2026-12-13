# Casebook V3.1

[简体中文](README.md) · [Register a case](AUTHOR.en.md) · [Rules](source/rules.en.md) · [Questions](source/semantic-questions.json) · [Answers](source/semantic-key.json)

Two outcomes call for different answers. A report calls both of them a pass. Can the next reviewer recover the distinction from the report and the original records?

## Find a lost distinction

Use Python 3.10 or later from this directory. No network or Yanji installation is needed.

```sh
python -I -B -X utf8 distinguish.py label-example.json
python -I -B -X utf8 check.py
```

The first command reads [three records](label-example.json) with Chinese labels. The field `balance` and the number 7 alone fit both a running total and an account balance. A `COLLISION` gives a pair of witnesses. Compare the same records with contract context visible. The optional flag `--require-separation` makes this example exit 2 because the short view still merges two answers. `NO_CONTRAST` means there was no pair with different answers. `NO_COLLISION_OBSERVED` applies only to the pairs tested.

The second command builds and grades three editions of the same 82 questions in a temporary directory. It also checks precision and missing fields. Relabelling valid run IDs preserves their equality within each question. The grader should accept reordered submissions and reject omissions, duplicates, wrong answers and answers from a different edition.

## Ask another reader to try

Choose a fresh directory and answer file. Give the participant only the generated `paper.zip` and keep the matching `grader`. The Chinese rules packaged with the original paper have an [English companion](source/rules.en.md). Answers are public. These exercises cannot establish that a participant has never seen them.

```sh
python -I -B -X utf8 make_paper.py practice example-A
python -I -B -X utf8 solve.py practice/paper.zip answers.json
python -I -B -X utf8 practice/grader/score_questions.py answers.json
python -I -B -X utf8 practice/grader/score_questions.py --controls
```

The [example solver](solve.py) distinguishes absent fields from explicit nulls. It reports missing evidence in a valid paper, exits 2 for an invalid paper or digest mismatch, and exits 3 for a file error. Preserve the original numeric text. Exact decimal parsing cannot recover previously rounded digits.

## Add another case

[Record the question and contrasting answers](AUTHOR.en.md) before running the case. Follow the values and their sources to the earliest divergence. Reuse the questions, groups, visible fields and independent answers of `casebook-3/view/1`. Check identity, provenance, relationships, required coverage and continuity within the attempt. M6 compares reruns, M7 adds restoration and negative controls, and M8 checks registered combinations for omissions. Establish the validity of each run separately from repeatability.

The [baseline](baseline.json) identifies 17 files copied byte for byte from the original method kit. The [full kit and receipts](https://github.com/NoctilumeDev/test/releases/tag/review-2026-12-14) include larger samples, the first paper and historical code. The repository's `check.py` exercises the compact set. Run the copy inside the full kit to verify its 30 registered files and historical samples. Further examples live separately so this edition retains its original grading rules.
