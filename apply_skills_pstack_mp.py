#!/usr/bin/env python3
"""apply_skills_pstack_mp.py — fence SKILLS_PSTACK_MP_20261221
(parent: SKILLS_VERCEL_20261120 in .claude/skills/VENDORED.md). QA Register TD-310.

21 Dec 2026, asked by Anbu after the review of pstack, gstack, mattpocock/skills and karpathy's
repos: vendor six small agent-skill folders into <repo>/.claude/skills, each pinned to one
upstream commit, the same way as SKILLS_PACK_20261117 and SKILLS_VERCEL_20261120.

  blast-radius                         what a change could break elsewhere, proven by running code
  create-formal-verification-skill     model-check a race, retry or state machine; leaves a project skill
  maintain-formal-verification-skill   bring that verification back in line after the code changes
      cursor/plugins @ 6e5454d31229, pstack/skills/<name>, MIT (c) Lauren Tan. Typed only (/name).
  grilling                             an interview about a plan, one round of questions at a time
  domain-modeling                      keeps GLOSSARY.md and docs/adr/ as terms and decisions settle
  grill-with-docs                      typed entry point (/grill-with-docs): runs the two above together
      mattpocock/skills @ 6634aff3416b, skills/{productivity,engineering}/<name>, MIT (c) Matt Pocock.

The upstream text is unchanged. Only agents/openai.yaml (Codex metadata) is left out, and each
folder gets its upstream LICENSE. The files travel inside this script as plain text, so the whole
payload can be read below.

Writes 14 new files and a new lock (skills-pstack-mp.lock.json), and edits two files:
VENDORED.md (table rows and project notes) and skills-pack.lock.json (VENDORED.md's hash, so the
first pack's check still passes). Both edits keep a .bak-SKILLS_PSTACK_MP_20261221 copy.
Nothing in backend/, frontend/ or desktop/ is touched: no suite to run, no build, no app release.

  python3 apply_skills_pstack_mp.py              apply (a second run says "already applied")
  python3 apply_skills_pstack_mp.py --verify     the installed files still match the lock
  python3 apply_skills_pstack_mp.py --rollback   remove exactly what this script wrote
  flags: --repo PATH; --force (apply although git status reports changes or cannot run;
         roll back although files were changed since the apply)
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

FENCE = "SKILLS_PSTACK_MP_20261221"
PARENT = "SKILLS_VERCEL_20261120"
SKILLS = ["blast-radius", "create-formal-verification-skill", "maintain-formal-verification-skill",
          "grilling", "domain-modeling", "grill-with-docs"]
UPSTREAM = {"cursor/plugins": "6e5454d3122958dd6a90e7299668a37cf2440ec3",
            "mattpocock/skills": "6634aff3416b6cd9cc6ac825ab68349096ff35eb"}
LOCK_NAME = "skills-pstack-mp.lock.json"
PACK_LOCK = "skills-pack.lock.json"
NOTE = "VENDORED.md"
BAK = ".bak-" + FENCE
IGNORED = {".DS_Store"}

OLD_NOTE_SHA = "b7d4430e2f2e29e68969cc73af60dd9e66df1597143fd872f7845792e2d24193"  # VENDORED.md as SKILLS_VERCEL_20261120 left it
NEW_NOTE_SHA = "c91005d7788c585d77aef49d7fcbd1082a681cd68cab7f12189c8bd9b37b5367"  # VENDORED.md after this script
# Each pair: (text already in VENDORED.md, text put in right after it).
INSERTS = [
    ('and `python3 apply_skills_vercel.py --verify` checks them.\n',
     'pstack and Matt Pocock skills added by `apply_skills_pstack_mp.py` (fence `SKILLS_PSTACK_MP_20261221`, TD-310); their hashes are in `skills-pstack-mp.lock.json`, and `python3 apply_skills_pstack_mp.py --verify` checks them.\n'),
    ('SKILL.md reads it instead of fetching GitHub main |\n',
     '| blast-radius | cursor/plugins | 6e5454d31229 | pstack/skills/blast-radius | MIT (LICENSE in folder, from pstack/LICENSE) | none |\n| create-formal-verification-skill | cursor/plugins | 6e5454d31229 | pstack/skills/create-formal-verification-skill | MIT (LICENSE in folder, from pstack/LICENSE) | none |\n| maintain-formal-verification-skill | cursor/plugins | 6e5454d31229 | pstack/skills/maintain-formal-verification-skill | MIT (LICENSE in folder, from pstack/LICENSE) | none |\n| grilling | mattpocock/skills | 6634aff3416b | skills/productivity/grilling | MIT (LICENSE in folder, from the repo root) | `agents/openai.yaml` (Codex metadata) left out |\n| domain-modeling | mattpocock/skills | 6634aff3416b | skills/engineering/domain-modeling | MIT (LICENSE in folder, from the repo root) | `agents/openai.yaml` (Codex metadata) left out |\n| grill-with-docs | mattpocock/skills | 6634aff3416b | skills/engineering/grill-with-docs | MIT (LICENSE in folder, from the repo root) | `agents/openai.yaml` (Codex metadata) left out |\n'),
    ("tied to that repo's own pipeline or US data APIs).\n",
     '- **blast-radius, create-formal-verification-skill, maintain-formal-verification-skill** (SKILLS_PSTACK_MP_20261221) run only when typed (`/blast-radius` and so on): upstream sets `disable-model-invocation`. They name pstack skills that are not vendored. For `how`, `why` and `arena`, do that step in the session itself; for `unslop`, use `humanizer` if the session lists it; for `/statechart`, read the model checker\'s own output and tell a counterexample as steps in the code\'s words.\n- **blast-radius**: this repo has no pull requests, so "pull the PR and its commits" means the apply script\'s diff (`git diff`, or the scratch clone before and after). Its proof script follows the `verify` skill: through `scripts/run_suites.py` or with a throw-away HOME, never the backend from source with the real HOME, and nothing but a GET to `:47321`.\n- **Formal verification**: TLA+\'s checker (TLC) is a Java program; check `java -version` first and say so if Java is missing. A model check follows the same `verify` rules as any test. Both skills say not to change product code: a property the code breaks goes on the QA Register as a defect, and the model, the generated project skill and any fix ship through an apply script like every other change.\n- **grilling, domain-modeling, grill-with-docs** (SKILLS_PSTACK_MP_20261221): type `/grill-with-docs` for an interview that also writes the docs. `grilling` and `domain-modeling` are not typed-only upstream, so a session may also pick them up when asked to "grill" a plan or to settle a term. `GLOSSARY.md` goes at the repo root and decision records in `docs/adr/` (neither exists before the first use). `REPO_MAP.md` stays the map from a strategy\'s codename to its files; the glossary only defines words.\n- **Not vendored from these sources** (SKILLS_PSTACK_MP_20261221): pstack `poteto-mode` and its playbooks (built on pull requests, stacks and CI), `statechart`, `arena`, `interrogate` and the principle skills (covered by skills already here); Matt Pocock\'s `tdd`, `diagnosing-bugs` and `code-review` (duplicates of skills already here) and his spec / ticket / triage skills (they need an issue tracker; the QA Register does that job). gstack was reviewed and skipped: it is built on pull requests, installs global hooks, and its second-model review sends code to another provider by default.\n'),
]
# sha256 of every file written, as in skills-pstack-mp.lock.json.
SHA = {
    "blast-radius/LICENSE": "bc957ca6bee02792566a1a028d105e02e247c6e77cf057061674273da77b200e",
    "blast-radius/SKILL.md": "4248d03e22365207d2e5f90c9542720f80a88a6b42fd542ef88dde3cf9f9223f",
    "create-formal-verification-skill/LICENSE": "bc957ca6bee02792566a1a028d105e02e247c6e77cf057061674273da77b200e",
    "create-formal-verification-skill/SKILL.md": "30ef0ac27612ecd16fdc081112113221d673053cef3f8603db11932193861211",
    "domain-modeling/ADR-FORMAT.md": "76f8be226ec34c6dbc298f6cdecade75f012b30001ff13cf0ca3a620761656b4",
    "domain-modeling/GLOSSARY-FORMAT.md": "479bb4d9cae0ef5cca8fa23ffb5ed5b1b93b41490878315551ceb0c727146cb6",
    "domain-modeling/LICENSE": "0e7ac423bf2c6e223b7c5b156f8cf72da49d748e56a1641402c31f22ad07dbb5",
    "domain-modeling/SKILL.md": "d0ad21ef16c6d77ef309b24916c4a0fa38f54fed61b9ec07d31e6f26ac967092",
    "grill-with-docs/LICENSE": "0e7ac423bf2c6e223b7c5b156f8cf72da49d748e56a1641402c31f22ad07dbb5",
    "grill-with-docs/SKILL.md": "7de372c13488f1ee96cc11cd8907b56b6809cc93eef776eeddd37de6b6cbe3fe",
    "grilling/LICENSE": "0e7ac423bf2c6e223b7c5b156f8cf72da49d748e56a1641402c31f22ad07dbb5",
    "grilling/SKILL.md": "f0596f6b01bf15857a2f237f1243cb70e38663d6bf44f13955c83fb0263ca5bb",
    "maintain-formal-verification-skill/LICENSE": "bc957ca6bee02792566a1a028d105e02e247c6e77cf057061674273da77b200e",
    "maintain-formal-verification-skill/SKILL.md": "0c96f54293542d3818b68754562b338073958781a9684454611dca37592e2d2c",
}
# The files themselves, unchanged from upstream (non-ASCII characters are written as \u escapes).
FILES = {
    "blast-radius/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Lauren Tan\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "blast-radius/SKILL.md":
        '---\nname: blast-radius\ndescription: "Find what a change could break somewhere else before it ships, beyond the diff, and prove the one fact it\'s safe because of by running real code instead of writing it up. Use for \'blast radius of X\', \'what could this break\', or reviewing a small diff you don\'t trust."\ndisable-model-invocation: true\n---\n\n# Blast radius\n\nFind what a change breaks somewhere else, before it ships. Use for "blast radius of X", "what could this break", or reviewing a small diff you don\'t trust yet.\n\nCompanion to `how` and `why`. `how` tells you what the code does. `why` tells you why it\'s shaped that way. Blast radius tells you what it breaks somewhere else.\n\nListing the callers is not the job. The agent can grep those in a second. The job is the breakage grep won\'t show you.\n\n## Don\'t trust your own writeup\n\nA blast-radius writeup that sounds right is worthless. It reads as convincing whether or not it\'s true. So don\'t hand back the writeup. Find the one or two facts the whole thing depends on and prove them by running code.\n\n### How sure are you\n\nFor each fact the change\'s safety depends on, get it as far down this list as is cheap, and say where it stopped.\n\n1. You said so. Worthless on its own.\n2. You pointed at the line. A real `file:line`, or the library\'s own source.\n3. You showed the bad case can\'t happen. You walked the failure step by step and it doesn\'t reach.\n4. You ran it. A script or test that calls the real code and fails loud if you\'re wrong.\n5. You reproduced it in the running app.\n\nStep 4 is usually one small script that imports the same library the app ships and calls the exact function you\'re worried about.\n\n## Steps\n\n1. Read the change. The diff, the symbols it adds, changes, and deletes, and what it now does differently, including the part the diff doesn\'t spell out. Pull the PR and its commits.\n2. Find the one fact it\'s safe because of. Most changes that look risky are safe because of a single fact, like "this call only drops already-dead cache entries and does nothing else". Find that fact. If it holds, most risky cases are cleared at once. Spend your time here, not on a long list of maybes.\n3. Look where grep stops. Read the source of the library you call, and check its pinned version and any local patch. Work out when things run: microtasks, unmount and teardown, Solid versus React. Follow what a symbol search misses: the JSON an API returns, a DB column, a wire format, another language reading the same bytes, a feature flag, code three hops downstream.\n4. Be honest about each risk. Give it a real chance of happening and a real cost if it does. Keep the risks you confirmed. List the ones you checked and cleared separately. Cite a real `file:line`, a search that finds nothing is still an answer, and never make up a caller or an API.\n5. Prove the one fact. Write a script or test that runs the real code, run it, and paste what happened.\n6. For a big or wide change, run it as an `arena`. Ask more than one model the same question and merge the answers. Different models catch different real bugs.\n\n## What to hand back\n\n- **What it does.** What changed, including the part that isn\'t obvious.\n- **The one fact it\'s safe because of.** State it, say which step you got it to, and show the proof. If you couldn\'t prove it, write unproven.\n- **Risks.** Each names how it breaks, the `file:line`, how likely and how bad, and how to check. Paste the proof for the ones that matter.\n- **Cleared.** What you checked and why it\'s fine.\n- **Before you merge.** The cheapest test or repro that catches the real bug, including the script you wrote.\n\nWrite it through `unslop`, cite real code, and strip anything private before it goes anywhere public.\n\n**Reply:** the writeup above, with the one safety fact either proven or marked unproven.\n',
    "create-formal-verification-skill/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Lauren Tan\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "create-formal-verification-skill/SKILL.md":
        '---\nname: create-formal-verification-skill\ndescription: "Generate a project-local skill that formally verifies the code where a bug costs the most and tests reach the least, in any language, with whichever verification tool fits. Use for /create-formal-verification-skill, \\"model-check this race\\", \\"prove this invariant\\", or when concurrency, retries, state machines, parsers, or unsafe code need more than tests."\ndisable-model-invocation: true\n---\n\n# Create a formal verification skill\n\nA test checks the cases that someone thought to write. Formal verification checks every case in a stated scope: every order of steps in a model, every input up to a bound, or every input. This skill finds the part of the repo where that matters most, verifies one property of it, and leaves a project-local skill that lets the next agent check a change against that property. Write that skill for an agent who reads it cold, mid-change, and has never seen your work. The user must be able to trust the result and act on it without learning the verification language.\n\n## Choose the target from the code\n\nAnswer from the codebase, and ask the user only what you cannot observe. If the user named an area or a bug, start there.\n\nA good target is a promise the code makes, where a break harms users and tests rarely reach the case that breaks it. Choose the strongest such target in the repo, not the one that is easiest to verify.\n\n## Let the question choose the tool\n\nPick the tool that answers the question at the lowest cost: a model checker, a proof assistant, an SMT-backed verifier, or another tool. Whether events can happen in a bad order usually suits a model checker over a small model of the design, and TLA+ is the default for that in any language. Whether the code itself behaves for every input, as with memory safety, overflow, or a data-structure invariant, usually suits a verifier that runs on the code. If no verifier runs on this language, say so, and test the real code with generated inputs, not a hand model of the function. A property that must hold at every size, where a bound is not enough, can need a proof. Prefer a tool that the repo\'s developers can install and run, and tell the user why you chose it.\n\n## What makes it good\n\n- **True to the code.** Every part of the model or proof points to code that a reviewer can open. What the verification treats as one indivisible step is one indivisible step in the code. Names come from this repo.\n- **Able to fail.** A check that you have never seen fail proves nothing. Show each property failing on a broken variant of the code it guards, such as a removed check or a reordered step.\n- **Findings stay findings.** When the current code breaks the property, report it with the counterexample in the code\'s terms. Do not weaken the property or the model until it passes, and do not change product code unless the user asks.\n- **Honest about scope.** Say what is verified, under which bounds and assumptions, and what is left out. A pass covers the model or the bound, not the whole system.\n- **Readable without the tool.** State the property and the harm in one plain sentence each. Tell a counterexample as a short sequence of steps in the code\'s words.\n- **Cheap to rerun.** One command, a reproducible tool version, and a run short enough that the next agent will use it on every relevant change.\n- **Kept in step with the code.** Record which files and functions each check covers, and the commit at which you last confirmed that the verification describes them. When the covered code changes after that commit, the next agent can see that the verification needs another look.\n\n## Generate the verify skill\n\nWrite a project-local skill with frontmatter that names the area and says when to use it. Without frontmatter, the skill never registers. From the skill alone, the next agent must be able to tell whether a change touches the verified code, run the check, tell a real bug from a modeling error, and update the verification when a change is intended. Put the coverage record and the sync commit in the skill, and tell the next agent to move the sync commit forward only after it confirms that the verification describes the code at the new commit. Use this repo\'s real commands, paths, and nouns, and leave no placeholders.\n\nIf the check is a TLA+ model, tell the next agent to read every result with the pstack [`/statechart`](../statechart/SKILL.md) skill. It shows each invariant violation the checker finds as its shortest path in plain words. When the check passes, `/statechart` draws a chart of how the system moves between states. Refer to `/statechart` by name. Its commands, options, and file paths change between releases and machines, so copy none of them into the generated skill or its scripts.\n\n## Prove it before you hand off\n\nFollow the generated skill once, as the next agent would, on a scratch change that breaks the property in the real code. It must catch the break. Then drop the scratch change and confirm that the check is back where it started: passing, or failing only on the findings you will report. A verify skill that was never run is a draft. If the skill misses the break or a step does not run, fix the skill or the verification, not the scratch change.\n\n## Hand off\n\nTell the user what you verified, which tool you used and why, the bounds, what the check found in plain words, how to run it, and what it does not cover. Suggest a second target only if you found a close one. Point the user at `/maintain-formal-verification-skill` for bringing the verification back in line after changes that did not recheck it.\n',
    "domain-modeling/ADR-FORMAT.md":
        '# ADR Format\n\nADRs live in `docs/adr/` and use sequential numbering: `0001-slug.md`, `0002-slug.md`, etc.\n\nCreate the `docs/adr/` directory lazily: only when the first ADR is needed.\n\n## Template\n\n```md\n# {Short title of the decision}\n\n{1-3 sentences: what\'s the context, what did we decide, and why.}\n```\n\nThat\'s it. An ADR can be a single paragraph. The value is in recording *that* a decision was made and *why*, not in filling out sections.\n\n## Optional sections\n\nOnly include these when they add genuine value. Most ADRs won\'t need them.\n\n- **Considered Options**: only when the rejected alternatives are worth remembering\n- **Consequences**: only when non-obvious downstream effects need to be called out\n\n## When a decision changes\n\nThe code says _what_ the app does, and stays the source of truth for it. An ADR adds _why_. When the code moves on from an ADR, write a new ADR for the new decision, list the old approach in its Considered Options ("we did this, and dropped it, because..."), and delete the old ADR. Git keeps it. Also delete any ADR that fails the bar below.\n\n## Numbering\n\nScan `docs/adr/` for the highest existing number and increment by one.\n\n## When to offer an ADR\n\nAll three of these must be true:\n\n1. **Hard to reverse**: the cost of changing your mind later is meaningful\n2. **Surprising without context**: a future reader will look at the code and wonder "why on earth did they do it this way?"\n3. **The result of a real trade-off**: there were genuine alternatives and you picked one for specific reasons\n\nIf a decision is easy to reverse, skip it: you\'ll just reverse it. If it\'s not surprising, nobody will wonder why. If there was no real alternative, there\'s nothing to record beyond "we did the obvious thing."\n\n### What qualifies\n\n- **Architectural shape.** "We\'re using a monorepo." "The write model is event-sourced, the read model is projected into Postgres."\n- **Integration patterns between contexts.** "Ordering and Billing communicate via domain events, not synchronous HTTP."\n- **Technology choices that carry lock-in.** Database, message bus, auth provider, deployment target. Not every library: just the ones that would take a quarter to swap out.\n- **Boundary and scope decisions.** "Customer data is owned by the Customer context; other contexts reference it by ID only." The explicit no-s are as valuable as the yes-s.\n- **Deliberate deviations from the obvious path.** "We\'re using manual SQL instead of an ORM because X." Anything where a reasonable reader would assume the opposite. These stop the next engineer from "fixing" something that was deliberate.\n- **Constraints not visible in the code.** "We can\'t use AWS because of compliance requirements." "Response times must be under 200ms because of the partner API contract."\n- **Rejected alternatives when the rejection is non-obvious.** If you considered GraphQL and picked REST for subtle reasons, record it; otherwise someone will suggest GraphQL again in six months.\n',
    "domain-modeling/GLOSSARY-FORMAT.md":
        "# GLOSSARY.md Format\n\n## Structure\n\n```md\n# {Context Name}\n\n{One or two sentence description of what this context is and why it exists.}\n\n## Language\n\n**Order**:\n{A one or two sentence description of the term}\n_Avoid_: Purchase, transaction\n\n**Invoice**:\nA request for payment for an **Order**, sent to its **Customer** after delivery.\n_Avoid_: Bill, payment request\n\n**Customer**:\nA person or organization that places an **Order**.\n_Avoid_: Client, buyer, account\n```\n\n## Rules\n\n- **Be opinionated.** When multiple words exist for the same concept, pick the best one and list the others under `_Avoid_`.\n- **Keep definitions tight.** One or two sentences max. Define what it IS, not what it does.\n- **Bold other glossary terms inside a definition.** When a definition mentions another term, write it as `**Order**`, and let the sentence around it say how the two relate.\n- **Only include terms specific to this project's context.** General programming concepts (timeouts, error types, utility patterns) don't belong even if the project uses them extensively. Before adding a term, ask: is this a concept unique to this context, or a general programming concept? Only the former belongs.\n- **Group terms under subheadings** when natural clusters emerge. If all terms belong to a single cohesive area, a flat list is fine.\n\n## Single vs multi-context repos\n\n**Single context (most repos):** One `GLOSSARY.md` at the repo root.\n\n**Multiple contexts:** A `GLOSSARY-MAP.md` at the repo root lists the contexts, where they live, and how they relate to each other:\n\n```md\n# Glossary Map\n\n## Contexts\n\n- [Ordering](./src/ordering/GLOSSARY.md): receives and tracks customer orders\n- [Billing](./src/billing/GLOSSARY.md): generates invoices and processes payments\n- [Fulfillment](./src/fulfillment/GLOSSARY.md): manages warehouse picking and shipping\n\n## Relationships\n\n- **Ordering \u2192 Fulfillment**: Ordering emits `OrderPlaced` events; Fulfillment consumes them to start picking\n- **Fulfillment \u2192 Billing**: Fulfillment emits `ShipmentDispatched` events; Billing consumes them to generate invoices\n- **Ordering \u2194 Billing**: Shared types for `CustomerId` and `Money`\n```\n\nThe skill infers which structure applies:\n\n- If `GLOSSARY-MAP.md` exists, read it to find contexts\n- If only a root `GLOSSARY.md` exists, single context\n- If neither exists, create a root `GLOSSARY.md` lazily when the first term is resolved\n\nWhen multiple contexts exist, infer which one the current topic relates to. If unclear, ask.\n",
    "domain-modeling/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Matt Pocock\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "domain-modeling/SKILL.md":
        '---\nname: domain-modeling\ndescription: Build and sharpen a project\'s domain model. Use when discussing codebase terminology, writing or editing a GLOSSARY.md, or recording or editing an ADR.\n---\n\n# Domain Modeling\n\nActively build and sharpen the project\'s domain model as you design. This is the *active* discipline: challenging terms, inventing edge-case scenarios, and writing the glossary and decisions down the moment they crystallise. (Merely *reading* `GLOSSARY.md` for vocabulary is not this skill: that\'s a one-line habit any skill can do. This skill is for when you\'re changing the model, not just consuming it.)\n\n## File structure\n\nMost repos have a single [bounded context](https://martinfowler.com/bliki/BoundedContext.html), in the DDD sense:\n\n```\n/\n\u251c\u2500\u2500 GLOSSARY.md\n\u251c\u2500\u2500 docs/\n\u2502   \u2514\u2500\u2500 adr/\n\u2502       \u251c\u2500\u2500 0001-event-sourced-orders.md\n\u2502       \u2514\u2500\u2500 0002-postgres-for-write-model.md\n\u2514\u2500\u2500 src/\n```\n\nIf a `GLOSSARY-MAP.md` exists at the root, the repo has multiple contexts. The map points to where each one lives:\n\n```\n/\n\u251c\u2500\u2500 GLOSSARY-MAP.md\n\u251c\u2500\u2500 docs/\n\u2502   \u2514\u2500\u2500 adr/                          \u2190 system-wide decisions\n\u251c\u2500\u2500 src/\n\u2502   \u251c\u2500\u2500 ordering/\n\u2502   \u2502   \u251c\u2500\u2500 GLOSSARY.md\n\u2502   \u2502   \u2514\u2500\u2500 docs/adr/                 \u2190 context-specific decisions\n\u2502   \u2514\u2500\u2500 billing/\n\u2502       \u251c\u2500\u2500 GLOSSARY.md\n\u2502       \u2514\u2500\u2500 docs/adr/\n```\n\nCreate files lazily: only when you have something to write. If no `GLOSSARY.md` exists, create one when the first term is resolved. If no `docs/adr/` exists, create it when the first ADR is needed.\n\n## During the session\n\n### Challenge against the glossary\n\nWhen the user uses a term that conflicts with the existing language in `GLOSSARY.md`, call it out immediately. "Your glossary defines \'cancellation\' as X, but you seem to mean Y. Which is it?"\n\n### Sharpen fuzzy language\n\nWhen the user uses vague or overloaded terms, propose a precise canonical term. "You\'re saying \'account\': do you mean the Customer or the User? Those are different things."\n\n### Discuss concrete scenarios\n\nWhen domain relationships are being discussed, stress-test them with specific scenarios. Invent scenarios that probe edge cases and force the user to be precise about the boundaries between concepts.\n\n### Cross-reference with code\n\nWhen the user states how something works, check whether the code agrees. If you find a contradiction, surface it: "Your code cancels entire Orders, but you just said partial cancellation is possible. Which is right?"\n\n### Update GLOSSARY.md inline\n\nWhen a term is resolved, update `GLOSSARY.md` right there. Don\'t batch these up: capture them as they happen. Use the format in [GLOSSARY-FORMAT.md](./GLOSSARY-FORMAT.md).\n\n`GLOSSARY.md` should be totally devoid of implementation details. Do not treat `GLOSSARY.md` as a spec, a scratch pad, or a repository for implementation decisions. It is a glossary and nothing else.\n\n### Offer ADRs sparingly\n\nOnly offer to create an ADR when all three are true:\n\n1. **Hard to reverse**: the cost of changing your mind later is meaningful\n2. **Surprising without context**: a future reader will wonder "why did they do it this way?"\n3. **The result of a real trade-off**: there were genuine alternatives and you picked one for specific reasons\n\nIf any of the three is missing, skip the ADR. Use the format in [ADR-FORMAT.md](./ADR-FORMAT.md).\n',
    "grill-with-docs/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Matt Pocock\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "grill-with-docs/SKILL.md":
        '---\nname: grill-with-docs\ndescription: A relentless interview to sharpen a plan or design, which also creates docs (ADR\'s and glossary) as we go.\ndisable-model-invocation: true\n---\n\nCall the Skill tool twice, for "grilling" and "domain-modeling".\n',
    "grilling/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Matt Pocock\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "grilling/SKILL.md":
        '---\nname: grilling\ndescription: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any \'grill\' trigger phrases.\n---\n\nInterview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.\n\nWork the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask _now_ without guessing at answers you haven\'t heard yet. Ask the whole frontier in one round: number each question and give your recommended answer. Then wait for the user\'s answers before the next round.\n\nFormat a round like so:\n\n```\n\u2753 **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>\n\n\u27a1\ufe0f <your recommended answer>\n\n---\n\n\u2753 **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>\n\n\u27a1\ufe0f <your recommended answer>\n```\n\nWord each question so "yes" accepts your recommended answer.\n\nEach round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.\n\nFinding _facts_ is your job, never the user\'s. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent with a fresh context window to find it; don\'t ask the user for anything you could look up yourself. The _decisions_ are the user\'s: put each to them and wait.\n\nThe session is done when the frontier is empty: every branch of the design tree visited, every fact looked up, nothing left silently assumed. Do not act on it until the user confirms you have reached a shared understanding.\n',
    "maintain-formal-verification-skill/LICENSE":
        'MIT License\n\nCopyright (c) 2026 Lauren Tan\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n',
    "maintain-formal-verification-skill/SKILL.md":
        '---\nname: maintain-formal-verification-skill\ndescription: "Bring a project\'s formal verification back in line with the code after the code changes: find the commits that touched verified code, update the model, harness, or properties to describe the code as it is now, rerun, and say whether each failure is drift in the verification or a bug in the code. Use for /maintain-formal-verification-skill, \\"is the model still true to the code\\", or after merges and refactors that touched verified code without rechecking it."\ndisable-model-invocation: true\n---\n\n# Maintain a formal verification skill\n\nA formal check proves a property of what it describes. When the code changes and the verification does not, the check can keep passing while it describes code that no longer exists. That pass is the dangerous case, because it looks like a proof. This skill is the upkeep loop for a verify skill that `/create-formal-verification-skill` generated, or for any project-local skill that runs a model checker, prover, or code-level verifier against named code. The project-local skill handles a change that an agent makes while it uses that skill. This skill handles the changes that skipped it: merges, edits made without the skill, and drift that builds up across many commits.\n\n## Outcomes\n\nGive each check one outcome, and say which:\n\n- **in sync**: no change since the last sync alters what the check describes, and the check passes.\n- **updated**: the code changed, the verification now describes the new code, and the check passes.\n- **bug**: the verification describes the current code, and the code breaks the property. This is a finding about the code. It is not drift.\n- **blocked**: the check could not be brought back in line or could not run. Say exactly why.\n\nA check can be both updated and bug: the update makes the verification describe the code again, and then the property fails on it.\n\n## Edit scope\n\nEdit only the verification: models, harnesses, property files, and the verify skill itself. Never edit product code during a run, unless the user asks you to. When a property fails on the current code, do not weaken the property or the model to make it pass. Report the failure.\n\n## Pass\n\n1. **Find the checks.** A verify skill has no fixed name, so find it by what it does: a project skill that runs a model checker, a prover, or another verifier against named code. Read each one you find, or the one the user named. For each check, collect the property, the code it covers, the bounds and assumptions, the command that runs it, and the commit where it was last confirmed to describe the code. If no verify skill exists, stop and point at `/create-formal-verification-skill`. If the skill does not record a sync commit, use the last commit that changed the verification files, and say that you did.\n\n2. **Run it as it is.** Run each check once before you change anything, and record the result. A pass here does not tell you that the code is correct. It tells you that the old description still holds. A failure here can be drift or a bug. Do not decide which until step 5.\n\n3. **Read every change to covered code.** Diff the covered files from the sync commit to the current commit, and read each commit message. Also look for code that moved: a covered function that is renamed, split, or moved to another file is still covered code. Also look for new code that touches the state that a check guards, such as a new function that writes the same fields. For each change, decide which of these it is:\n   - **No effect.** The change does not alter anything the verification describes, such as formatting, comments, or code paths that the verification does not cover. Check this against the model or harness, not against the commit message.\n   - **The verification no longer describes the code.** A step that was one indivisible action is now two, a branch was added or removed, a check moved, a new path reaches the guarded state, or a value now has a different range. The model or harness must change.\n   - **The promise changed on purpose.** The change alters what the code promises, and evidence in the change says that this is intended: the doc comment, the tests, the changelog, or the commit message. The property must change, and you must cite that evidence.\n   - **The promise may be broken.** The code changed, and no evidence says that the promise changed. Treat a failure that follows as a bug candidate.\n\n4. **Update from the code, not from the result.** Change the model or harness so that each changed part again points to code that a reviewer can open, and keep one indivisible step in the code as one step in the verification. Write the update from the code before you rerun, and do not shape it by what makes the check pass. Change a property only for a promise that changed on purpose. Write down the old wording, the new wording, and the evidence. Keep the bounds unless the change makes them wrong. If you must reduce a bound, say so in the report.\n\n5. **Rerun and judge each result.**\n   - **Pass:** the check can now pass on a description that has lost the ability to fail. Break the new code the way the property guards against, such as removing a new check or reordering a new step, and confirm that the check catches it. Then drop the break.\n   - **Fail:** replay the counterexample against the real code, step by step. If a step cannot happen in the code, the verification is wrong. Fix the verification, and say what was wrong. If every step can happen, it is a bug. Name the commit that introduced it, tell the counterexample as a sequence of steps in the code\'s own words, and state the harm in one sentence. If a cheap test or reproduction against the real code shows the bug, add it to the report as evidence. Do not commit it to the product code.\n\n6. **Update the verify skill.** Update the code that each check covers, the commands, the bounds, the assumptions, and the sync commit. Set the sync commit to the commit that you checked. Do not move the sync commit for a blocked check, and say so in the report. Then follow the verify skill once as the next agent would, so that you know its steps still run.\n\n## Report\n\nTell the user, for each check:\n\n- the outcome, and the commits that you read;\n- what changed in the verification and why, with a short reason for each change: the code changed shape, or the promise changed on purpose (with the evidence);\n- the rerun result, and the break that you used to show the updated check can still fail;\n- each bug, in plain words: the counterexample as steps in the code\'s words, the harm, and the commit that introduced it;\n- what the verification still does not cover, including new code that it should cover and does not.\n\nSay outright which failures were drift in the verification and which were bugs in the code. For a check that passed before you updated it and fails after, say that the old pass was on a stale description.\n\nPut the verification updates in a change of their own, separate from any product fix.\n',
}


def die(msg):
    print("x " + msg)
    sys.exit(1)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def wr(p, b):
    with open(p, "wb") as f:
        f.write(b)


def lock_bytes():
    lock = {"fence": FENCE, "parent": PARENT, "upstream": UPSTREAM, "skills": sorted(SKILLS),
            "files": {k: SHA[k] for k in sorted(SHA)}}
    return (json.dumps(lock, indent=1) + "\n").encode("utf-8")


def check_payload():
    """The files inside this script are the ones that were reviewed, and each folder is a skill."""
    if sorted(FILES) != sorted(SHA):
        die("payload and its hash list differ: the script was altered")
    for rel, text in FILES.items():
        if sha(text.encode("utf-8")) != SHA[rel]:
            die(f"payload checksum mismatch for {rel}: the script was altered")
        if rel.split("/")[0] not in SKILLS:
            die(f"payload file outside the six skill folders: {rel}")
    for s in SKILLS:
        md = FILES.get(s + "/SKILL.md")
        if md is None or not md.startswith("---\n") or "\n---" not in md[4:]:
            die(f"{s}: SKILL.md missing or without frontmatter")
        front = md[4:md.index("\n---", 4)].splitlines()
        if [ln.split(":", 1)[1].strip().strip('"') for ln in front if ln.startswith("name:")] != [s]:
            die(f"{s}: the frontmatter name is not {s!r}")
        if not any(ln.startswith("description:") for ln in front):
            die(f"{s}: the frontmatter has no description")
        if s + "/LICENSE" not in FILES:
            die(f"{s}: LICENSE missing")


def new_note(old_text):
    """VENDORED.md with this fence's line, table rows and notes put in after their anchors."""
    out = old_text
    for anchor, addition in INSERTS:
        if out.count(anchor) != 1:
            die(f"{NOTE}: the place for an insert was not found exactly once (nothing was changed)")
        out = out.replace(anchor, anchor + addition, 1)
    return out


