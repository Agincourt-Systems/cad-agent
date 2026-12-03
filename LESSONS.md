# LESSONS

- 2026-06-09: Per-feature unit tests missed a cross-feature regression for
  four ADRs: automatic STEP feature detection (ADR 0007) double-counted any
  feature a design also published explicitly, so the `cadx init` starter
  project failed its own starter requirements. Each detection test used only
  one channel (explicit publication or automatic detection), never both. When
  two channels feed the same output, add a test that exercises them together,
  and keep the full `init` → `run` → `evaluate` starter flow as a standing
  regression test (added in ADR 0012).

- 2026-07-24: Two of four parallel subagents stopped "waiting on a monitor"
  after they started their full-suite gate in the background. A stopped agent
  gets no notification, so the gate result was never read and the green
  commit / final report never happened. Instruct subagents to run their
  verification gates in the FOREGROUND and block until the result line, and
  treat any agent report without a pasted result line as incomplete.

- 2026-07-24: `from cadx import publish` is import-order-dependent under the
  full test suite: importing the `cadx.publish` MODULE (export plans,
  ADR 0029) rebinds the package attribute `publish` from the re-exported
  registry function to that module. In-process consumers should import from
  `cadx.registry`; the durable fix is renaming the module so a package
  attribute and a submodule never share a name.

- 2026-10-31: build123d's `ExportSVG` rounds path coordinates to 1e-6 mm while
  OCCT only treats a curve as closed within `Precision::Confusion` (1e-7 mm).
  Anything in that 10x window is open geometry to OCCT and a single point to
  the exporter, and `svgpathtools.Arc` then fails a bare `assert start != end`
  with no message. When two layers carry their own tolerance, state the
  tighter one explicitly (the renderer now passes `precision=SVG_PRECISION`)
  and filter the band between them rather than trusting either default.

- 2026-10-31: `project_to_viewport` aims its camera at `shape.center()`, so an
  axis-aligned camera plus a symmetric part is a crash, not an edge case: the
  look direction goes collinear with the default `viewport_up` and OCCT throws
  `gp_Dir::Crossed()` zero norm. The earlier fix guarded only *empty* shapes,
  which is why it came back. Guard the geometric condition (the cross product),
  not the one input that happened to produce it.

- 2026-10-31: A background waiter that polls `pgrep -f "pytest tests/"` matches
  its own command line, because the pattern is in it. The loop never exits, so
  three waiters span for 12 hours over two gates that had both finished in the
  first 40 minutes. Wait on the harness's own background-task notification
  instead of writing a waiter. Where a poll is unavoidable, make the pattern
  one the waiter cannot satisfy itself.

- 2026-10-31: `[tool.pytest.ini_options] addopts = "-q"` in pyproject.toml plus
  an explicit `-q` on the command line is `-qq`, which suppresses the
  `N passed in Xs` result line. The suite was green, but its log held only
  progress dots and so could not be read as a gate; it looked truncated. Do not
  repeat a flag the project config already sets, and treat a gate log with no
  result line as no result.

- 2026-11-24: "One bad item aborts the whole command" was fixed as a separate
  bug five times (ADRs 0021, 0022, 0031 and two fixes in October 2026), and a
  review then found eight more instances in the evaluator alone. Each fix
  guarded the reported input and left its siblings. When a second bug of the
  same class appears, put the guard at the boundary that all instances pass
  through (`evaluate._evaluate_check` now), and test the rule with a
  parametrized list of malformed inputs instead of one test per report.

- 2026-11-24: Optional clauses fail open. `_numeric_status` treats `equals`,
  `min`, and `max` as each optional, so a check with a typo in the key passed
  with nothing compared; an unknown DFM rule name was skipped the same way.
  In a gate, "nothing to check" must be a failure. When every clause of a
  check is optional, assert that at least one is present.

