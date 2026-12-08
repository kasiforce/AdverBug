import json

from scripts.sample_static_complexity_grid import build_manifest, write_selected_datasets


def write_project(directory, name, values):
    records = [
        {
            "project_root": f"/projects/{name}", "src_file": "module.py",
            "name": f"work_{i}", "start_line": i * 20 + 1, "end_line": i * 20 + 12,
            "loc": 12, "complexity": cc, "loose_project_outgoing_degree": fanout,
            "code": f"def work_{i}(): return {i}",
        }
        for i, (cc, fanout) in enumerate(values)
    ]
    path = directory / f"{name}.json"
    path.write_text(json.dumps(records))
    return records


def test_project_cutpoints_and_selections_are_independent(tmp_path):
    values = [(cc, fanout) for cc in range(1, 10) for fanout in range(9)]
    write_project(tmp_path, "small", values)
    original = build_manifest(tmp_path, 2, 42)["projects"][0]
    assert original["cc_cutpoints"] == (3, 6)
    assert original["fanout_cutpoints"] == (2, 5)
    assert original["selected_count"] == 18
    assert original["selected_counts"] == [[2] * 3 for _ in range(3)]
    assert len({tuple(row["identity"]) for row in original["selected"]}) == 18
    write_project(tmp_path, "large", [(cc + 100, degree + 100) for cc, degree in values])
    combined = build_manifest(tmp_path, 2, 42)
    assert next(p for p in combined["projects"] if p["project"] == "small") == original
    assert build_manifest(tmp_path, 2, 42) == combined
    # Every candidate sharing a metric value must receive the same level.
    for metric, label in [("complexity", "cc_level"), ("loose_project_outgoing_degree", "fanout_level")]:
        assert all(len({row[label] for row in original["candidates"] if row[metric] == value}) == 1
                   for value in {row[metric] for row in original["candidates"]})


def test_ties_and_small_projects_keep_all_without_backfilling(tmp_path):
    records = write_project(tmp_path, "tiny", [(1, 0), (1, 0)])
    manifest = build_manifest(tmp_path, 3, 42)
    project = manifest["projects"][0]
    assert project["tied_cutpoints"] == {"cc": True, "fanout": True}
    assert project["candidate_counts"] == [[2, 0, 0], [0, 0, 0], [0, 0, 0]]
    assert project["selected_count"] == 2
    assert sum(cell["shortfall"] for cell in project["shortfalls"]) == 25
    destination = tmp_path / "output"
    write_selected_datasets(manifest, destination)
    assert json.loads((destination / "tiny.json").read_text()) == records
    assert json.loads((tmp_path / "tiny.json").read_text()) == records


def test_fixed_grid_uses_shared_boundaries_and_original_exports(tmp_path):
    values = [(cc, degree) for cc in (1, 10, 11, 20, 21)
              for degree in (0, 2, 3, 5, 6)]
    records = write_project(tmp_path, "boundaries", values)
    manifest = build_manifest(tmp_path, 3, 42, "fixed")
    project = manifest["projects"][0]
    assert project["cc_cutpoints"] == (10, 20)
    assert project["fanout_cutpoints"] == (2, 5)
    assert project["candidate_counts"] == [[4, 4, 2], [4, 4, 2], [2, 2, 1]]
    assert project["selected_counts"] == [[3, 3, 2], [3, 3, 2], [2, 2, 1]]
    assert manifest["quantile_method"] is None
    assert build_manifest(tmp_path, 3, 42, "fixed") == manifest
    write_project(tmp_path, "other", [(100, 100)])
    combined = build_manifest(tmp_path, 3, 42, "fixed")
    assert next(p for p in combined["projects"] if p["project"] == "boundaries") == project
    destination = tmp_path / "selected"
    write_selected_datasets(manifest, destination)
    exported = json.loads((destination / "boundaries.json").read_text())
    assert len(exported) == 21
    assert all(r in records for r in exported)


def test_loc_layers_and_within_cell_backfill(tmp_path):
    records = write_project(tmp_path, "lengths", [(1, 0)] * 6 + [(11, 3)] * 4)
    for record, loc in zip(records, [10, 50, 51, 100, 101, 200, 10, 10, 10, 10]):
        record["loc"] = loc
    (tmp_path / "lengths.json").write_text(json.dumps(records))
    manifest = build_manifest(tmp_path, 3, 42, "fixed", loc_stratified=True)
    project = manifest["projects"][0]
    cells = project["loc_cells"]
    assert cells[0]["candidate_counts"] == [2, 2, 2]
    assert cells[0]["loc_cutpoints"] == (50, 100)
    assert cells[0]["actual_loc_ranges"] == [[10, 50], [51, 100], [101, 200]]
    assert cells[0]["selected_counts"] == [1, 1, 1]
    assert cells[4]["candidate_counts"] == [4, 0, 0]
    assert cells[4]["loc_cutpoints"] == (10, 10)
    assert cells[4]["tied_cutpoints"] is True
    assert cells[1]["loc_cutpoints"] is None
    assert cells[4]["initial_counts"] == [1, 0, 0]
    assert cells[4]["backfill_counts"] == [2, 0, 0]
    assert cells[4]["selected_counts"] == [3, 0, 0]
    assert project["selected_count"] == 6
    assert len({tuple(r["identity"]) for r in project["selected"]}) == 6
    assert build_manifest(tmp_path, 3, 42, "fixed", True) == manifest
    destination = tmp_path / "export"
    write_selected_datasets(manifest, destination)
    assert all(r in records for r in json.loads((destination / "lengths.json").read_text()))
    # A separate short-function cell gets its own cuts instead of fixed lengths.
    records[-4]["loc"] = 20
    records[-3]["loc"] = 30
    records[-2]["loc"] = 40
    records[-1]["loc"] = 50
    (tmp_path / "lengths.json").write_text(json.dumps(records))
    adjusted = build_manifest(tmp_path, 3, 42, "fixed", True)["projects"][0]
    assert adjusted["loc_cells"][4]["loc_cutpoints"] == (30, 40)
    assert adjusted["loc_cells"][4]["selected_counts"] == [1, 1, 1]
    assert adjusted["loc_cells"][0]["loc_cutpoints"] == (50, 100)
