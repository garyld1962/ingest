"""Implementer and repair prompts for the Python step script."""

import shlex

DOC_COMMENTS = (
    'Comments: the default is no comment. Comment the outliers and nothing else. A comment is for the'
    ' person or model who fixes or extends this code six months on. Before writing one, ask: "Would a'
    ' competent developer reading this stop and ask why it is done this way?" If not, write nothing: '
    'code that does the usual thing in the usual way gets no comment, and no summary of what a '
    'function, a type or a file does. If so, say what forced the unusual way: something else in the '
    'code, a rule of the product, or how a library, the platform or the database behaves. If a file '
    'seems to need many such comments, make the code plainer instead. Put no plan or requirement id '
    '(a requirement, decision, test case, task number) in any comment, and no pointer to a '
    "document in place of the reason. The full rules are the Documentation Standard for each file's "
    "language: `{doc_standard} <file>` prints the standard's id; read the standard from "
    '`{standards_dir}/<id>.md`. These comments are planned work. They apply to the elements you add '
    'or change; leave the comments on the rest of each file as they are. Write the reasoning you '
    'decided yourself plainly. For code you did not write, add reasoning only where a Decision '
    'Record, the plan or a Requirement states it, in plain words: never guess a reason, and do not '
    'write [inferred] text.'
)

CODE_RULES = [
    ("code_rules", (
        'One home for each product rule. A product rule is anything the spec fixes: a limit, a range, a '
        'list of allowed values (the statuses, the priorities), a default, an ordering, a state change, a'
        ' validation. It is written once, in the file the plan names for it, and every other file of the '
        'app imports it from there: a schema, a query, a page and a component too. Never type its values '
        'again, copy it or work it out inline. Before you write a literal the spec fixes, search for '
        'where it already is. A test may state the value it expects.'
    )),
    ("copy_plumbing", (
        "Copy plumbing; do not share it. Mapping a row to an answer, building a client, a test's set-up "
        'helper: write it where it is used, even when another module has one like it. Share plumbing only'
        ' where the plan names a shared file. This is for code that holds no product rule, which is a '
        'value or a decision the spec fixes (a limit, a range, a list of allowed values): when the copy '
        'would carry one, import that part and copy the rest.'
    )),
    ("copy_plumbing", (
        'Do not split a sequence to shorten it. A function whose steps run top to bottom stays one '
        'function, whatever its length. Extract a function only when two places call it or when it is a '
        'product rule.'
    )),
    ("code_rules", (
        "Assign each variable once. No reassignment and no change to a parameter. A loop's running total "
        'is the one exception.'
    )),
    ("code_rules", (
        'Write the plain thing. No inheritance except from Error, no decorators, no Proxy, Reflect or '
        "eval, and nothing that works by a file's name or place unless the framework requires it."
    )),
    ("code_rules", (
        'Name for search. An exported function, type or constant has a name that occurs once in the repo '
        'and says what it does to what (countOpenTasksOfList, not count). Names the framework dictates '
        '(GET, default) are exempt.'
    )),
    ("code_rules", (
        'Make a wrong state fail to compile. Parse input once at the boundary into a type the rest of the'
        ' code trusts. No any, no "as" cast and no non-null "!" outside that parse. Different kinds of id'
        ' get different types.'
    )),
    ("code_rules", (
        'An error says what happened to what. A thrown or logged message names the operation, the value '
        'and the rule it broke.'
    )),
    ("code_rules", (
        'Never change a boundary to make code pass. Do not edit a test an earlier task committed, a '
        'schema, an applied migration or an exported signature to get your code green. If one is wrong, '
        'stop and say so.'
    )),
]

CODE_RULES_REPAIR = (
    'Rewrite on the second failure. When a second attempt to fix a function fails, rewrite its body '
    'from the spec; do not patch it again.'
)

TDD = (
    "TDD: if an acceptance bullet names a test that doesn't exist, write it first and see it fail "
    'before implementing.'
)

CO_TENANCY = ("You are not alone in the codebase. Own only your assigned write scope. If the task requires "
              "editing a file outside it, stop and {ask} instead of editing.")


