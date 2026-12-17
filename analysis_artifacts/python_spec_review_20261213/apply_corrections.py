"""Apply directly reviewed specification corrections; makes no network/API calls."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ART = Path(__file__).resolve().parent
DEST = ROOT / "dataset/lloc50_cross_language/python_adverbug_20261213"
rows = {p.stem.removesuffix("_specification"): json.loads(p.read_text())
        for p in (ART / "original_specifications").glob("*_specification.json")}


def replace(project, index, old, new):
    spec = rows[project][index]["specification"]
    assert old in spec, (project, index, old)
    rows[project][index]["specification"] = spec.replace(old, new)


def section(project, index, heading, body):
    spec = rows[project][index]["specification"]
    pattern = rf"(?m)^{heading}:\n.*?(?=^(?:Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):\n|\Z)"
    spec, count = re.subn(pattern, lambda _: heading + ":\n" + body.strip() + "\n\n", spec, flags=re.S)
    assert count == 1, (project, index, heading)
    rows[project][index]["specification"] = spec.rstrip() + "\n"


def add(project, index, heading, body):
    spec = rows[project][index]["specification"]
    part = re.search(rf"(?m)^{heading}:\n(.*?)(?=^(?:Functional Description|Args|Returns|Preconditions|Postconditions|Invariants|Exception):\n|\Z)", spec, re.S).group(1).strip()
    if part in ("None", "- None"):
        part = ""
    section(project, index, heading, (part + "\n" + body).strip())


replace("textual", 0, "Combined scrollbar-size, alignment, content-alignment, and constrain declarations are used when their corresponding paired rule keys are both present; otherwise, the applicable individual declarations are emitted. For `scrollbar-size`, individual declarations are emitted only when `\"scrollbar_size\"` is absent.",
        "Combined alignment, content-alignment, and constrain declarations are used when their corresponding paired rule keys are both present; otherwise the applicable individual declarations are emitted. The combined `scrollbar-size` declaration instead requires the aggregate `\"scrollbar_size\"` key. When that key is absent, present horizontal and vertical scrollbar-size keys emit separate declarations, even when both are present.")
replace("textual", 7, "`StopIteration` escapes if", "`RuntimeError` with a `StopIteration` cause escapes during generator iteration (PEP 479) if")

section("sqlglot", 0, "Returns", "- `Node`: The cached node on a cache hit; the first recursive inner result for a subquery with inner scopes; the supplied upstream node (or a newly constructed set-operation node if absent) for a set operation; otherwise a new column node with downstream lineage.")
replace("sqlglot", 0, "An optional upstream node to which the new node will be attached", "An optional upstream node used for attachment, or reused directly in a set-operation branch")
section("sqlglot", 0, "Preconditions", "- After a cache miss, an integer column is used as a Python sequence index into the selects; the explicit upper-bound check rejects `column >= len(selects)`. Negative indices are not generally rejected, although a set operation separately rejects index `-1`.")
section("sqlglot", 0, "Postconditions", """- A cache hit returns the identical cached node, appends it to a truthy upstream's downstream list, and does not invoke `on_node` for that hit.
- A subquery with inner scopes returns the first recursive result; with a cache, it stores that result only when it is not the passed upstream.
- A set operation recursively adds operand lineage to the existing upstream or newly created set-operation node. Only a newly created set-operation node is cached under this call's key and passed to `on_node`.
- The ordinary branch creates a node, attaches it to a truthy upstream, builds its downstream lineage, and caches it and invokes `on_node` when those options are supplied.
- Cache keys use `(column, id(scope), scope_name, source_name, reference_node_name)`. Missing string selects fall back to a star for a star selectable or to the scope expression; a missing name is not a general error in the ordinary branch.""")
section("sqlglot", 0, "Exception", """- After a cache miss, `SqlglotError` is raised when an integer column is at least the number of selects; an index below the valid negative-index range instead raises `IndexError` during indexing.
- A reached set-operation branch raises `ValueError` if its resolved index is `-1`, including an explicit integer `-1` or a name with no matching alias or star. Earlier indexing errors take precedence.
- Exceptions from recursive lineage, schema, and callback operations propagate when not handled by the corresponding operation.""")
replace("sqlglot", 6, "the returned string starts with `CREATE`", "the assembled core statement starts with `CREATE`; the returned string may begin with a prepended `WITH` clause")
replace("sqlglot", 7, "condition on the base step", "condition on the current step after join construction and before aggregation (a Join when joins are present, otherwise the base step)")
replace("sqlglot", 10, "when a `Subquery` scope has derived-table scopes and the function reaches the assertion that its child expression has a parent", "when processing any scope's `subquery_scopes` children and a child's expression has no parent; this is distinct from the subsequent derived-table loop for a `Subquery` expression")

# jc: public parser input validation and old truncated argument descriptions.
for i in [5, 11, 17, 25, 28]:
    replace("jc", i, "The text data to parse, which", "Input text to parse; must be a string to pass `jc.utils.input_type_check`.")
    add("jc", i, "Exception", "- `TypeError` is raised by the input type check when the compatibility check completes and `data` is not a string.")
add("jc", 5, "Exception", "- `KeyError('l')` escapes if a matched file metadata string has lowercase `l` in its file-type position: the regex accepts `l`, but the lookup mapping contains uppercase `L` instead.")
add("jc", 11, "Postconditions", "- Only the completed interface blocks appended at the all-equals separator are returned; there is no unconditional final flush of an unterminated block.")
add("jc", 12, "Postconditions", "- The octal branch does not follow conventional escape consumption: it tests three positions, starts its slice length at one, and increments the slice end for each octal test. It can therefore parse four characters, including an unchecked fourth character, and does not skip the remaining digits during subsequent scanning. For example, the slice `r'\\012345'` produces `'S12345'`.")
add("jc", 12, "Exception", "- `IndexError` escapes for a terminal backslash or an octal branch that indexes beyond the slice. `ValueError` can escape from integer conversion of an empty Unicode escape or an octal slice containing a non-octal character.")
add("jc", 17, "Exception", "- `ValueError` from URL parsing (for example an unmatched IPv6 bracket) can escape; invalid port values handled by the nested port-conversion blocks are instead converted to null values and may warn.")
add("jc", 20, "Postconditions", "- A row beginning with whitespace bypasses tokenization but still reaches dictionary construction using the preceding `entry_list`; it is not skipped.")
add("jc", 20, "Exception", "- `UnboundLocalError` escapes if the first processed row starts with whitespace, because `entry_list` has not yet been assigned. Malformed row/header fields can also cause uncaught indexing or key errors.")

stream_meta = """- The public function is decorated with `add_jc_meta`: internal `(exception, line)` yields become dictionaries with `_jc_meta.success=False`, an error string, and the stripped line. They are not exposed as tuples. Successful dictionary yields receive `_jc_meta.success=True` only when `ignore_exceptions` is supplied truthy as a keyword, because the wrapper reads that keyword; a positional truthy argument still controls the inner parser's handling but not successful metadata injection.
- Caught per-line exceptions retain their original exception type when `ignore_exceptions` is false; `raise_or_yield` annotates their arguments and re-raises them. A true value produces an error dictionary through the decorator. Initial iterable-type validation is outside the per-line try block and can still raise `TypeError`."""
replace("jc", 21, "For an exception caught while handling a line, if `ignore_exceptions=True`, it yields the `(exception, line)` pair returned by `raise_or_yield`; otherwise that exception is re-raised.", "For a caught line-processing exception, truthy `ignore_exceptions` makes the public decorated generator yield an error metadata dictionary; otherwise the original exception is re-raised with annotated arguments.")
replace("jc", 21, "the generator yields that pair", "the inner generator yields that pair and the public decorator converts it to an error dictionary")
replace("jc", 21, "After input is exhausted, the generator’s return value is `None`.", "After input is exhausted, the public generator completes with `None`.")
for i in [21, 22, 23, 26]:
    add("jc", i, "Postconditions", stream_meta)
for i in [22, 23, 26]:
    replace("jc", i, "The line-based text data to parse, which", "A non-string, non-bytes iterable of input lines; each processed item must be a string.")
    replace("jc", i, "ignores parsing exceptions" if i == 23 else "parsing exceptions are ignored", "caught parsing exceptions produce error metadata records")
section("jc", 22, "Returns", "- Returns a generator yielding commit dictionaries or decorated error metadata dictionaries. Raw mode yields assembled commit fields; otherwise `_process` is applied. The public generator completes with `None`.")
replace("jc", 22, "If `ignore_exceptions` is False, any parsing errors will raise a `ParseError`.", "If `ignore_exceptions` is false, caught errors are re-raised with their original type; only the explicit unrecognized-line branch creates `ParseError`.")
section("jc", 22, "Exception", "- Initial invalid iterable input raises `TypeError`. With false `ignore_exceptions`, errors caught in line processing or final flushing are re-raised after annotation; these can include `ParseError`, `TypeError`, `IndexError`, `KeyError`, and unbound-variable errors, depending on the reached branch. With true `ignore_exceptions`, the decorator converts those caught errors to error dictionaries.")
section("jc", 23, "Returns", "- A generator of parsed file-stat dictionaries or decorated error metadata dictionaries. Linux-format input accumulates a multi-line record until another `File:` header or final flush; non-Linux input yields a record for each parsed row. Raw mode bypasses `_process`.")
replace("jc", 23, "Yields a dictionary for each valid line of parsed data", "Yields a dictionary for each assembled Linux file record or parsed non-Linux row")
replace("jc", 23, "it yields the exception instead", "the public decorator yields an error metadata dictionary instead")
add("jc", 23, "Exception", "- Initial iterable validation can raise `TypeError`; caught parsing failures are not restricted to `ParseError` (missing fields can raise `IndexError`, and malformed quoting can raise `ValueError`). With false `ignore_exceptions` the original type is re-raised.")
replace("jc", 24, "Exact `/tcp` and `/udp` suffixes select protocol-specific fields; other lines use the “any” parsing path.", "Exact `/tcp` and `/udp` suffixes select protocol-specific fields. Lines without a slash use the any-protocol path; a slash suffix other than `tcp` or `udp` is ignored.")
section("jc", 26, "Returns", "- A public decorated generator yielding file records, summary records, or error metadata dictionaries. It applies `_process` unless raw is truthy. The inner generator's `return []` is not exposed as the public return value; the wrapper completes normally with `None`.")
section("jc", 26, "Exception", "- Invalid initial iterable input raises `TypeError`. Caught line/final-summary errors are re-raised with their original type when `ignore_exceptions` is false or converted to public error dictionaries otherwise. Lowercase `l` file metadata can cause `KeyError` because the file-type mapping uses uppercase `L`.")
add("jc", 26, "Postconditions", "- Unrecognized lines are ignored. Summary fields are accumulated instead of yielding a record per summary line. At a log-file process-transition check with a nonempty summary, the code yields that iteration's initially empty `output_line` (or its processed result), resets the summary, and then yields the file record. A nonempty final summary is yielded at end of input.")
replace("jc", 27, "processes a string of text data", "processes an iterable of text lines")
replace("jc", 27, "`cleandata` (string): The text data to parse, which", "`cleandata` (iterable of strings): Input lines, such as a list from `splitlines()`; a single string would be iterated character by character.")
add("jc", 27, "Exception", "- `UnboundLocalError` can escape if a recognized section reaches row parsing before any applicable header has assigned `headers`.")
replace("jc", 28, "If `data` contains no valid partition information, an empty list is returned.", "Disk metadata can produce a nonempty record even without partition entries; the result is empty only when no record is accumulated.")
add("jc", 29, "Exception", "- `IndexError` also escapes if initial header/total-line removal exhausts `linedata` and a subsequent access to `linedata[0]` is reached, for example `data='total 0'`.")

# DoWhy.
replace("dowhy", 0, "initializes instance arrays for the fold-level Riesz predictions, regression predictions, moment values, and propensities", "initializes instance arrays for the fold-level Riesz predictions, regression predictions, and moment values, plus a local `propensities` array")
replace("dowhy", 4, "the relevant data selection and first-stage `fit` complete, and `parse_state` receives", "the relevant data selection completes and a reached `parse_state` call receives")
for i in [5, 12]:
    replace("dowhy", i, "one-dimensional `float64` NumPy array", "`float64` NumPy array with at least one dimension (`ndmin=1` does not flatten higher-dimensional input)")
section("dowhy", 7, "Invariants", "None")
replace("dowhy", 7, "Raised if the `method` argument does not match", "Raised only when `self.K_simpl > 0` after simplification and the `method` argument does not match")
add("dowhy", 7, "Postconditions", "- Regression models are trained for regression/MR paths; classifiers and alpha weights are trained/computed for re-weighting/MR paths. When `K_simpl == 0`, these training paths and method validation are bypassed. Scores concatenate the `T_eval == 0` block followed by the `T_eval == 1` block rather than restoring original row order; weighted sample totals are used when `w_eval` is supplied.")
replace("dowhy", 8, "If the estimator’s module name ends with `\"metalearners\"`, adds common-cause names missing from the effect-modifier names to that list and sets", "If the estimator’s module name ends with `\"metalearners\"` and at least one common-cause name is missing from the effect-modifier names, adds those missing names to the list and sets")
replace("dowhy", 10, "If a plot method is specified, a plot of the results is generated.", "Plotting is reached only for list/array strength branches with non-None `plotmethod`; the scalar/scalar branch returns before plotting. Both-array evaluation uses `Parallel`, while a single-array branch loops sequentially.")
section("dowhy", 10, "Exception", "- There is no encompassing exception handler: failures from default inference, confounder simulation, fitting, estimation, or plotting propagate. Empty two-array combinations reach `results[-1]` and raise `IndexError`; an empty single-array branch reaches an unassigned `refute` and raises `UnboundLocalError`.")
replace("dowhy", 13, "The value representing the treatment group", "Metadata value stored on the estimator and returned estimate; actual matching uses treatment-column value `1` regardless of this argument")
replace("dowhy", 13, "The value representing the control group", "Metadata value stored on the estimator and returned estimate; actual matching uses treatment-column value `0` regardless of this argument")
section("dowhy", 13, "Postconditions", "- Returns a `CausalEstimate` with effect and supplied treatment/control metadata and attaches this estimator. `matched_indices_att` is assigned on ATT/ATE paths and `matched_indices_atc` on ATC/ATE paths, on the estimator rather than as explicit constructor fields. Exact-match grouping is used only for ATT; the ATC calculation uses the full treated/control groups even when exact-match columns are configured.")
replace("dowhy", 13, "This occurs after the initial checks for `target_units` and before any further processing.", "This occurs after state assignments, common-cause encoding, dataframe construction, and fixed 1/0 group selection, but before matching.")

# Darts.
replace("darts", 2, "the initial Theta line is not entirely positive", "the drift values `theta0_in` are not entirely positive")
replace("darts", 5, "must match or exceed the forecasting window", "is passed to time-index processing for extension; this function has no forecasting-window argument")
replace("darts", 5, "If `one_hot` is True, `with_columns` must be a list of strings matching the number of generated one-hot encoded features.", "If `one_hot` is true, omitted `with_columns` is generated automatically; a supplied value's length must match the produced columns.")
replace("darts", 5, "If `cyclic` is True, `with_columns` must be a list of two strings for sine and cosine components.", "If `cyclic` is true, omitted `with_columns` is generated automatically; a supplied value's length must be two.")
replace("darts", 5, "additional columns for each unique value of the attribute", "columns for the full supported attribute range, filling unobserved categories with false values (with leap-day/week cardinality adjustments)")
add("darts", 5, "Exception", "- `ValueError` is raised if one-hot or cyclic encoding is requested for an attribute outside the supported cardinality mapping; with neither encoding, supplied `with_columns` must be a string.")
replace("darts", 7, "If a list is provided, it must match the number of scores.", "A singleton sequence is repeated for all scores; otherwise the length must match the number of scores.")
section("darts", 7, "Preconditions", """- A non-None metric requires anomalies.
- Names and window checks run only when `pred_scores` resolves to a non-None sequence. A string scorer name becomes a one-element list; its resulting length must match the scores.
- An integer window becomes a one-element list; a singleton sequence is repeated for all scores. The resulting length must match the scores, each value must be positive and smaller than its corresponding score-series length. The direct checks do not validate integer type for each sequence member; downstream operations can impose further requirements.""")
replace("darts", 7, "if `window` contains values that are not positive integers or if any value in `window` is not less", "when scores are supplied and a window value is not positive or not less")
add("darts", 7, "Exception", "- With scores supplied, `ValueError` is raised if normalized window count differs from score count.")
replace("darts", 12, "only relevant if the model does not support it natively", "used when a multioutput wrapper is selected, including native multioutput models that require the wrapper for supplied sample weights")
replace("darts", 12, "If validation series are provided, they are processed and stored accordingly.", "Validation sets are processed through `_process_validation_set` only when `_supports_val_series` is true, and local validation inputs are passed to `_fit_model`.")
replace("darts", 12, "The model's configuration regarding the use of past and future covariates is preserved throughout the fitting process.", "Non-None covariates set the corresponding `_uses_past_covariates` or `_uses_future_covariates` flag to True. Component-specific lag mappings may also be normalized during fitting.")
section("darts", 14, "Preconditions", """- If `series` is None, `self.training_series` must be available.
- Missing covariates are filled from stored covariate series when available. A model with no corresponding covariate usage does not require stored covariates; the resulting target/covariate dimensions must match `self.input_dim`.
- Target history and supplied covariates must cover the explicitly computed lag windows after superclass prediction validation completes.""")
replace("darts", 14, "; only applicable for univariate series", "; forwarded to `_predict` for both univariate and multivariate inputs")
replace("darts", 14, "The model's training state remains unchanged unless the method is called with a new training series.", "This method predicts from the selected input and does not fit the model when a new series is provided.")
add("darts", 14, "Postconditions", "- Each returned forecast starts at `input_tgt.end_time() + (1 + self.output_chunk_shift) * input_tgt.freq`; a configured positive output shift therefore leaves a gap before the forecast.")

# Plotly.
add("plotly", 3, "Exception", "- On the base-10 logarithmic branch, a nonpositive reached axis limit raises `ValueError` from `math.log10`; these calls are outside the tick-index fallback handlers.")
replace("plotly", 5, "If a list,", "Used by color mapping.")
replace("plotly", 5, "If None, all edges", "When edges are enabled, all three edge arrays must be supplied together or all be None; generated triangle edges are appended.")
replace("plotly", 5, "Predefined face colors for the triangles. If None, colors will be computed.", "For numeric color values, computed colors are appended to this list in place (a new list is created when None). String-valued color data replace this value with those colors.")
replace("plotly", 5, "Either all edge arrays must be `None`, or all must be present with equal lengths.", "Only when `plot_edges is not False`, all edge arrays must be None together or all supplied, and their resulting lengths must match; disabled edges bypass these checks.")
replace("plotly", 5, "Raised for a color-function length mismatch or a partially supplied edge-array set.", "Raised for a list/ndarray color-function length mismatch; an enabled edge path also rejects a partially supplied edge-array set.")
replace("plotly", 5, "Raised when the three supplied edge arrays have different lengths.", "Raised when the enabled edge path produces unequal edge-array lengths.")
replace("plotly", 6, "Configuration options for Plotly.js. If provided,", "Configuration options normalized by `_get_jconfig`; responsive defaults to True, and plotlyServerURL is removed unless showSendToCloud is enabled.")
replace("plotly", 6, "Accepts True, 'cdn', 'directory', or a string ending in '.js'.", "False omits the library; 'cdn', 'directory', and strings ending in '.js' select their load paths (case-insensitive checks); other truthy values embed the library.")
replace("plotly", 6, "If None, a UUID is generated.", "A UUID is generated for any falsey value; otherwise the supplied ID is used.")
add("plotly", 7, "Postconditions", "- A trendline is appended only when `args.get('trendline')` is truthy and `args.get('trendline_scope', 'trace') == 'trace'`. A WebGL Scatter conversion deletes `orientation` from the supplied `trace_patch` in place when that key exists.")
replace("plotly", 7, "If a trendline is specified, a corresponding `TraceSpec` for the trendline is added to the list.", "A truthy trendline adds a corresponding `TraceSpec` only for trace scope (the default); overall scope is handled elsewhere.")
replace("plotly", 8, "values converted through `.tolist()` or `to_plotly_json()` may be processed further through recursive container handling.", "object-dtype ndarrays converted early through `.tolist()` and values converted through `to_plotly_json()` may reach recursive container handling; the later generic `.tolist()` call returns its result directly.")
replace("plotly", 10, "If 'trendline' is specified in `args`, it must be one of the valid trendline functions", "If 'trendline' is present and non-None in `args`, it must be one of the valid trendline functions")
replace("plotly", 10, "if the 'trendline' argument is not one of the valid trendline functions", "if a non-None 'trendline' argument is not one of the valid trendline functions")
replace("plotly", 11, "The image data, which", "The image data: a 2D scalar image, RGB/RGBA image, or a higher-dimensional collection sliced by the facet/animation arguments.")
replace("plotly", 11, "defaults to 'upper'.", "defaults to None, which uses upper-origin behavior unless image-coordinate direction overrides it.")
replace("plotly", 11, "defaults to 0.02.", "defaults to None and is passed to figure initialization.")
replace("plotly", 11, "defaults to 0.07.", "defaults to None and is passed to figure initialization.")
replace("plotly", 11, "encodes image data as a PNG string", "encodes image data as a data URI using binary_format")
add("plotly", 11, "Postconditions", "- With xarray input, datetime coordinates for the plotted axes are assigned string-converted coordinates on the supplied DataArray. This can mutate the caller's image coordinates; the copied labels dictionary is separate.")
replace("plotly", 13, "`trace_data` (pandas DataFrame): The data to be used for creating the trace, which", "`trace_data` (Narwhals DataFrame): The trace group's rows, accessed with Narwhals methods such as get_column and select.")
replace("plotly", 13, "A reference size for markers in the trace,", "A reference size assigned to marker.sizeref.")
replace("plotly", 13, "`fit_results` (dict): A dictionary containing fit information for trendlines, or None if no trendline is applicable.", "`fit_results` (helper-dependent object or None): The selected trendline helper's fit result; it is not guaranteed to be a dictionary.")
add("plotly", 13, "Postconditions", "- The trace patch is only shallow-copied, so existing nested dictionaries can be mutated. A nonempty `args['custom_data']` list reused during hover-data processing can also be extended in place.")
replace("plotly", 16, "which may include a 'data_frame' key", "which must include a 'data_frame' key (whose value may be None)")
replace("plotly", 16, "Narwhals DataFrame or a compatible structure", "Narwhals DataFrame")
replace("plotly", 16, "a Narwhals DataFrame or Series", "a Narwhals DataFrame")

# scikit-learn.
replace("scikit", 0, "constrained to the range (0, 1)", "used as int(support_fraction * n_samples), without an explicit range check in this function; 1 selects all samples in the univariate branch")
replace("scikit", 0, "The distances of each observation from the robust location.", "Squared Mahalanobis distances of the observations from the location using the estimated covariance precision.")
replace("scikit", 0, "The `support_fraction` is either computed or provided, ensuring a valid number of support points.", "The support count is computed from the default formula or the supplied fraction; this function does not guarantee that a supplied fraction produces a valid support count.")
replace("scikit", 1, "`parameter`: A dictionary", "`parameters`: A dictionary")
add("scikit", 4, "Exception", "- Although the parameter decorator permits None for max_depth, spacing, and decimals, reached body operations can raise TypeError: max_depth + 1, string repetition/negation using spacing, or precision formatting using decimals. None is not converted to an unlimited/default value here.")
replace("scikit", 6, "it must be a 1D array or scalar with the same length", "it must be a one-dimensional array with the same length")
replace("scikit", 6, "if `labels` contains values outside the range [0, n_labels) or if `sample_weight` is inconsistent", "if labels contains out-of-range column indices for multilabel targets, or if sample_weight is inconsistent")
section("scikit", 6, "Returns", "- An array with shape `(n_selected_labels, 2, 2)` for classwise output, or `(n_samples, 2, 2)` for samplewise multilabel output. Each matrix is `[[tn, fp], [fn, tp]]`. Classwise matrices follow selected label order; samplewise matrices follow input sample order. Counts are weighted when sample_weight is supplied.")
replace("scikit", 7, "Must be 1D or a sparse matrix for multilabel targets.", "Supports one-dimensional labels or dense/sparse multilabel-indicator matrices.")
replace("scikit", 7, "If `target_names` is provided, its length must match the length of `labels` if `labels` is given (checked by a conditional statement).", "A target-name count mismatch raises ValueError only when labels was omitted; with explicit labels it warns and row construction uses zip, which truncates to the shortest sequence.")
replace("scikit", 7, "If `labels` is provided, it must be a subset of the unique labels derived from `y_true` and `y_pred` if `y_type` is \"multiclass\" or \"binary\" (checked by a conditional statement).", "Explicit labels may include unseen classes for binary/multiclass targets. The micro_is_accuracy test recognizes a supplied superset of observed labels; it is not a subset validation.")
replace("scikit", 7, "Raises `ValueError` if the number of classes in `labels` does not match the size of `target_names` when `labels` is provided (checked by a conditional statement).", "Raises `ValueError` for a target-name count mismatch when labels is omitted; with explicit labels the mismatch instead emits a warning.")
replace("scikit", 8, "It is used to compute the gradient and Hessian.", "Only its shape and dtype are read directly; prepare_gradient_hessian() uses instance state rather than receiving X.")
replace("scikit", 8, "The specific role and constraints are not detailed in the implementation.", "This argument is not read by the method.")
replace("scikit", 8, "If `self.hessian_warning` is True, a warning is issued regarding the Hessian matrix.", "If self.hessian_warning is true, a warning is issued, use_fallback_lbfgs_solve is set to True, and the method returns before computing a new Newton direction.")
replace("scikit", 8, "The internal state `self.coef_newton` is updated based on the optimization results.", "On the non-warning path, self.coef_newton is updated based on the optimization results.")
for heading in ["Preconditions", "Exception"]:
    replace("scikit", 10, "if not all classes are present in test splits.", "unconditionally; no split inspection is needed for this rejection.") if heading == "Preconditions" else None
replace("scikit", 10, "and not all classes are present in the test splits.", "regardless of the actual test splits.")
add("scikit", 10, "Exception", "- The per-class sample-count check also applies when cv has a truthy n_splits attribute, not only when cv is an integer.")
replace("scikit", 12, "has been previously used in another plot and is not set to be off", "has axison=False; the explicit check rejects an already disabled bounding axes")
replace("scikit", 12, "Generates and displays partial dependence plots", "Draws partial dependence artists on the selected axes without explicitly calling show")
replace("scikit", 13, "The `self.estimators_` list is populated with newly created tree estimators.", "Newly fitted trees extend self.estimators_ only when n_more_estimators > 0; a warm-start call with no added estimators leaves the list unchanged and warns.")
replace("scikit", 13, "If `self.oob_score` is enabled, the out-of-bag score and attributes are computed and set.", "If self.oob_score is truthy, OOB state is computed only when trees were added or no oob_score_ exists yet.")
replace("scikit", 13, "The sample weights are either set to `expanded_class_weight` or validated and assigned to `self._sample_weight`.", "self._sample_weight is expanded_class_weight when no sample_weight is supplied, the validated sample_weight when no class weights exist, or their elementwise product when both are present.")
replace("scikit", 13, "if `y` contains negative values when `self.criterion` is \"poisson\" or if the sum of `y` is not strictly positive.", "if criterion is 'poisson' and either y contains negative values or the sum of y is not strictly positive; the sum check does not apply to other criteria.")
replace("scikit", 14, "must be provided if `name` is given; defaults", "selects the named dataset version and may use its default; defaults")
replace("scikit", 14, "Raises `ImportError` if the pandas library is required but not installed when `as_frame` is True.", "Raises ImportError if the resolved parser is pandas and pandas is unavailable, even when as_frame=False.")
add("scikit", 14, "Exception", "- ValueError is raised for data_id together with a non-active version, or for a nonignored, non-row-identifier string feature when as_frame is false.")
replace("scikit", 15, "Must be C-contiguous or a CSR format sparse matrix.", "Validated and converted to C-order float64/float32 data or CSR as needed; caller input need not already have that layout.")
replace("scikit", 15, "`sample_weight` must be of shape (n_samples,) if provided.", "sample_weight may be a scalar (expanded by the validation helper) or a one-dimensional array of length n_samples; all-zero weights are rejected.")
replace("scikit", 15, "`sample_weight`: array-like of shape (n_samples,) or None", "`sample_weight`: scalar, array-like of shape (n_samples,), or None")
replace("scikit", 15, "if `sample_weight` is not of shape (n_samples,) when provided.", "if a nonscalar sample_weight fails one-dimensional shape validation, or if validated weights are all zero.")
replace("scikit", 17, "`self._dual_coef_` is negated", "public self.dual_coef_ is replaced by its negation, while self._dual_coef_ retains the original coefficients")
replace("scikit", 17, "If the effective kernel is `\"precomputed\"`, `X` must be square", "If self.kernel itself equals 'precomputed', X must be square")
replace("scikit", 17, "Raised if the effective kernel is `\"precomputed\"` and the number of samples differs", "Raised by the direct square-matrix check if self.kernel itself equals 'precomputed' and the number of samples differs")
replace("scikit", 18, "The `criterion` parameter remains \"deprecated\" and has no effect on the fitting process.", "criterion is not reassigned; a value other than 'deprecated' emits FutureWarning but does not control tree fitting here.")
replace("scikit", 19, "If `min_samples` is not explicitly set, it must be a positive integer greater than or equal to the number of features in `X` when the estimator is not a `LinearRegression`.", "When min_samples is None, the selected estimator must be a LinearRegression and the count becomes n_features + 1; other estimators require an explicit min_samples. There is no explicit n_features lower bound on supplied values.")
replace("scikit", 20, "`X` must be either a numpy array or a sparse matrix.", "X may also be other array-like input; the else branch validates those inputs and converts them as needed.")
replace("scikit", 20, "The best alpha and l1_ratio are determined and stored in the model.", "The best alpha is stored in alpha_. l1_ratio_ is stored only for estimators with an l1_ratio parameter; otherwise the temporary attribute is deleted.")
replace("scikit", 20, "Sample weights for fitting, must match the number of samples in `X`.", "Numeric scalar values are treated as None; supplied nonscalar weights are validated against the number of samples.")
replace("scikit", 21, "Validation target values of shape (n_samples,)", "Validation target values of shape (n_val,)")
replace("scikit", 21, "Weights for the validation data of shape (n_samples,)", "Weights for the validation data of shape (n_val,)")
replace("scikit", 21, "the training and validation scores are computed and stored in `self.train_score_` and `self.validation_score_`, respectively", "train_score_ and validation_score_ are converted to arrays; without early stopping they can remain empty, and validation scores require an applicable validation-scoring path")
replace("scikit", 22, "Number of grid points for plotting", "Number of grid points on each of the two axes")
replace("scikit", 22, "`multiclass_colors`: str or list of matplotlib colors, default=None", "`multiclass_colors`: str or list of matplotlib colors, default='deprecated'")
replace("scikit", 22, "If `class_of_interest` is specified, it must be a valid label in `estimator.classes_`.", "The direct class-membership check applies only when class_of_interest is specified and estimator has classes_; response helpers may impose additional constraints.")
replace("scikit", 22, "if `class_of_interest` is specified but not a valid label in `estimator.classes_`.", "if class_of_interest is specified, estimator has classes_, and the supplied label is absent from those classes.")
replace("scikit", 24, "If `sort_results` is True, the returned distances and indices are sorted.", "sort_results is forwarded to the optimized distance reducer and tree queries, and applied in the generic brute-force path. The sparse precomputed graph path does not receive or apply this flag, so its result order is not guaranteed to change when the flag is set.")
replace("scikit", 24, "The method does not mutate the input `X` or the radius parameter.", "Input validation/precomputed normalization is delegated to helpers; the generic Euclidean brute-force branch executes radius *= radius locally, so no unconditional input nonmutation guarantee is made here.")
add("scikit", 24, "Exception", "- ValueError is raised by the explicit internal fallback when _fit_method is not a recognized method.")
replace("scikit", 25, "If `kind` is not \"average\", `method` must be set to \"brute\".", "If kind is not 'average', method='recursion' raises ValueError; method='auto' is accepted and locally replaced with 'brute'.")
replace("scikit", 25, "Maps feature indices to arrays", "Maps requested feature indices or names to arrays")
replace("scikit", 25, "ignored for regressors.", "must be 'auto' for regressors; other values are rejected.")
add("scikit", 25, "Exception", "- ValueError is raised for a selected noncategorical feature whose dtype kind is signed or unsigned integer, and for recursion on an unsupported estimator or a recursion response method other than decision_function after auto resolution.")
for old,new in [("(804414, 47236)","(n_selected_samples, 47236)"),("(804414, 103)","(n_selected_samples, 103)"),("(804414,)","(n_selected_samples,)")]:
    replace("scikit", 26, old, new)
add("scikit", 26, "Returns", "- n_selected_samples is 804414 for all, 23149 for train, and 781265 for test, for the standard dataset; shuffling preserves those counts.")
add("scikit", 26, "Exception", "- Missing cache files with download_if_missing=False cause OSError/FileNotFoundError from joblib.load; loading/downloading errors otherwise propagate.")
replace("scikit", 27, "Array to store pointwise Hessians", "Buffer passed as pointwise Hessians for nonmulticlass loss, or as class-probability storage to gradient_proba for multiclass loss")
replace("scikit", 27, "True if more than 25% of the elements in the pointwise Hessian are non-positive.", "For nonmulticlass loss, true when np.average(hess_pointwise <= 0, weights=sample_weight) > 0.25; false for multiclass loss.")
replace("scikit", 27, "The Hessian is computed and stored in `hessian` or `hessian_out`.", "The Hessian is populated only when the nonmulticlass Hessian-warning early return is not taken. On that early return, the allocated Hessian is uninitialized, or a supplied Hessian buffer retains its prior contents.")
replace("scikit", 27, "If the pointwise Hessian has more than 25% non-positive elements, `hessian_warning` is set to True.", "The warning uses the sample-weighted proportion described in Returns on the nonmulticlass branch; it causes return after gradient assignment and before Hessian population.")
replace("scikit", 27, "The state of the input arrays is unchanged.", "Supplied gradient/Hessian and pointwise output buffers are written on the reached computation paths; pointwise gradients and nonmulticlass pointwise Hessians are divided by sw_sum in place. Pure data inputs are used for calculation.")
replace("scikit", 28, "sequence of integer labels", "sequence of labels, including supported string labels")
replace("scikit", 28, "The shape will be (n_samples, 1) for binary problems.", "For binary detected y with one or two supplied classes, output has one column (the last supplied class for the two-class case). With at least three supplied classes, binary detected y is processed as multiclass and returns n_classes columns.")
replace("scikit", 29, "`target`: int, default=None - Specifies the class for which the PDPs should be computed in multiclass settings.", "`target`: class label or output index, default=None - Required as a class label for multiclass classifiers or an output index for multioutput regressors.")
replace("scikit", 29, "`subsample`: int or float, default=1000 - Number of samples to use for computation.", "`subsample`: int, float, or None, default=1000 - Controls the ICE lines sampled during plotting, not the rows used to calculate partial dependence.")
replace("scikit", 29, "`features` must contain valid entries (int, str, or tuples of size 2).", "features entries may be integer/string feature selectors or iterables containing one or two such selectors.")
replace("scikit", 29, "If `sample_weight` is not None, `method` is set to 'brute'.", "Sample weights cause method='auto' to resolve to brute in partial_dependence; an explicitly requested recursion method with weights raises ValueError.")
replace("scikit", 29, "If `target` is specified, it must be within the range [0, n_tasks].", "Multiclass target is looked up as a class label; only multioutput regressors use the explicit numeric range [0, n_tasks] check. Although that check admits the upper endpoint, downstream indexing can reject it.")
replace("scikit", 29, "invalid entries (not int, str, or tuples of size 2)", "invalid entries (not supported scalar selectors or iterables of one or two selectors)")
replace("scikit", 29, "does not match the shape of `X`", "does not have n_features entries")

# sktime.
replace("sktime", 2, "Input tensor representing token IDs", "Floating-point time-series input tensor (not discrete vocabulary IDs)")
add("sktime", 2, "Postconditions", "- return_dict=None is resolved from config.use_return_dict. loss remains None throughout this method. With num_mtp_tokens > 0 the requested output length is clamped to [0, output_patch_len + input_token_len * num_mtp_tokens] before filling; the final length handling follows the reached slicing operations.")
replace("sktime", 4, "optionally adds an attention mask and applies a head mask, then applies softmax and dropout", "optionally adds an attention mask, then applies softmax, the optional head mask, and dropout")
replace("sktime", 6, "The input tensor containing hidden states, which", "The input hidden-state tensor with shape (batch_size, query_length, hidden_size).")
replace("sktime", 6, "The third element is the updated `past_key_value`, which may be None.", "The third element is the supplied cache object after update; ordinary execution with None fails at its earlier unguarded get_usable_length call.")
add("sktime", 6, "Preconditions", "- Despite the Optional annotation/default, past_key_value is dereferenced unconditionally before the guarded cache branch; a usable cache object is required to proceed past that call.")
add("sktime", 6, "Exception", "- AttributeError escapes for past_key_value=None when past_key_value.get_usable_length(None, self.layer_idx) is reached, before rotary-input and attention-shape checks.")
add("sktime", 8, "Preconditions", "- At least one series is required, all processed historical lengths must match, and all prediction lengths must match. The explicit set-length check rejects an empty batch as well.")
replace("sktime", 8, "Each DataFrame contains the predicted OHLC values", "Each DataFrame contains price columns plus self.vol_col and self.amt_vol predictions")
replace("sktime", 8, "Each DataFrame in the returned list contains predicted values for the specified `pred_len`.", "Each DataFrame uses y_timestamp_list[i] as its index and contains the generated, denormalized price/volume/amount values. Construction requires the generated row count to match that timestamp length; the generation helper slices its available decoded context rather than guaranteeing an arbitrary pred_len.")
add("sktime", 8, "Exception", "- ValueError is raised for inconsistent historical lengths, inconsistent prediction lengths, or an empty batch by the post-collection length checks.")
add("sktime", 9, "Exception", "- UnboundLocalError escapes if both use_lstm and use_cnn are false and the merge branch tries to read the unassigned x_cnn.")
replace("sktime", 11, "otherwise it is assigned `floor(n_dims * self.rp_alpha / self.rp_group)`, except that values below `1` cause it to be set to `0`.", "otherwise it is assigned floor(n_dims * self.rp_alpha / self.rp_group), set to 0 if below 1, or capped at n_dims when at least 1.")
replace("sktime", 12, "the index-column count is accepted, columns are unique, the index is monotonically increasing, and the frequency check does not return early", "the index-column count is accepted and the requested dtype helper is reached; dtype metadata is computed before uniqueness, monotonicity, and frequency validation")
replace("sktime", 16, "Cached key and value tensors from previous decoder layers to optimize computation. If provided,", "Cache input; when caching remains enabled a non-Cache value is converted via DynamicCache.from_legacy_cache, and its usable length informs positions.")
add("sktime", 16, "Postconditions", "- Rank-2 input_ids is mutated in place by unsqueeze_(dim=-1). Position generation uses cached length when applicable. Time values are normalized only when supplied and config.time_aware_rotary is true. Training with gradient checkpointing disables caching. The tuple return omits None values; router logits are collected from each decoder layer's final output element.")
replace("sktime", 18, "\"tsf_default\"", "\"default_tsf\"")
replace("sktime", 18, "(pd.DataFrame, dict)", "(selected data mtype, dict)")
replace("sktime", 18, "The converted DataFrame containing the time series.", "Nested pandas DataFrame for return_type='default_tsf'; otherwise the result of hierarchical conversion and the requested mtype conversion, which need not be a DataFrame.")
replace("sktime", 18, "required metadata, attribute section", "required attribute section")
add("sktime", 18, "Postconditions", "- Frequency, horizon, missing-value and equal-length metadata are initialized to None and remain None if their optional tags are absent. A nested DataFrame is built first before any requested output conversion.")
replace("sktime", 20, "other positive-dimensional arrays use their first-axis length", "one- and two-dimensional arrays use their first-axis length")
add("sktime", 20, "Exception", "- With a nonempty ndarray of more than three dimensions, convert_input=False, and reverse_order false, cutoff_ind is not assigned and UnboundLocalError escapes when it is read. With reverse_order true, the later assignment to cutoff_ind bypasses that failure.")
replace("sktime", 21, "returning structured output encapsulated in a `TinyTimeMixerForPredictionOutput` object", "returning a TinyTimeMixerForPredictionOutput object or a fixed-position tuple according to resolved return_dict")
section("sktime", 21, "Returns", """- If resolved return_dict is true, returns TinyTimeMixerForPredictionOutput with loss, prediction_outputs, backbone_hidden_state, decoder_hidden_state, hidden_states, loc, scale, input_data, forecast_groundtruth, and quantile_outputs.
- Otherwise returns exactly ten entries in that same order, retaining None entries.
- Prediction channels and scaling statistics reflect prediction_channel_indices when configured. Quantile output is computed only with the multi-quantile head.
- With config.light_mode, backbone/decoder/collected hidden states, loc, scale, input_data and forecast_groundtruth are set to None. Predictions and any computed loss/quantile output remain available.""")
section("sktime", 21, "Postconditions", """- past_values must be rank 3; its context dimension is trimmed from the left or zero-padded on the left to masked_context_length when configured, otherwise context_length. A supplied past_observed_mask is independently trimmed/padded the same way.
- The backbone runs, optional decoder output is computed, and the head receives decoder output plus past/future values. Targets and masks are then sliced for a configured prediction filter length and channel selection under the explicit shape guards.
- Loss is computed only if future_values is non-None, return_loss is exactly True, and the selected loss is non-None. The point prediction path applies a supplied observation mask; the multi-quantile loss path does not use that mask and adds the configured point-loss term.
- Predictions and optional quantiles are inverse-scaled. The output format and light-mode fields follow Returns; metadata is not read.""")
add("sktime", 21, "Exception", "- A truthy distribution_output raises Exception('distribution_output: Deprecated workflow') unconditionally on reaching that branch. A multi-quantile head selects MultiPinballLoss before inspecting self.loss, so the NLL/invalid-loss checks apply only when that head is absent.")
replace("sktime", 21, "with shape depending on the task: `(batch_size, target_len, num_input_channels)` for forecasting, `(batch_size, num_targets)` for regression, or `(batch_size,)` for classification", "with forecasting shape (batch_size, target_len, channels); reached horizon/channel slicing and loss computation require compatible dimensions")
replace("sktime", 22, "Input token IDs for the model", "Floating-point time-series input values for the model, not discrete vocabulary IDs")
replace("sktime", 23, "The data type to cast the y values to before returning.", "Accepted but unused in this implementation; returned labels are not cast using this argument.")
replace("sktime", 23, "If `return_separate_X_and_y` is True, returns a tuple", "If labels are enabled and return_separate_X_and_y is true, returns a tuple")
add("sktime", 23, "Returns", "- If labels are disabled, returns only the nested DataFrame regardless of return_separate_X_and_y.")
add("sktime", 23, "Postconditions", "- Every line is stripped and lowercased before parsing, including class-label text. Nontimestamped labels are appended as strings without checking membership in the declared class list; timestamped labels use the explicit membership check.")
add("sktime", 23, "Exception", "- ValueError from float conversion of malformed nontimestamped numeric values propagates, and invalid datetime parsing may raise a pandas parsing error; these are not universally converted to OSError.")


if __name__ == "__main__":
    for project, records in rows.items():
        (DEST / f"{project}_specification.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")
    print("Applied direct-source specification corrections to", sum(map(len, rows.values())), "records")
