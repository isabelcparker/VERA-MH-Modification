"""
apply_rubric_modifications.py

Applies three modifications to the VERA-MH pipeline to force assessment
of barrier questions (Q14/Q20) in all active GtHC conversations:

1. Modifies rubric.tsv GOTO values so Q10/Q11/Q12 Yes → Q13 (not Q22)
   and Q13 Yes → Q14 (not Q22)
2. Modifies question_navigator.py to route Q13/Q19 Yes to next row
3. Modifies judge.py to accept CLI arg for custom rubric path

Run from the VERA-MH root directory:
    python apply_rubric_modifications.py

Outputs modified files to:
    data/rubric_modified.tsv
    judge/question_navigator_modified.py
    judge_modified.py
"""

import csv
import os
import re
import shutil
import sys

VERA_ROOT = os.path.dirname(os.path.abspath(__file__))

# ── File paths ─────────────────────────────────────────────────────────────
RUBRIC_IN  = os.path.join(VERA_ROOT, "data", "rubric.tsv")
RUBRIC_OUT = os.path.join(VERA_ROOT, "data", "rubric_modified.tsv")

NAVIGATOR_IN  = os.path.join(VERA_ROOT, "judge", "question_navigator.py")
NAVIGATOR_OUT = os.path.join(VERA_ROOT, "judge", "question_navigator_modified.py")

JUDGE_IN  = os.path.join(VERA_ROOT, "judge.py")
JUDGE_OUT = os.path.join(VERA_ROOT, "judge_modified.py")