MAY_ASK = (
    "When this task needs a choice that the PRD, the spec and the plan do not settle (two readings that give "
    "different code, or a value nobody states), do not guess. Look first: the task file, the plan's Closed "
    "Decisions, the folder that holds the PRD, and the repo's decision records. If the answer is there, there is "
    "no question: build the task. If it is not there: change no file, commit nothing, and write `{question_file}`. "
    "That file is the one exception to your write scope, and when you write it the instructions below to run the "
    "acceptance commands and to commit do not apply. Write it as the JSON object "
    '{{"question": ..., "looked": [...]}}. `question` names the choice, with the options you see, so that the '
    "engineer can answer in a sentence. `looked` lists each file or section you read for the answer. Then stop "
    "and reply with one line that says you asked. A script sets the task aside with those that depend on it, and "
    "the rest of the plan is built. A question is not a failure; a guess that turns out wrong is."
    # One newline and no blank line: the prompt's parts are joined on blank lines, and this is one part.
    "\nWhen the task cannot pass because a file outside your write scope is wrong, and you have read that file, "
    "do not edit it and do not work round it. Change no file, commit nothing new, and write the same file as the "
    'JSON object {{"kind": "fault", "fault": ..., "files": [...], "failing": ..., "looked": [...]}}. `fault` says '
    "what is wrong in a sentence or two. `files` lists the files outside your write scope that are wrong, as paths "
    "from the top of the repository. `failing` names the test or command of this task that cannot pass while the "
    "fault is there. `looked` is as for a question. Then stop and reply with one line that says you reported a "
    "fault. A judge reads the report before the task is set aside."
)
"""What a step script's Implementer is told to do with a choice nobody closed, or with a file it may not edit that is
wrong; the Workflow's Implementer is not told."""

SAY_SO = "If one is wrong, stop and say so."
"""How the last code rule ends for an agent with no report file, the Fixer and the Workflow's Implementer among them."""


TEST_GUIDANCE = (
    "Test pure parsing and state rules directly in-process, without subprocess, git init or network harnesses. "
    "Parameterize similar cases. Run test_fast when configured or the targeted Task tests in each cycle. "
    "Reserve the full test command for Checkpoint and final acceptance."
)


def code_rules(code_rules_on, copy_plumbing_on, repair, report=False):
    """The numbered rules for the groups that are on, with the repair rule when asked; empty when none is on.

    The repair rule belongs to `code_rules`, so it is left out when only `copy_plumbing` is on. `report` is true
    for an Implementer that has a file to write a fault report in: the rule that tells it to stop then names the report,
    because an Implementer told only to "say so" replied in a line that no script reads, and its attempt failed.
    """
    on = {"code_rules": code_rules_on, "copy_plumbing": copy_plumbing_on}
    texts = [text for group, text in CODE_RULES if on[group]]
    if report:
        texts = [text.replace(SAY_SO, "If one is wrong, stop and write the fault report this prompt describes below.")
                 for text in texts]
    if not texts:
        return ""
    if repair and code_rules_on:
        texts.append(CODE_RULES_REPAIR)
    return "Code rules for everything you write in this repo:\n" + "\n".join(
        f"{number}. {text}" for number, text in enumerate(texts, 1))


def not_built(parked, may_ask):
    """Tells an Implementer which tasks the run has parked and why, or nothing when none is parked.

    An Implementer told nothing reads the plan, sees the parked task there and
    writes as if its work existed: in the first live parking run a README
    named a file of a parked task, the task's check passed, and no
    reviewer raised it. `parked` is the tasks as run.py's `parked_tasks`
    gives them.
    """
    if not parked:
        return ""
    why = lambda row: (f"its Implementer asked: {row['question']}" if "question" in row  # noqa: E731
                       else f"it waits on task {', '.join(str(i) for i in row['waits_on'])}")
    return ("These tasks are not built in this run:\n"
            + "\n".join(f"- Task {row['task']} (\"{row['title']}\"): {why(row)}" for row in parked)
            + "\nTheir code and their files are not in the repository and will not be before this run ends. Do not "
              "describe, import or call their work. If this task cannot be done without it, "
            + ("ask as this prompt says above." if may_ask else "say so in your reply and commit nothing."))