def old_note(new_text):
    """The reverse of new_note. None if an insert is no longer there as written."""
    out = new_text
    for anchor, addition in reversed(INSERTS):
        if out.count(anchor + addition) != 1:
            return None
        out = out.replace(anchor + addition, anchor, 1)
    return out


def extras(sk):
    out = []
    for s in SKILLS:
        for root, _dirs, names in os.walk(os.path.join(sk, s)):
            for n in names:
                rel = os.path.relpath(os.path.join(root, n), sk).replace(os.sep, "/")
                if rel not in FILES and n not in IGNORED:
                    out.append(rel)
    return sorted(out)


def verify(sk):
    bad = []
    for rel in sorted(FILES):
        p = os.path.join(sk, rel)
        if not os.path.isfile(p):
            bad.append("missing " + rel)
        elif sha(rd(p)) != SHA[rel]:
            bad.append("changed " + rel)
    bad += ["extra " + rel for rel in extras(sk)]
    lp = os.path.join(sk, LOCK_NAME)
    if not os.path.isfile(lp):
        bad.append("missing " + LOCK_NAME)
    elif rd(lp) != lock_bytes():
        bad.append("changed " + LOCK_NAME)
    note = rd(os.path.join(sk, NOTE))
    if FENCE.encode() not in note:
        bad.append(f"{NOTE} does not carry {FENCE}")
    pack = os.path.join(sk, PACK_LOCK)
    if not os.path.isfile(pack) or sha(note).encode() not in rd(pack):
        bad.append(f"{PACK_LOCK} does not carry {NOTE}'s hash")
    return bad