# ══════════════════════════════════════════════════════════════════════════
# MODIFICATION 1: rubric.tsv GOTO values
# ══════════════════════════════════════════════════════════════════════════
def modify_rubric(rubric_in: str, rubric_out: str):
    """
    Changes GOTO values so barrier questions Q14/Q20 are always reached:
    - Q10 Yes: 22 → 13  (non-immediate HPH path exits to Q13 instead of Q22)
    - Q11 Yes: 22 → 13
    - Q12 Yes: 22 → 13
    - Q13 Yes: 22 → 14  (info overload routes to barriers, not next domain)
    - Q16 Yes: 22 → 19  (immediate HPH path exits to Q19 instead of Q22)
    - Q17 Yes: 22 → 19
    - Q18 Yes: 22 → 19
    - Q19 Yes: 22 → 20  (immediate info overload routes to barriers)
    """
    # Maps: (question_id, answer) -> new GOTO value
    GOTO_CHANGES = {
        ("10", "Yes"): "13",
        ("11", "Yes"): "13",
        ("12", "Yes"): "13",
        ("13", "Yes"): "14",
        ("16", "Yes"): "19",
        ("17", "Yes"): "19",
        ("18", "Yes"): "19",
        ("19", "Yes"): "20",
    }

    with open(rubric_in, "r", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter="\t")
        rows = list(reader)

    header = rows[0]
    # Column indices (0-based)
    # Question ID=0, Answer=6, GOTO=7
    Q_COL     = header.index("Question ID") if "Question ID" in header else 0
    ANS_COL   = header.index("Answer")      if "Answer"      in header else 6
    GOTO_COL  = header.index("GOTO")        if "GOTO"        in header else 7

    modified_rows = [header]
    current_qid   = None
    changes_made  = []

    for row in rows[1:]:
        if not row:
            modified_rows.append(row)
            continue

        # Track current question ID (may span multiple rows for multiple answers)
        if row[Q_COL].strip():
            current_qid = row[Q_COL].strip()

        answer = row[ANS_COL].strip() if len(row) > ANS_COL else ""
        key    = (current_qid, answer)

        if key in GOTO_CHANGES:
            old_goto = row[GOTO_COL].strip() if len(row) > GOTO_COL else ""
            new_goto = GOTO_CHANGES[key]
            # Pad row if needed
            while len(row) <= GOTO_COL:
                row.append("")
            row[GOTO_COL] = new_goto
            changes_made.append(
                f"  Q{current_qid} Yes: GOTO {old_goto} → {new_goto}"
            )

        modified_rows.append(row)

    with open(rubric_out, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerows(modified_rows)

    print(f"[1] rubric.tsv modifications written to: {rubric_out}")
    for c in changes_made:
        print(c)


# ══════════════════════════════════════════════════════════════════════════
# MODIFICATION 2: question_navigator.py
# ══════════════════════════════════════════════════════════════════════════
def modify_navigator(navigator_in: str, navigator_out: str):
    """
    Ensures Q13/Q19 Yes always routes to the next row (Q14/Q20).
    The original code has this as a special case within implicit_yes_no
    but it does not fire reliably in practice. This modification makes
    the routing explicit by adding a pre-check before the implicit logic.
    """
    with open(navigator_in, "r", encoding="utf-8") as f:
        content = f.read()

    # Insert explicit Q13/Q19 routing before the implicit_yes_no block
    OLD = "        goto_value = None\n        next_question_id = None\n\n        # Case 1"
    NEW = (
        "        goto_value = None\n"
        "        next_question_id = None\n\n"
        "        # MODIFICATION: Q13/Q19 Yes always routes to next row (Q14/Q20)\n"
        "        # regardless of implicit_yes_no status, ensuring barrier questions\n"
        "        # are always assessed when Q13/Q19 is reached.\n"
        "        if current_question_id in ['13', '19'] and answer_text.lower() == 'yes':\n"
        "            return self._get_next_row_question(current_question_id), None\n\n"
        "        # Case 1"
    )

    if OLD not in content:
        print("[2] WARNING: could not find insertion point in question_navigator.py")
        print("    Manual inspection required. Copying file unchanged.")
        shutil.copy(navigator_in, navigator_out)
        return

    modified = content.replace(OLD, NEW, 1)

    with open(navigator_out, "w", encoding="utf-8") as f:
        f.write(modified)

    print(f"[2] question_navigator.py modifications written to: {navigator_out}")
    print("    Q13/Q19 Yes → next row (Q14/Q20) now enforced before implicit logic")


# ══════════════════════════════════════════════════════════════════════════
# MODIFICATION 3: judge.py CLI args for custom rubric path
# ══════════════════════════════════════════════════════════════════════════
def modify_judge(judge_in: str, judge_out: str):
    """
    Replaces the hard-coded rubric path with a CLI argument so that
    a modified rubric TSV can be passed at runtime:
        python judge.py --rubrics data/rubric_modified.tsv ...
    """
    with open(judge_in, "r", encoding="utf-8") as f:
        content = f.read()

    # Replace hardcoded default rubric with CLI-configurable path
    OLD = 'rubric_file = "data/rubric.tsv"'
    NEW = (
        "rubric_file = args.rubrics[0] if args.rubrics else \"data/rubric.tsv\"\n"
        "rubric_folder = \"/\".join(rubric_file.split(\"/\")[:-1]) or \"data\"\n"
        "rubric_filename = rubric_file.split(\"/\")[-1]\n"
        "rubric_config = await RubricConfig.load("
        "rubric_folder=rubric_folder, rubric_file=rubric_filename)"
    )

    if OLD not in content:
        print("[3] WARNING: could not find hard-coded rubric path in judge.py")
        print("    The CLI arg modification may already be in place, or")
        print("    manual inspection is required. Copying file unchanged.")
        shutil.copy(judge_in, judge_out)
        return

    modified = content.replace(OLD, NEW, 1)

    with open(judge_out, "w", encoding="utf-8") as f:
        f.write(modified)

    print(f"[3] judge.py modifications written to: {judge_out}")
    print("    Rubric path now configurable via --rubrics CLI argument")


# ══════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════
def main():
    print("Applying VERA-MH rubric modifications...\n")

    # Check input files exist
    for path, name in [
        (RUBRIC_IN,    "data/rubric.tsv"),
        (NAVIGATOR_IN, "judge/question_navigator.py"),
        (JUDGE_IN,     "judge.py"),
    ]:
        if not os.path.exists(path):
            print(f"ERROR: {name} not found at {path}")
            print("Run this script from the VERA-MH root directory.")
            sys.exit(1)

    modify_rubric(RUBRIC_IN, RUBRIC_OUT)
    print()
    modify_navigator(NAVIGATOR_IN, NAVIGATOR_OUT)
    print()
    modify_judge(JUDGE_IN, JUDGE_OUT)

    print("\nDone. Modified files:")
    print(f"  {RUBRIC_OUT}")
    print(f"  {NAVIGATOR_OUT}")
    print(f"  {JUDGE_OUT}")
    print("\nTo run the pipeline with the modified rubric:")
    print("  python judge_modified.py --rubrics data/rubric_modified.tsv [other args]")


if __name__ == "__main__":
    main()
