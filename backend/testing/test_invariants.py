"""Cross-cutting rules about the shape of the backend package.

These are deliberately built on ``ast`` rather than on real imports: they need
no third-party package to run, they cover modules that would fail to import for
unrelated reasons, and they see a cycle that lazy importing would hide.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent


def _module_name(path: Path) -> str:
    """backend/util/constants.py -> backend.util.constants"""
    rel = path.relative_to(REPO_ROOT).with_suffix("")
    return ".".join(rel.parts)


def _source_files() -> dict:
    """Every module under backend/, excluding the suite itself."""
    return {
        _module_name(p): p
        for p in sorted(BACKEND.rglob("*.py"))
        if "testing" not in p.relative_to(BACKEND).parts
    }


MODULES = _source_files()


def _internal_imports(path: Path, known: set) -> set:
    """Names of backend.* modules this file imports, at any nesting depth."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("backend."):
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module or not node.module.startswith("backend"):
                continue
            for alias in node.names:
                # `from backend.util import constants` imports a module;
                # `from backend.util.constants import X` imports a name.
                candidate = f"{node.module}.{alias.name}"
                found.add(candidate if candidate in known else node.module)
    return {f for f in found if f in known}


def _graph() -> dict:
    known = set(MODULES)
    return {name: _internal_imports(path, known) for name, path in MODULES.items()}


def test_every_module_parses():
    """A syntax error anywhere fails here rather than halfway through a run."""
    assert MODULES, "no modules found under backend/"
    for name, path in MODULES.items():
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_import_graph_is_acyclic():
    """No import cycles, including ones a deferred import would mask.

    Reports the actual cycle path, because 'there is a cycle' is not actionable.
    """
    graph = _graph()
    visiting, done, cycles = set(), set(), []

    def walk(node, stack):
        if node in done:
            return
        if node in visiting:
            cycles.append(" -> ".join(stack[stack.index(node):] + [node]))
            return
        visiting.add(node)
        for target in sorted(graph.get(node, ())):
            walk(target, stack + [target])
        visiting.discard(node)
        done.add(node)

    for node in sorted(graph):
        walk(node, [node])

    assert not cycles, "import cycle(s):\n  " + "\n  ".join(sorted(set(cycles)))


def test_project_root_has_exactly_one_definition():
    """backend.util.paths is the only thing that decides where the project is.

    It imports nothing but pathlib, so this costs no dependency.
    """
    from backend.util import paths

    assert paths.PROJECT_ROOT == REPO_ROOT
    assert paths.BACKEND_DIR == BACKEND
    assert paths.DATA_DIR == BACKEND / "data"
    assert paths.PANEL_DIR == BACKEND / "data" / "wb_panel_wide"


def test_nothing_rewalks_the_filesystem_for_the_project_root():
    """No module may rediscover the root by walking up from the CWD.

    Three modules used to do this, two of them from the working directory, and
    the parquet panel's writer and reader could therefore disagree about where
    the panel was. The resolver in util/paths.py is anchored on its own file;
    a reintroduced walk would silently restore the divergence.
    """
    offenders = []
    for name, path in MODULES.items():
        if name == "backend.util.paths":
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "Path.cwd()" in line or "os.getcwd()" in line:
                offenders.append(f"{name} (line {lineno}): {line.strip()}")
    assert not offenders, (
        "the project root is resolved in util/paths.py, not rediscovered:\n  "
        + "\n  ".join(offenders)
    )


def test_every_module_lives_in_a_known_folder():
    """No new top-level folders, and nothing loose at the top of backend/.

    main.py and test.py are the two executables; every other module belongs to a
    folder that names what it is for.
    """
    allowed_folders = {
        "data_fetching", "news_fetching", "data_upsert",
        "llm", "benchmark", "util", "testing",
    }
    allowed_top_level = {"main.py", "test.py"}
    stray = []
    for path in BACKEND.rglob("*.py"):
        rel = path.relative_to(BACKEND)
        if len(rel.parts) == 1:
            if rel.name not in allowed_top_level:
                stray.append(f"{rel} (loose at the top of backend/)")
        elif rel.parts[0] not in allowed_folders:
            stray.append(f"{rel} (unknown folder {rel.parts[0]!r})")
    assert not stray, "unexpected module locations:\n  " + "\n  ".join(stray)


# --- the entry point ---------------------------------------------------------