- 2026-11-24: `except Exception: value = 0.0` in a measurement converts "could
  not measure" into "measured zero". In `interference` that made every overlap
  pass when a kernel upgrade changed `intersect` (D-001). A measurement that
  fails must produce an error record, never a neutral number.

- 2026-11-24: An axis-aligned bounding box only measures a feature whose axis
  is a coordinate axis. Feature detection runs on placed parts, so any test
  that uses a bbox extent as a diameter or a depth must first move the feature
  into a frame aligned with its own axis. Test geometric detectors under a
  non-principal rotation, not only at identity.

- 2026-12-01: Five branches that touched disjoint modules merged with no
  textual conflict and still broke one test: one branch changed the exit
  code of `cadx evaluate` while another added a test that asserted the old
  code. A clean merge is not a passing merge. Run the full suite on the merge
  itself, and tell every parallel worker about interface changes the others
  are making.

- 2026-12-01: An allowlist derived from "everything currently in use" is
  stricter than the hazard requires. The first label rule rejected hyphens
  and leading digits only because no existing design used them. Derive an
  input rule from what is unsafe (path separators, dots, a leading hyphen),
  then check that current use passes it.

- 2026-12-01: PIL's polygon fill is not translation-invariant: the same
  polygon drawn at an offset into a cropped image differs by single pixels.
  A pixel-identity test must compare image bytes; `Image.getbbox()` on RGBA
  looks only at alpha and hid the difference.

- 2026-12-01: `Solid.is_inside` in build123d builds a new OCCT classifier on
  every call. Probing hole ends with it made a 100-hole plate take 17 s to
  inspect. One `BRepClass3d_SolidClassifier` per solid, reused for all points
  and skipped when the point is outside the solid's bounding box, takes
  0.05 s.


- 2026-12-01: A new matching rule fixed the reported case and broke the
  common one. Pairing detected features by geometry stopped renumbered
  features from showing as removed plus added, and made every feature of a
  moved part show that way instead. Before replacing a matching rule, run the
  new rule on the most frequent use of the command, and keep the old rule as
  a second pass for what the new one leaves unmatched.

- 2026-12-01: Widening what a producer accepts needs a test of its consumers
  on the newly accepted inputs. Drawing bends at the true inside radius made
  `inside_radius: 0` buildable; feature detection recognised a bend by its
  inside and outside arc pair, found only the outside arc, and reported two
  sharp bends as a slot. The sheet-metal tests all passed; the defect was in
  the inspector.

- 2026-12-01: A cost measured at one size hides the growth rate. The new
  compare pairing was reported as "0.6 to 3 s for 500 features"; it is cubic,
  and 2,025 features took 196 s where the rule it replaced was linear. Ask
  for the time at two sizes a factor of four apart, and give any algorithm
  worse than quadratic a size limit with a fallback.

- 2026-12-02: Two agents fixed one defect at different layers and the merge
  broke. One taught `compare` to handle NaN; the other made the JSON reader
  reject NaN everywhere, which left the first one's code unreachable and 28
  of its tests failing. When a finding can be fixed at a boundary or at each
  consumer, decide which before splitting the work, and give both findings
  to one owner.

- 2026-12-02: A cost bound in a brief can buy the wrong design. Asked to
  keep a validation under 5 % of an evaluation, an agent added a hidden
  cache keyed by object identity, which missed an in-place change. The
  uncached check cost 4 ms. State a bound in absolute time when the base is
  small, and say that a simpler design that misses the bound should be
  reported, not worked around.


- 2026-12-03: A better measure can need a fact the record does not carry.
  `min_web` measured between hole centers, which is wrong for a counterbore.
  Measuring between axis lines fixed that and would have added a false web
  between nearly aligned holes in the two walls of a channel, a case the
  center distance got right by accident because the walls are far apart.
  Before replacing a measure, list the cases the old one passes for the
  wrong reason; here the fix needed a through hole's length in
  `spatial.json` first.