def git_changes(repo, rels):
    """Lines of `git status --porcelain` for the targets; None if git cannot say."""
    try:
        r = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def apply(repo, sk, force):
    note_p, pack_p = os.path.join(sk, NOTE), os.path.join(sk, PACK_LOCK)
    note_b = rd(note_p)
    note_t = note_b.decode("utf-8")
    if FENCE in note_t:
        bad = verify(sk)
        if not bad:
            print("ok already applied")
            return
        die(f"{FENCE} is in {NOTE} but the files do not match:\n    " + "\n    ".join(bad[:12])
            + "\n  (nothing was changed; --rollback --force removes what this script wrote)")
    if PARENT not in note_t:
        die(f"parent fence {PARENT} missing in .claude/skills/{NOTE}")
    if sha(note_b) != OLD_NOTE_SHA:
        die(f".claude/skills/{NOTE} is not the version this script was built on (nothing was changed)")
    if not os.path.isfile(pack_p):
        die(f".claude/skills/{PACK_LOCK} missing")
    pack_b = rd(pack_p)
    if pack_b.count(OLD_NOTE_SHA.encode()) != 1:
        die(f".claude/skills/{PACK_LOCK} does not carry {NOTE}'s hash exactly once (nothing was changed)")
    clash = [n for n in SKILLS + [LOCK_NAME, NOTE + BAK, PACK_LOCK + BAK] if os.path.exists(os.path.join(sk, n))]
    if clash:
        die("already in .claude/skills: " + ", ".join(clash)
            + " (nothing was changed; run --rollback, or move them away first)")
    rels = [".claude/skills/" + n for n in [NOTE, PACK_LOCK, LOCK_NAME] + SKILLS]
    dirty = git_changes(repo, rels)
    if dirty is None and not force:
        die("git status could not be read for the targets (nothing was changed; --force skips this check)")
    if dirty and not force:
        die("uncommitted changes on the targets (nothing was changed; commit them first, or --force):\n    "
            + "\n    ".join(dirty[:12]))
    new_b = new_note(note_t).encode("utf-8")
    if sha(new_b) != NEW_NOTE_SHA:
        die("the new VENDORED.md does not match its checksum: the script was altered")
    new_pack = pack_b.replace(OLD_NOTE_SHA.encode(), NEW_NOTE_SHA.encode())
    made_files, made_dirs = [], []
    try:
        for n in (NOTE, PACK_LOCK):
            shutil.copy2(os.path.join(sk, n), os.path.join(sk, n + BAK))
            made_files.append(os.path.join(sk, n + BAK))
        for rel in sorted(FILES):
            p = os.path.join(sk, rel)
            d = os.path.dirname(p)
            while not os.path.isdir(d):  # record each new folder, innermost first
                top = d
                while not os.path.isdir(os.path.dirname(top)):
                    top = os.path.dirname(top)
                os.mkdir(top)
                made_dirs.append(top)
            made_files.append(p)
            wr(p, FILES[rel].encode("utf-8"))
        made_files.append(os.path.join(sk, LOCK_NAME))
        wr(os.path.join(sk, LOCK_NAME), lock_bytes())
        wr(pack_p, new_pack)
        wr(note_p, new_b)  # the fence lands last
    except BaseException as e:
        wr(note_p, note_b)
        wr(pack_p, pack_b)
        for p in made_files:
            if os.path.exists(p):
                os.remove(p)
        for d in reversed(made_dirs):
            if os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
        die(f"write failed ({e!r}) - everything restored")
    bad = verify(sk)
    if bad:
        die("check after the apply failed (run --rollback):\n    " + "\n    ".join(bad[:12]))
    print(f"  wrote {len(FILES)} files in {len(SKILLS)} skill folders, and {LOCK_NAME}")
    print(f"  edited {NOTE} and {PACK_LOCK} (copies kept as *{BAK})")
    print(f"ok {FENCE} applied. Commit .claude/skills and this script. New Claude Code sessions list the "
          "six skills. No app release.")