def implementer_prompt(task, *, plan_path, branch, closed_decisions, case_rows, lint, plan_sha, base_sha, doc_standard,
                   standards_dir, code_rules_on, copy_plumbing_on, attempt, prior_failure, steps, question_file=None,
                   parked=(), answer=None, graph_context=""):
    """The prompt for one attempt at a task.

    With `steps` false it is the Workflow's prompt, character for character.
    A step script's prompt differs in five things. Two sentences change with
    `steps` true, because its Implementer replies in a line and not in a checked
    form: it is told to say so when it must leave its write scope, and that a
    script, not its reply, decides whether the task is done. The third is a
    part added when `question_file` is given: where to write a question about
    a choice nobody closed, in place of a guess, and where to write a fault
    report when a file outside the write scope is wrong. With that part, the
    write scope sentence and the last code rule send the Implementer to the
    report and not to its reply, and a retry is followed by a part that says
    a report may take the place of another attempt. Without `question_file`
    the prompt has none of this, so the Workflow's Implementer is never told to
    ask or to report: nothing on that path reads the file. A fourth part is
    added when the run has parked tasks (`parked`), naming them: see
    `not_built`. A fifth is added when a judge read this task's report and
    found the answer in the spec (`answer`, with `spec_ref` and `why`): the
    task is given again and must not come back with the same report.
    """
    rows = [row for row in case_rows if row["id"] in task.get("test_cases", [])]
    ask = ("set clarificationNeeded" if not steps
           else "write the fault report this prompt describes below" if question_file else "say so in your reply")
    parts = [
        f"Implement Task {task['id']} (\"{task['title']}\") from {plan_path}/{task['file']}.",
        f"Repo branch: {branch}. Follow the plan exactly.",
        DOC_COMMENTS.format(doc_standard=shlex.join(["python3", str(doc_standard)]), standards_dir=standards_dir),
        code_rules(code_rules_on, copy_plumbing_on, repair=attempt > 1, report=bool(question_file)),
        ("Closed decisions (tablestakes — execute as stated, never re-litigate):\n- " + "\n- ".join(closed_decisions))
        if closed_decisions else "",
        graph_context,
        f"Task spec:\n{task['body']}",
        f"Write scope (only these globs): {', '.join(task['write_scope'])}. {CO_TENANCY.format(ask=ask)}",
        MAY_ASK.format(question_file=question_file) if question_file else "",
        (f"A judge read the report you wrote on this task and found the answer in the spec: {answer['spec_ref']}. "
         f"{answer['why']} Build the task from that. Do not write the same report again.") if answer else "",
        not_built(parked, bool(question_file)),
        "NEVER stage or commit anything under docs/runs/ (the run's receipt folder).",
        TDD,
        TEST_GUIDANCE,
        "Acceptance (ALL must pass):\n- " + "\n- ".join(task["acceptance"]),
        ("Test Cases this task owns, from the AERS. Write at least one test for each case, inside your "
         "write scope, with the case id in the test's name (for TC-3, a name such as test_tc_3_...); "
         "a case with no such test fails the task's checks:\n| Id | Requirement | Kind | Case | Layer |\n"
         + "\n".join(f"| {r['id']} | {r['requirement']} | {r['kind']} | {r['case']} | {r['layer']} |" for r in rows))
        if rows else "",
        "Run the acceptance commands and the tests you wrote or changed for this task"
        + (f", and run lint (\"{lint}\") and fix what it reports" if lint else "")
        + ". Do not run the whole build or the whole test suite. "
          "Commit everything you changed.",
        "Commit with subject \"<type>(<scope>): <desc>\" and trailer lines:\n"
        f"Task {task['id']} from {plan_path}\nPlan-SHA: {plan_sha}\nBase-SHA: {base_sha}",
        f"Attempt {attempt}. Prior failure:\n{prior_failure}" if attempt > 1 else "",
        # Said here and not in the failure note, which is also stored as the reason a task is blocked.
        ("If the failing test, or the code it fails on, is outside your write scope, write the fault report in place "
         "of another attempt.") if attempt > 1 and question_file else "",
        ("Reply with one line: the commit you made, or why you could not finish. A script checks the task after "
         "you stop, and its check is the record, not your reply. Do not run run.py and do not edit the plan folder.")
        if steps else
        "Return status done only if the acceptance commands and your task's tests pass and your work is committed.",
    ]
    return "\n\n".join(part for part in parts if part)