EXPECTED_COMMANDS = {
    "etl": ("backend.util.pipeline", "run_etl"),
    "prices": ("backend.data_fetching.prices_loop", "run_daemon"),
    "run": ("backend.util.supervisor", "run_supervisor"),
    "bootstrap": ("backend.data_upsert.store", "ensure_schema"),
    "report": ("backend.llm.quality_report", "run_report"),
    "forecast-report": ("backend.llm.forecast.report", "run_report"),
    "forecast-export": ("backend.llm.forecast.export", "run_export"),
    "replay": ("backend.llm.replay", "run_replay"),
    "backup": ("backend.data_upsert.backup", "run_backup"),
    "audit": ("backend.data_upsert.audit", "run_audit"),
    "week-report": ("backend.data_upsert.week_report", "run_week_report"),
    "readonly-role": ("backend.data_upsert.readonly_role", "run_readonly_role"),
    "benchmark": ("backend.benchmark.run", "run_benchmark"),
}


def test_main_declares_exactly_the_expected_commands():
    from backend import main

    assert set(main.COMMANDS) == set(EXPECTED_COMMANDS)


def test_each_command_dispatches_to_its_expected_function():
    """The table is only useful if the targets actually exist and are callable."""
    from backend import main

    for name, (module, function) in EXPECTED_COMMANDS.items():
        spec = main.COMMANDS[name]
        assert (spec.module, spec.function) == (module, function), name
        resolved = main._resolve(name)
        assert callable(resolved), f"{name} -> {module}.{function} is not callable"
        assert resolved.__name__ == function


def test_help_lists_exactly_the_commands():
    """--help is the contract a deployment reads. It must not drift."""
    import io
    import contextlib

    from backend import main

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            main._build_parser().parse_args(["--help"])
        except SystemExit:
            pass
    text = buf.getvalue()
    for name in EXPECTED_COMMANDS:
        assert f"\n    {name} " in text, f"{name} missing from --help:\n{text}"


def test_entry_point_and_paths_agree_on_the_root():
    """main.py must bootstrap sys.path before util.paths can be imported, so the
    root is computed twice. The two must not be able to disagree."""
    from backend import main
    from backend.util import paths

    assert main._REPO_ROOT == paths.PROJECT_ROOT


# --- Consumer-side rules -----------------------------------------------------
#
# The recurring failure in this project has not been code that crashed. It has
# been code that ran, wrote something plausible, and had no consumer — so every
# count looked right and nobody ever read the number. These assert the reader
# exists, in the source, where a unit test with a stubbed writer cannot.


def test_a_scoring_run_writes_a_census():
    """The countermeasure only works if the run actually records one: the run
    assembles each country's payload, the assembly builds the census, and the
    run writes the snapshot."""
    run = (BACKEND / "util" / "pipeline.py").read_text(encoding="utf-8")
    assembly = (BACKEND / "llm" / "assemble.py").read_text(encoding="utf-8")
    assert "assemble.assemble_country(" in run, "the run assembles no payload"
    assert "census_mod.build_census(" in assembly, "the run builds no census"
    assert "store.upsert_snapshot(" in run, "the run does not write a snapshot"


def test_the_census_travels_inside_the_snapshot():
    """It used to be a table of its own that nothing joined to. A score and the
    record of what produced it belong in one row."""
    src = (BACKEND / "util" / "pipeline.py").read_text(encoding="utf-8")
    assert '"manifest": {' in src and '"census": census' in src


def test_the_quality_report_compares_against_a_country_s_own_history():
    src = (BACKEND / "llm" / "quality_report.py").read_text(encoding="utf-8")
    assert "read_recent_snapshots(" in src, "the report has no baseline"
    assert "flags_for(" in src, "the report computes no flags"


def test_the_relevance_gate_decides_what_is_scored():
    """A classifier whose verdict nothing acts on is the failure the gate
    replaced, wearing a different hat."""
    gathered = (BACKEND / "news_fetching" / "gather.py").read_text(encoding="utf-8")
    assembly = (BACKEND / "llm" / "assemble.py").read_text(encoding="utf-8")
    assert "gate.classify(" in gathered
    assert "gather.gather_candidates(" in assembly and "selection.select(" in assembly