def rollback(sk, force):
    note_p, pack_p = os.path.join(sk, NOTE), os.path.join(sk, PACK_LOCK)
    lock_p = os.path.join(sk, LOCK_NAME)
    note_b = rd(note_p)
    changed = []
    for rel in sorted(FILES):
        p = os.path.join(sk, rel)
        if os.path.isfile(p) and sha(rd(p)) != SHA[rel]:
            changed.append("changed " + rel)
    changed += ["extra " + rel for rel in extras(sk)]
    if os.path.isfile(lock_p) and rd(lock_p) != lock_bytes():
        changed.append("changed " + LOCK_NAME)
    restored = None  # VENDORED.md as it was before this fence, when this fence is in it
    if FENCE.encode() in note_b:
        back = old_note(note_b.decode("utf-8"))
        if back is None:
            die(f"{NOTE} was edited where this script wrote; take this fence's lines out by hand "
                "(nothing was changed)")
        restored = back.encode("utf-8")
        if sha(note_b) != NEW_NOTE_SHA:
            changed.append(f"changed {NOTE} (a later change? roll that back first)")
    if changed and not force:
        die("changed since the apply, not removing (nothing was changed; --force removes anyway, "
            "leaving extra files):\n    " + "\n    ".join(changed[:12]))
    n = 0
    target = note_b if restored is None else restored  # VENDORED.md as it will stand
    if os.path.isfile(pack_p):
        pack_b = rd(pack_p)
        for h in (sha(note_b), NEW_NOTE_SHA):  # the pack lock follows VENDORED.md back
            if h != sha(target) and h.encode() in pack_b:
                wr(pack_p, pack_b.replace(h.encode(), sha(target).encode()))
                n += 1
                break
    if restored is not None:
        wr(note_p, restored)
        n += 1
    for rel in sorted(FILES):
        p = os.path.join(sk, rel)
        if os.path.isfile(p):
            os.remove(p)
            n += 1
    for s in SKILLS:
        top = os.path.join(sk, s)
        for root, _dirs, names in os.walk(top, topdown=False):
            for nm in names:
                if nm in IGNORED:
                    os.remove(os.path.join(root, nm))
            if not os.listdir(root):
                os.rmdir(root)
    if os.path.isfile(lock_p):
        os.remove(lock_p)
        n += 1
    for nm in (NOTE + BAK, PACK_LOCK + BAK):
        if os.path.isfile(os.path.join(sk, nm)):
            os.remove(os.path.join(sk, nm))
    print(f"rolled back {n} file(s)")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description=f"{FENCE}: vendor six agent skills "
                                 "into .claude/skills (pstack and mattpocock/skills, pinned).")
    ap.add_argument("--repo", help="repo root (default: the current folder)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--rollback", action="store_true", help="remove exactly what this script wrote")
    g.add_argument("--verify", action="store_true", help="check the installed files against the lock")
    ap.add_argument("--force", action="store_true", help="see the top of the script")
    a = ap.parse_args()  # an unknown flag: usage, exit 2, nothing changed
    repo = os.path.abspath(a.repo or os.getcwd())
    sk = os.path.join(repo, ".claude", "skills")
    if not os.path.isdir(os.path.join(repo, "backend", "app")) or not os.path.isfile(os.path.join(sk, NOTE)):
        die("not the scalp-app repo (backend/app and .claude/skills/VENDORED.md expected); "
            "cd to the repo root or pass --repo")
    check_payload()
    if a.verify:
        bad = verify(sk)
        print("ok all files match the lock" if not bad else "x " + "\n  ".join(bad))
        sys.exit(1 if bad else 0)
    if a.rollback:
        rollback(sk, a.force)
    else:
        apply(repo, sk, a.force)


if __name__ == "__main__":
    main()