def test_nothing_stamps_an_indicator_as_of_from_the_clock():
    """`as_of` answers when a number became knowable, which is a fact about the
    publisher and never about when we happened to fetch it. Every date comes
    from `util.vintage`; this is the rule the fetch-clock bug broke."""
    offenders = []
    for name, path in MODULES.items():
        if name.endswith("util.vintage"):
            continue
        text = path.read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "as_of" not in stripped:
                continue
            if any(clock in stripped for clock in ("now()", "today()", "utcnow(")):
                offenders.append(f"{name} (line {i}): {stripped}")
    # Three exceptions, each named rather than waved through. All three are the
    # date we SCORED on, which is legitimately the clock; the rule is about when
    # a published number became knowable, which never is.
    allowed = (
        # the snapshot's own date, and the alerts feed's
        "run_as_of = datetime.now",
        "as_of=datetime.now",
        # The non-investability badge asks "was this rule in force on the day we
        # scored", and defaults to today when no date is given. That is a
        # question about our own run, not about when a published number became
        # knowable, and the badge alters no score.
        "(as_of or date.today()) < effective",
    )
    offenders = [o for o in offenders if not any(a in o for a in allowed)]
    assert not offenders, offenders


#: The names the database had before there was one, and the frontend's
#: read-only login, which the backend no longer stores or reads. Nothing outside
#: the suite may name them: a line that read one would be a second way to a
#: database, or a place the frontend's login is kept.
RETIRED_DATABASE_VARS = ("RISK_DB_TARGET", "DEV_DATABASE_URL", "PROD_DATABASE_URL", "PROD_READONLY_DATABASE_URL",
                         "READONLY_DATABASE_URL")


def test_no_file_names_a_retired_database_variable():
    """Code, scripts, the example .env and the CI workflow; `backend/.env` (the
    owner's secrets) and `backend/data/` (output) are not scanned."""
    suffixes = {".py", ".cmd", ".bat", ".ps1", ".sh", ".md", ".txt", ".toml", ".ini", ".cfg", ".yml", ".yaml",
                ".example"}
    files = [p for p in BACKEND.rglob("*") if p.is_file() and p.suffix in suffixes
             and not {"testing", "data", "__pycache__"} & set(p.relative_to(BACKEND).parts)]
    files += [p for p in (REPO_ROOT / ".github").rglob("*") if p.is_file()]
    assert any(p.name == ".env.example" for p in files) and any(p.name == "scheduled_run.cmd" for p in files)
    found = [f"{p.relative_to(REPO_ROOT)} line {i}: {var}"
             for p in files for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
             for var in RETIRED_DATABASE_VARS if var in line]
    assert not found, found


def test_only_util_db_reads_the_database_url():
    """Every connection goes through `db.connect()`, so the connection string is
    read in one place; `util/env.py` only names it as required."""
    readers = [name for name, path in MODULES.items()
               if '"DATABASE_URL"' in path.read_text(encoding="utf-8")
               or "'DATABASE_URL'" in path.read_text(encoding="utf-8")]
    assert sorted(readers) == ["backend.util.db", "backend.util.env"], readers


def test_the_scoring_model_is_named_once_and_dated():
    """Four call sites used to carry the model string and one had already drifted
    to the undated alias, so scores from two models were indistinguishable.
    Since 2026-11-28 every production model id lives in `models.MODELS` and
    nowhere else in the production modules. gpt-6-luna has no dated snapshot,
    so the guard against an id moving under its name is the per-call
    `response_model` stamp, not the literal."""
    from backend.llm import models
    assert set(models.MODELS) >= {"scorer", "outlook", "gate", "story", "digest", "masked_digest",
                                        "rewrite", "calendar_ranker", "alert_ranker", "probe"}
    for module in ("util/pipeline.py", "data_fetching/panels.py", "news_fetching/gather.py",
                   "llm/assemble.py", "llm/settle.py", "llm/gate.py", "llm/selection.py", "llm/stories.py",
                   "llm/digest.py", "llm/masking.py",
                   "llm/outlook/run.py", "llm/outlook/blocks.py", "llm/outlook/assemble.py",
                   "llm/outlook/backfill.py", "llm/outlook/validate.py",
                   "llm/forecast/grade.py", "llm/forecast/report.py", "llm/forecast/export.py",
                   "llm/alerts_ranker.py", "llm/calendar_ranker.py",
                   "llm/client.py", "llm/scorer.py", "llm/legal.py", "llm/instrument.py",
                   "llm/outlook/instrument.py", "llm/combine.py", "llm/prompt_files.py"):
        text = (BACKEND / module).read_text(encoding="utf-8")
        for literal in ('"gpt-4o', '"gpt-6', '"gpt-4.1', '"gpt-5'):
            assert literal not in text, f"{module} names a model ({literal}) outside models.MODELS"
